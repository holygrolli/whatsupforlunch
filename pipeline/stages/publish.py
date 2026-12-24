"""Publish stage: write data/<loc>/ JSONs and mark links processed.

A link is marked processed (``add_link``, TTL from config) only after its menu
JSON has been written and validated — a failed extraction never marks a link
processed, preserving today's retry semantics.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

DATE_KEY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEK_KEY_RE = re.compile(r"^\d{4}-W\d{2}$")
WEEK_FILENAME_RE = re.compile(r"^(\d{4})-W?(\d{2})\.json$")
WEEK_KEY_PARSE_RE = re.compile(r"^(\d{4})-W?(\d{2})$")
CONTENT_HASH_LINK_RE = re.compile(r"(#sha256:[0-9a-f]{16})@[^#]*$")


class PublishError(Exception):
    pass


def parse_week_key(week_key: str) -> tuple[int, int] | None:
    """Parse ``YYYY-Www`` or ``YYYY-WW`` into ``(iso_year, iso_week)``."""
    if not isinstance(week_key, str):
        return None
    match = WEEK_KEY_PARSE_RE.match(week_key)
    if not match:
        return None
    year, week = int(match.group(1)), int(match.group(2))
    if not (1 <= week <= 53):
        return None
    return (year, week)


def latest_week_file(
    data_dir: str | Path | None, up_to_week: str | None = None
) -> tuple[str, Path] | None:
    """Return ``(canonical_week_key, path)`` for the latest stored week JSON."""
    if data_dir is None:
        return None
    path_dir = Path(data_dir)
    if not path_dir.is_dir():
        return None
    limit = parse_week_key(up_to_week) if up_to_week is not None else None
    candidates: list[tuple[tuple[int, int], str, Path]] = []
    for entry in path_dir.iterdir():
        if not entry.is_file():
            continue
        match = WEEK_FILENAME_RE.match(entry.name)
        if not match:
            continue
        year, week = int(match.group(1)), int(match.group(2))
        if not (1 <= week <= 53):
            continue
        parsed = (year, week)
        if limit is not None and parsed > limit:
            continue
        candidates.append((parsed, entry.name, entry))
    if not candidates:
        return None
    (year, week), _, best_path = max(candidates, key=lambda item: (item[0], item[1]))
    return (f"{year:04d}-W{week:02d}", best_path)


def latest_week_key(data_dir: str | Path | None) -> str | None:
    """Return the latest canonical ``YYYY-Www`` key in ``data_dir``, or None."""
    latest = latest_week_file(data_dir)
    return latest[0] if latest is not None else None


def _normalize_meal(meal: dict) -> dict:
    """Normalize whitespace and numeric price formatting for meal comparison."""
    normalized = dict(meal)
    normalized["desc"] = " ".join(str(meal.get("desc", "")).split())
    if "price" in normalized:
        price = normalized["price"]
        if isinstance(price, (int, float)) and not isinstance(price, bool):
            normalized["price"] = round(float(price), 2)
        elif isinstance(price, str):
            normalized["price"] = price.strip()
    return normalized


def canonical_week_signature(menu: dict) -> dict | None:
    """Build a week-date-independent signature for a single-week menu.

    Returns ``None`` if the menu spans multiple ISO weeks or contains
    unrecognized keys, ensuring such menus are never skipped as unchanged.
    """
    if not isinstance(menu, dict) or not menu:
        return None
    weeks_seen: set[tuple[int, int]] = set()
    days: dict[str, list[dict]] = {}
    week_meals: list[dict] = []
    for key, meals in menu.items():
        if not isinstance(meals, list):
            return None
        normalized = [_normalize_meal(meal) for meal in meals]
        if DATE_KEY_RE.match(key):
            try:
                dt = datetime.strptime(key, "%Y-%m-%d")
            except ValueError:
                return None
            iso_year, iso_week, iso_weekday = dt.isocalendar()
            weeks_seen.add((iso_year, iso_week))
            if normalized:
                days[str(iso_weekday)] = normalized
        elif WEEK_KEY_RE.match(key):
            parsed = parse_week_key(key)
            if parsed is None:
                return None
            weeks_seen.add(parsed)
            if normalized:
                week_meals = normalized
        else:
            return None
    if len(weeks_seen) != 1:
        return None
    return {"days": days, "week": week_meals}


def is_unchanged_from_latest(
    menu: dict, data_dir: str | Path, week_key: str
) -> bool:
    """True when ``menu`` has the same weekday/week meals as the latest file."""
    new_sig = canonical_week_signature(menu)
    if new_sig is None:
        return False
    latest = latest_week_file(data_dir, up_to_week=week_key)
    if latest is None:
        return False
    try:
        prev_menu = json.loads(latest[1].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    prev_sig = canonical_week_signature(prev_menu)
    if prev_sig is None:
        return False
    # Compare serialized JSON so Python's True == 1.0 does not equate bool and float.
    return json.dumps(prev_sig, sort_keys=True, ensure_ascii=False) == json.dumps(
        new_sig, sort_keys=True, ensure_ascii=False
    )


def retarget_content_hash_link(link: str | None, week_key: str) -> str | None:
    """Replace the ``@<week>`` scope on a content-hash state link."""
    if link is None:
        return None
    return CONTENT_HASH_LINK_RE.sub(rf"\1@{week_key}", link)


def validate_menu_json(menu: dict) -> None:
    """Validate the existing menu JSON contract (decision 2: unchanged shape)."""
    if not isinstance(menu, dict) or not menu:
        raise PublishError("menu JSON must be a non-empty object")
    has_day = any(DATE_KEY_RE.match(k) for k in menu)
    has_week = any(WEEK_KEY_RE.match(k) for k in menu)
    if not (has_day or has_week):
        raise PublishError(
            "menu JSON must contain at least one YYYY-MM-DD day key or "
            "YYYY-Www week key"
        )
    for key, meals in menu.items():
        if not isinstance(meals, list):
            raise PublishError(f"menu[{key!r}] must be a list of meals")
        for meal in meals:
            if not isinstance(meal, dict) or "desc" not in meal:
                raise PublishError(
                    f"menu[{key!r}] entries must be meal objects with a 'desc' key"
                )


def week_key_for(menu: dict, source: str = "first_date", now: datetime | None = None) -> str:
    """Derive the output ``YYYY-WW.json`` name (mirrors the workflow shell)."""
    if source == "first_date":
        dates = sorted(k for k in menu if DATE_KEY_RE.match(k))
        if not dates:
            raise PublishError(
                "no YYYY-MM-DD key in menu JSON to derive the week from"
            )
        first = datetime.strptime(dates[0], "%Y-%m-%d")
        return first.strftime("%G-W%V")
    if source == "week_key":
        weeks = sorted(k for k in menu if WEEK_KEY_RE.match(k))
        if not weeks:
            raise PublishError("no YYYY-Www key in menu JSON")
        return weeks[0]
    if source == "current_week":
        now = now or datetime.today()
        week_start = now - timedelta(days=now.weekday())
        if now.weekday() > 4:  # weekend -> next week (same as extract stage)
            week_start += timedelta(days=7)
        return week_start.strftime("%G-W%V")
    raise PublishError(f"unknown week_key_from source {source!r}")


def publish(menu: dict, data_dir: str | Path, link: str | None, state,
            ttl_weeks: int = 8, week_key_source: str = "first_date",
            now: datetime | None = None,
            carry_forward: bool = False) -> Path | None:
    """Validate, write ``<week>.json`` into ``data_dir``, then mark the link.

    When ``carry_forward`` is true and the menu's normalized weekday/week meals
    match the latest stored week file up to ``week_key``, writing is skipped,
    the original ``link`` is marked processed, and ``None`` is returned.
    Otherwise returns the path of the written file.
    """
    validate_menu_json(menu)
    week_key = week_key_for(menu, week_key_source, now=now)
    data_dir = Path(data_dir)
    if carry_forward and is_unchanged_from_latest(menu, data_dir, week_key):
        if link is not None and state is not None:
            state.add_link(link, ttl_weeks=ttl_weeks)
        return None
    data_dir.mkdir(parents=True, exist_ok=True)
    target = data_dir / f"{week_key}.json"
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(menu, fh, indent=2, ensure_ascii=False, sort_keys=True)
        fh.write("\n")
    if link is not None and state is not None:
        effective_link = retarget_content_hash_link(link, week_key)
        state.add_link(effective_link, ttl_weeks=ttl_weeks)
    return target
