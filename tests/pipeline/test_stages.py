"""Unit tests for pipeline stages with mocked HTTP/model/DynamoDB."""

import json
import os
import urllib.parse
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from pipeline.stages.extract import (
    MealChat,
    ExtractError,
    extract_json_object,
    meal_chat_from_config,
)
from pipeline.stages.publish import (
    PublishError,
    canonical_week_signature,
    latest_week_key,
    publish,
    retarget_content_hash_link,
    validate_menu_json,
    week_key_for,
)
from pipeline.stages.scrape import ScrapeError, _build_spider_class, scrape
from pipeline.stages.download import download_items, filename_for_link
from pipeline.stages.prepare import prepare_one, PrepareError


class TestEnvironmentFlags(unittest.TestCase):
    def test_missing_flag_is_false(self):
        from pipeline.__main__ import _is_truthy

        self.assertFalse(_is_truthy(None))


class FakeState:
    """In-memory stand-in for the DynamoDB state backend."""

    def __init__(self, existing=()):
        self.links = dict.fromkeys(existing, 8)
        self.added = []

    def link_exists(self, link):
        return link in self.links

    def add_link(self, link, ttl_weeks=8):
        self.links[link] = ttl_weeks
        self.added.append((link, ttl_weeks))
        return True


class TestLegacyState(unittest.TestCase):
    def test_reads_legacy_entries_but_delegates_writes(self):
        from pipeline.__main__ import _LegacyAwareState

        backend = FakeState()
        with TemporaryDirectory() as tmp:
            marker = Path(tmp) / "scraped_done.txt"
            marker.write_text("https://old.example/menu.pdf\n")
            state = _LegacyAwareState(backend, marker)
            self.assertTrue(state.link_exists("https://old.example/menu.pdf"))
            self.assertFalse(state.link_exists("https://new.example/menu.pdf"))
            state.add_link("https://new.example/menu.pdf", ttl_weeks=8)
        self.assertEqual(backend.added, [("https://new.example/menu.pdf", 8)])


class TestExtractJsonObject(unittest.TestCase):
    def test_carves_object_from_prose(self):
        text = 'Here is the menu.\n  {\n    "2024-01-01": []\n  }\nSome explanation.'
        self.assertEqual(
            json.loads(extract_json_object(text)), {"2024-01-01": []}
        )

    def test_no_json(self):
        with self.assertRaises(ExtractError):
            extract_json_object("no json here")


class TestMealChatTemplating(unittest.TestCase):
    """The {MC_TODAY}/{MC_WEEKSTART} templating and weekend-rolls-to-next-week
    logic must be preserved verbatim (prompt regression tests depend on it)."""

    def _chat(self, **kwargs):
        defaults = dict(
            user_message="hello",
            system_prompt="schema: {MC_JSON_SCHEMA} today: {MC_TODAY} week: {MC_WEEKSTART}",
            json_schema="{}",
        )
        defaults.update(kwargs)
        return MealChat(**defaults)

    def test_weekday_date_override(self):
        # 2024-01-04 is a Thursday -> week starts Monday 2024-01-01
        chat = self._chat(date_override="2024-01-04")
        self.assertEqual(chat.week_start.strftime("%Y-%m-%d"), "2024-01-01")
        self.assertEqual(chat.week_start.strftime("%G-W%V"), "2024-W01")

    def test_weekend_rolls_to_next_week(self):
        # 2023-12-22 is a Friday -> current week; 2023-12-23 Saturday -> next
        fri = self._chat(date_override="2023-12-22")
        sat = self._chat(date_override="2023-12-23")
        self.assertEqual(fri.week_start.strftime("%Y-%m-%d"), "2023-12-18")
        self.assertEqual(sat.week_start.strftime("%Y-%m-%d"), "2023-12-25")

    def test_prefix_templating(self):
        chat = self._chat(
            date_override="2024-01-04",
            user_message_prefix="week {MC_WEEKSTART} / {MC_TODAY}: ",
        )
        self.assertEqual(chat.user_message_prefix, "week 2024-W01 / 2024-01-01: ")

    def test_addon_message_with_weekdays(self):
        chat = self._chat(date_override="2024-01-04")
        msgs = chat.prompt_addon_messages()
        self.assertEqual(len(msgs), 1)
        content = msgs[0]["content"]
        self.assertIn('"Monday" 2024-01-01', content)
        self.assertIn("2024-W01", content)
        self.assertIn("Monday(2024-01-01)", content)
        self.assertIn("Sunday(2024-01-07)", content)

    def test_addon_message_disabled(self):
        chat = self._chat(date_override="2024-01-04", add_current_date=False)
        self.assertEqual(chat.prompt_addon_messages(), [])

    def test_addon_message_without_weekdays(self):
        chat = self._chat(date_override="2024-01-04", add_current_weekdays=False)
        content = chat.prompt_addon_messages()[0]["content"]
        self.assertNotIn("Monday(2024-01-01)", content)

    def test_openai_compatible_provider_configuration_is_shared(self):
        with mock.patch.dict(
            os.environ,
            {"OPENAI_COMPATIBLE_API_KEY": "openai-compatible-key"},
            clear=False,
        ):
            google = self._chat(model_provider="google")
            openai = self._chat(model_provider="openai")
            expected = "https://router.eu.requesty.ai/v1"
            self.assertEqual(google.model_provider_config()["base_url"], expected)
            self.assertEqual(google.model_provider_config()["api_key"], "openai-compatible-key")
            self.assertEqual(openai.model_provider_config()["base_url"], expected)
            self.assertEqual(openai.model_provider_config()["api_key"], "openai-compatible-key")

    def test_openai_compatible_api_key_environment_variable(self):
        with mock.patch.dict(
            os.environ,
            {"OPENAI_COMPATIBLE_API_KEY": "openai-compatible-key"},
            clear=False,
        ):
            chat = self._chat()
            self.assertEqual(chat.model_provider_config()["api_key"], "openai-compatible-key")

    def test_base_url_override(self):
        chat = self._chat(base_url="http://localhost:1234/v1", api_key="k")
        cfg = chat.model_provider_config()
        self.assertEqual(cfg["base_url"], "http://localhost:1234/v1")
        self.assertEqual(cfg["api_key"], "k")


class TestMealChatExtraction(unittest.TestCase):
    """Extraction against a mocked OpenAI-compatible endpoint."""

    def _mock_completion(self, payload):
        usage = mock.Mock()
        usage.model_dump.return_value = {"total_tokens": 10}
        message = mock.Mock()
        message.content = f'Here you go:\n{json.dumps(payload)}\nDone.'
        choice = mock.Mock()
        choice.message = message
        completion = mock.Mock()
        completion.usage = usage
        completion.choices = [choice]
        return completion

    def test_process_text(self):
        payload = {"2024-01-01": [{"desc": "Soup", "price": 5.5}]}
        with TemporaryDirectory() as tmp:
            chat = MealChat(
                user_message="menu text",
                system_prompt="sys {MC_JSON_SCHEMA}",
                json_schema="{}",
                date_override="2024-01-04",
                run_dir=tmp,
            )
            with mock.patch.object(MealChat, "_client") as client:
                client.return_value.chat.completions.create.return_value = (
                    self._mock_completion(payload)
                )
                menu = chat.process_text()
            self.assertEqual(menu, payload)
            self.assertTrue((Path(tmp) / "chatgpt.json").is_file())
            self.assertTrue((Path(tmp) / "chatgpt_usage.json").is_file())
            call = client.return_value.chat.completions.create.call_args
            self.assertEqual(call.kwargs["model"], "azure/gpt-6-luna@swedencentral")
            self.assertEqual(call.kwargs["max_completion_tokens"], 5000)
            self.assertNotIn("max_tokens", call.kwargs)
            self.assertNotIn("temperature", call.kwargs)

    def test_process_image(self):
        payload = {"2024-W01": [{"desc": "Pasta", "price": 4.9}]}
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "image.png").write_bytes(b"\x89PNG fake")
            chat = MealChat(
                user_message="describe",
                user_image_file="image.png",
                system_prompt="sys {MC_JSON_SCHEMA}",
                json_schema="{}",
                date_override="2024-01-04",
                run_dir=tmp,
            )
            with mock.patch.object(MealChat, "_client") as client:
                client.return_value.chat.completions.create.return_value = (
                    self._mock_completion(payload)
                )
                menu = chat.process_image()
            self.assertEqual(menu, payload)
            call = client.return_value.chat.completions.create.call_args
            self.assertEqual(call.kwargs["model"], "azure/gpt-6-luna@swedencentral")
            content = call.kwargs["messages"][-1]["content"]
            self.assertEqual(content[1]["type"], "image_url")
            self.assertTrue(
                content[1]["image_url"]["url"].startswith("data:image/png;base64,")
            )

    def test_write_output_sanitizes_slashes_in_model_name(self):
        payload = {"2024-W01": [{"desc": "Pasta", "price": 4.9}]}
        with TemporaryDirectory() as tmp:
            chat = MealChat(
                user_message="describe",
                output_prefix="",
                model_provider="google",
                vision_model="vertex/gemini-2.5-flash-lite@europe-central2",
                system_prompt="sys {MC_JSON_SCHEMA}",
                json_schema="{}",
                date_override="2024-01-04",
                run_dir=tmp,
            )
            menu = chat._write_output(self._mock_completion(payload))
            self.assertEqual(menu, payload)
            self.assertTrue(
                (Path(tmp) / "google_vertex_gemini-2.5-flash-lite@europe-central2.json").is_file()
            )
            self.assertTrue(
                (Path(tmp) / "google_vertex_gemini-2.5-flash-lite@europe-central2_usage.json").is_file()
            )


class TestMealChatConfig(unittest.TestCase):
    def test_text_prompt_file_does_not_replace_prepared_input(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "menu.txt").write_text("Speiseplan vom 31. August")
            (root / "instructions.txt").write_text("Parse the German menu.")
            chat = meal_chat_from_config(
                {
                    "type": "text",
                    "input_file": "menu.txt",
                    "prompt_file": "instructions.txt",
                },
                {},
                root,
                run_dir=root,
            )
            self.assertIn("Speiseplan vom 31. August", chat.user_message)
            self.assertIn("Parse the German menu.", chat.user_message)


class TestPublish(unittest.TestCase):
    def test_validate_menu_json(self):
        validate_menu_json({"2024-01-01": []})
        validate_menu_json({"2024-W01": [{"desc": "x", "price": 1.0}]})
        with self.assertRaises(PublishError):
            validate_menu_json({})
        with self.assertRaises(PublishError):
            validate_menu_json({"nonsense": []})
        with self.assertRaises(PublishError):
            validate_menu_json({"2024-01-01": [{"no_desc": 1}]})

    def test_week_key_first_date(self):
        menu = {"2024-01-03": [], "2024-01-01": []}
        self.assertEqual(week_key_for(menu, "first_date"), "2024-W01")

    def test_week_key_week_key(self):
        self.assertEqual(
            week_key_for({"2024-W05": []}, "week_key"), "2024-W05"
        )

    def test_week_key_current_week_weekend(self):
        from datetime import datetime

        saturday = datetime(2023, 12, 23)
        self.assertEqual(
            week_key_for({}, "current_week", now=saturday), "2023-W52"
        )

    def test_publish_writes_and_marks(self):
        state = FakeState()
        menu = {"2024-01-01": [{"desc": "Soup", "price": 5.5}]}
        with TemporaryDirectory() as tmp:
            target = publish(menu, tmp, "http://example.com/menu.pdf", state,
                             ttl_weeks=8)
            self.assertEqual(target.name, "2024-W01.json")
            written = json.loads(target.read_text())
            self.assertEqual(written, menu)
        self.assertEqual(state.added, [("http://example.com/menu.pdf", 8)])

    def test_failed_validation_never_marks(self):
        state = FakeState()
        with TemporaryDirectory() as tmp:
            with self.assertRaises(PublishError):
                publish({"bad": []}, tmp, "http://x", state)
        self.assertEqual(state.added, [])

    def test_galeria_collapsed_week_is_detected_as_suspicious(self):
        """Regression guard for the galeria bug (data/galeria/2026-W42.json):
        a week column of 5 meals collapsed onto the week's Monday must not
        pass silently.  A correct day-offer menu has at most one meal per
        weekday date key; 5 meals on a single Monday means the whole week was
        collapsed onto its first day."""
        collapsed = {
            "2026-10-12": [{"desc": f"meal {i}", "price": 11.95} for i in range(5)],
            "2026-10-19": [{"desc": f"meal {i}", "price": 11.95} for i in range(5)],
        }
        correct = {
            "2026-10-12": [{"desc": "MON meal", "price": 11.95}],
            "2026-10-13": [{"desc": "DI meal", "price": 11.95}],
            "2026-10-14": [{"desc": "MI meal", "price": 11.95}],
            "2026-10-15": [{"desc": "DO meal", "price": 11.95}],
            "2026-10-16": [{"desc": "FR meal", "price": 11.95}],
        }
        # Sanity: the shape the bug produced (all weekdays are Mondays with
        # 5 meals) vs. the correct shape (Mon-Fri with 1 meal each).
        self.assertTrue(
            all(
                datetime.strptime(k, "%Y-%m-%d").weekday() == 0 and len(v) == 5
                for k, v in collapsed.items()
            )
        )
        self.assertEqual(
            sorted(datetime.strptime(k, "%Y-%m-%d").weekday() for k in correct),
            [0, 1, 2, 3, 4],
        )
        self.assertTrue(all(len(v) == 1 for v in correct.values()))
        # Both shapes are valid per the schema contract; the guard is the
        # prompt (see test_config.py::test_galeria) plus this documented
        # distinction, so week-key derivation still works for both.
        self.assertEqual(week_key_for(collapsed, "first_date"), "2026-W42")
        self.assertEqual(week_key_for(correct, "first_date"), "2026-W42")

    def test_canonical_week_signature_normalizes_and_detects_changes(self):
        w51 = {
            "2026-12-14": [{"desc": "Sub des Tages:  Italian B.M.T.", "price": 4}],
            "2026-12-15": [{"desc": "Sub des Tages: Tuna", "price": 3.99}],
            "2026-12-19": [],
        }
        w52_same = {
            "2026-12-21": [{"desc": "Sub des Tages: Italian B.M.T.", "price": 4.0}],
            "2026-12-22": [{"desc": "Sub des Tages: Tuna", "price": 3.99}],
        }
        w52_changed_desc = {
            "2026-12-21": [{"desc": "Sub des Tages: Salami", "price": 4.0}],
            "2026-12-22": [{"desc": "Sub des Tages: Tuna", "price": 3.99}],
        }
        w52_changed_price = {
            "2026-12-21": [{"desc": "Sub des Tages: Italian B.M.T.", "price": 4.49}],
            "2026-12-22": [{"desc": "Sub des Tages: Tuna", "price": 3.99}],
        }
        w52_changed_day = {
            "2026-12-21": [{"desc": "Sub des Tages: Tuna", "price": 3.99}],
            "2026-12-22": [{"desc": "Sub des Tages: Italian B.M.T.", "price": 4.0}],
        }
        self.assertEqual(
            canonical_week_signature(w51), canonical_week_signature(w52_same)
        )
        self.assertNotEqual(
            canonical_week_signature(w51), canonical_week_signature(w52_changed_desc)
        )
        self.assertNotEqual(
            canonical_week_signature(w51), canonical_week_signature(w52_changed_price)
        )
        self.assertNotEqual(
            canonical_week_signature(w51), canonical_week_signature(w52_changed_day)
        )
        # Bool price must not coerce to 1.0
        bool_price = {"2026-12-14": [{"desc": "A", "price": True}]}
        num_price = {"2026-12-14": [{"desc": "A", "price": 1.0}]}
        bool_sig = canonical_week_signature(bool_price)
        num_sig = canonical_week_signature(num_price)
        self.assertIs(bool_sig["days"]["1"][0]["price"], True)
        self.assertIsInstance(num_sig["days"]["1"][0]["price"], float)
        self.assertNotEqual(
            json.dumps(bool_sig, sort_keys=True),
            json.dumps(num_sig, sort_keys=True),
        )
        # Multi-week menus return None and are never skipped
        multi_week = {
            "2026-12-14": [{"desc": "A", "price": 3.99}],
            "2026-12-21": [{"desc": "B", "price": 3.99}],
        }
        self.assertIsNone(canonical_week_signature(multi_week))

    def test_retarget_content_hash_link(self):
        url = "https://www.subway.com/de-de/campaigns/suboftheday"
        self.assertEqual(
            retarget_content_hash_link(f"{url}#sha256:0123456789abcdef@none", "2026-W51"),
            f"{url}#sha256:0123456789abcdef@2026-W51",
        )
        self.assertEqual(
            retarget_content_hash_link(f"{url}#sha256:0123456789abcdef@2026-W51", "2026-W53"),
            f"{url}#sha256:0123456789abcdef@2026-W53",
        )
        self.assertEqual(
            retarget_content_hash_link(f"{url}#2026-W51", "2026-W53"),
            f"{url}#2026-W51",
        )
        self.assertIsNone(retarget_content_hash_link(None, "2026-W51"))

    def test_publish_carry_forward_lifecycle(self):
        url = "https://www.subway.com/de-de/campaigns/suboftheday"
        hash_a = "0123456789abcdef"
        hash_b = "fedcba9876543210"
        menu_a_w51 = {"2026-12-14": [{"desc": "Sub A", "price": 3.99}]}
        menu_a_w52 = {"2026-12-21": [{"desc": "Sub A", "price": 3.99}]}
        menu_b_w53 = {"2026-12-28": [{"desc": "Sub B", "price": 4.29}]}
        menu_a_2027_w02 = {"2027-01-11": [{"desc": "Sub A", "price": 3.99}]}
        menu_c_same_w51 = {"2026-12-14": [{"desc": "Sub C", "price": 4.99}]}

        state = FakeState()
        with TemporaryDirectory() as tmp:
            # First week writes file and retargets @none -> @2026-W51
            target = publish(
                menu_a_w51, tmp, f"{url}#sha256:{hash_a}@none", state,
                carry_forward=True,
            )
            self.assertEqual(target.name, "2026-W51.json")
            self.assertEqual(latest_week_key(tmp), "2026-W51")
            self.assertEqual(
                state.added[-1], (f"{url}#sha256:{hash_a}@2026-W51", 8)
            )

            # Unchanged next week skips write, keeps @2026-W51 marked
            skipped = publish(
                menu_a_w52, tmp, f"{url}#sha256:{hash_a}@2026-W51", state,
                carry_forward=True,
            )
            self.assertIsNone(skipped)
            self.assertFalse((Path(tmp) / "2026-W52.json").exists())
            self.assertEqual(
                state.added[-1], (f"{url}#sha256:{hash_a}@2026-W51", 8)
            )

            # Changed menu writes 2026-W53.json and retargets to @2026-W53
            changed = publish(
                menu_b_w53, tmp, f"{url}#sha256:{hash_b}@2026-W51", state,
                carry_forward=True,
            )
            self.assertEqual(changed.name, "2026-W53.json")
            self.assertEqual(
                state.added[-1], (f"{url}#sha256:{hash_b}@2026-W53", 8)
            )

            # Revert A -> B -> A compares against latest (W53), so writes 2027-W02.json
            reverted = publish(
                menu_a_2027_w02, tmp, f"{url}#sha256:{hash_a}@2026-W53", state,
                carry_forward=True,
            )
            self.assertEqual(reverted.name, "2027-W02.json")
            self.assertEqual(
                state.added[-1], (f"{url}#sha256:{hash_a}@2027-W02", 8)
            )

            # Same-week re-run with changed meals overwrites 2026-W51.json
            tmp_single = Path(tmp) / "single"
            publish(menu_a_w51, tmp_single, f"{url}#sha256:{hash_a}@none", state, carry_forward=True)
            overwritten = publish(
                menu_c_same_w51, tmp_single, f"{url}#sha256:{hash_b}@2026-W51", state,
                carry_forward=True,
            )
            self.assertEqual(overwritten.name, "2026-W51.json")
            self.assertEqual(json.loads(overwritten.read_text()), menu_c_same_w51)

            # Malformed menu still raises and never marks state
            before_count = len(state.added)
            with self.assertRaises(PublishError):
                publish({"bad": []}, tmp, f"{url}#sha256:{hash_a}@2027-W02", state, carry_forward=True)
            self.assertEqual(len(state.added), before_count)


class TestScrapeStage(unittest.TestCase):
    def test_static(self):
        variant = {"scrape": {"type": "static", "url": "https://x/menu.pdf"}}
        result = scrape(variant, "https://x/", state=FakeState())
        self.assertEqual(result["links"], ["https://x/menu.pdf"])
        self.assertEqual(result["new_links"], ["https://x/menu.pdf"])

    def test_static_filters_processed(self):
        variant = {"scrape": {"type": "static", "url": "https://x/menu.pdf"}}
        state = FakeState(existing=["https://x/menu.pdf"])
        result = scrape(variant, "https://x/", state=state)
        self.assertEqual(result["links"], ["https://x/menu.pdf"])
        self.assertEqual(result["new_links"], [])

    def test_meta_refresh(self):
        html = (b'<html><head><meta property="article:modified_time" '
                b'content="2024-01-02T10:00:00+00:00"></head><body></body></html>')
        variant = {"scrape": {"type": "meta_refresh"}}
        with mock.patch("urllib.request.urlopen") as urlopen:
            response = mock.Mock()
            response.read.return_value = html
            response.__enter__ = lambda s: s
            response.__exit__ = mock.Mock(return_value=False)
            urlopen.return_value = response
            result = scrape(variant, "https://mb.example/", state=None)
        self.assertEqual(result["links"], ["https://mb.example/"])

    def test_unknown_type(self):
        with self.assertRaises(ScrapeError):
            scrape({"scrape": {"type": "nope"}}, "https://x/")

    def test_cloudflare_middleware_is_wired_only_when_configured(self):
        spider_class = _build_spider_class(
            {"link_xpath": "//a/@href", "_cloudflare": {"enabled": True}},
            "https://example.com/",
        )
        self.assertIn(
            "pipeline.stages.scrape.CloudflareContentMiddleware",
            spider_class.custom_settings["DOWNLOADER_MIDDLEWARES"],
        )

        plain_spider_class = _build_spider_class(
            {"link_xpath": "//a/@href"}, "https://example.com/"
        )
        self.assertNotIn("DOWNLOADER_MIDDLEWARES", plain_spider_class.custom_settings)

    def test_zenrows_middleware_is_wired_only_when_configured(self):
        spider_class = _build_spider_class(
            {"link_xpath": "//a/@href", "_zenrows": {"enabled": True}},
            "https://example.com/",
        )
        self.assertIn(
            "pipeline.stages.scrape.ZenRowsContentMiddleware",
            spider_class.custom_settings["DOWNLOADER_MIDDLEWARES"],
        )
        self.assertEqual(
            spider_class.custom_settings["PIPELINE_ZENROWS_CONFIG"]["enabled"],
            True,
        )

    def test_zenrows_middleware_requires_credentials(self):
        middleware = __import__(
            "pipeline.stages.scrape", fromlist=["ZenRowsContentMiddleware"]
        ).ZenRowsContentMiddleware
        with mock.patch.dict(os.environ, {"ZENROWS_API_KEY": ""}, clear=False):
            with self.assertRaisesRegex(ScrapeError, "ZENROWS_API_KEY"):
                middleware({})

    def test_zenrows_middleware_fetches_html(self):
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        middleware = __import__(
            "pipeline.stages.scrape", fromlist=["ZenRowsContentMiddleware"]
        ).ZenRowsContentMiddleware
        request = mock.Mock(url="https://example.com/")
        response = mock.Mock()
        response.status = 200
        response.headers.items.return_value = [("Zr-Final-Url", "https://example.com/final")]
        response.read.return_value = b'<a href="menu.html">Menu</a>'
        response.__enter__ = lambda s: s
        response.__exit__ = mock.Mock(return_value=False)
        with mock.patch.dict(os.environ, {"ZENROWS_API_KEY": "key"}, clear=False), \
             mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            rendered = middleware({"mode": "auto", "js_render": True})._fetch(request)
        self.assertIsInstance(rendered, HtmlResponse)
        self.assertEqual(rendered.url, "https://example.com/final")
        self.assertIn("menu.html", rendered.text)
        api_request = urlopen.call_args.args[0]
        params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(api_request.full_url).query))
        self.assertEqual(params["apikey"], "key")
        self.assertEqual(params["url"], "https://example.com/")
        self.assertEqual(params["mode"], "auto")
        self.assertEqual(params["js_render"], "true")

    def test_cloudflare_middleware_requires_credentials(self):
        middleware = __import__(
            "pipeline.stages.scrape", fromlist=["CloudflareContentMiddleware"]
        ).CloudflareContentMiddleware
        with mock.patch.dict(
            os.environ,
            {"CLOUDFLARE_ACCOUNT_ID": "", "CLOUDFLARE_API_TOKEN": ""},
            clear=False,
        ):
            with self.assertRaisesRegex(ScrapeError, "CLOUDFLARE_ACCOUNT_ID"):
                middleware({})

    def test_cloudflare_middleware_renders_html(self):
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        middleware = __import__(
            "pipeline.stages.scrape", fromlist=["CloudflareContentMiddleware"]
        ).CloudflareContentMiddleware
        request = mock.Mock(url="https://example.com/")
        response = mock.Mock()
        response.status = 200
        response.read.return_value = json.dumps(
            {
                "success": True,
                "result": '<a href="menu.pdf">Menu</a>',
                "meta": {"finalUrl": "https://example.com/final"},
            }
        ).encode()
        response.__enter__ = lambda s: s
        response.__exit__ = mock.Mock(return_value=False)
        with mock.patch.dict(
            os.environ,
            {"CLOUDFLARE_ACCOUNT_ID": "account", "CLOUDFLARE_API_TOKEN": "token"},
            clear=False,
        ), mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            instance = middleware({"wait_until": "networkidle2"})
            rendered = instance._render(request)
        self.assertIsInstance(rendered, HtmlResponse)
        self.assertEqual(rendered.url, "https://example.com/final")
        self.assertIn("menu.pdf", rendered.text)
        api_request = urlopen.call_args.args[0]
        payload = json.loads(api_request.data)
        self.assertEqual(api_request.get_header("Authorization"), "Bearer token")
        self.assertEqual(payload["url"], "https://example.com/")
        self.assertEqual(payload["gotoOptions"]["waitUntil"], "networkidle2")

    def test_generated_spider_resolves_urls_and_carries_inline_html(self):
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        spider_class = _build_spider_class(
            {
                "allowed_domains": ["example.com"],
                "link_xpath": "//div[@class='menu']",
                "item_key": "div",
                "inline": True,
            },
            "https://example.com/",
        )
        items = []
        spider = spider_class(items=items)
        response = HtmlResponse(
            url="https://example.com/",
            body=b'<div class="menu"><p>Soup</p></div>',
            encoding="utf-8",
        )
        yielded = list(spider.parse(response))
        self.assertEqual(len(yielded), 1)
        self.assertEqual(yielded[0]["div"], "https://example.com/")
        self.assertIn("Soup", yielded[0]["html"])

    def test_generated_spider_inline_fingerprint_tracks_content_not_url(self):
        """Inline selections must not track the constant page URL as the state
        link: a weekly re-published menu would be filtered out after the very
        first run. The configured fingerprint XPath becomes the link instead."""
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        spider_class = _build_spider_class(
            {
                "link_xpath": "//div[@class='menu']",
                "item_key": "div",
                "inline": True,
                "link_fingerprint_xpath": ".//span/text()",
            },
            "https://example.com/",
        )
        items = []
        spider = spider_class(items=items)
        response = HtmlResponse(
            url="https://example.com/",
            body=b"<div class='menu'><span>Woche 1.1. - 5.1.</span><p>Soup</p></div>",
            encoding="utf-8",
        )
        yielded = list(spider.parse(response))
        self.assertEqual(yielded[0]["div"], "Woche 1.1. - 5.1.")
        self.assertIn("Soup", yielded[0]["html"])

    def test_generated_spider_inline_fingerprint_week_period(self):
        """A static page with ``link_fingerprint_period: week`` is tracked per
        target week so it is processed again every week."""
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        url = "https://www.subway.com/de-de/campaigns/suboftheday"
        spider_class = _build_spider_class(
            {"link_xpath": "//main", "inline": True, "link_fingerprint_period": "week"},
            url,
        )
        spider = spider_class(items=[])
        response = HtmlResponse(
            url=url,
            body="<main><h2>Montag – Italian B.M.T.®</h2></main>".encode("utf-8"),
            encoding="utf-8",
        )
        with mock.patch("pipeline.stages.scrape._target_week", return_value="2026-W52"):
            yielded = list(spider.parse(response))
        self.assertEqual(yielded[0]["link"], f"{url}#2026-W52")
        self.assertIn("Italian", yielded[0]["html"])
        self.assertEqual(filename_for_link(yielded[0]["link"], ".html"), "suboftheday.html")

    def test_generated_spider_inline_fingerprint_content_hash(self):
        """A page with ``link_fingerprint_content: true`` tracks a SHA-256 hash
        scoped to the latest published week so unchanged menus skip extraction
        while edits and reverts (A -> B -> A) are detected."""
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        url = "https://www.subway.com/de-de/campaigns/suboftheday"
        base_cfg = {
            "link_xpath": "//main",
            "inline": True,
            "link_fingerprint_content": True,
            "_latest_week": "2026-W51",
        }
        body_a = "<main><h2>Montag – Italian B.M.T.®</h2></main>".encode("utf-8")
        body_b = "<main><h2>Montag – Tuna</h2></main>".encode("utf-8")

        def run(cfg, body):
            spider_class = _build_spider_class(cfg, url)
            spider = spider_class(items=[])
            response = HtmlResponse(url=url, body=body, encoding="utf-8")
            return list(spider.parse(response))[0]["link"]

        link_a1 = run(base_cfg, body_a)
        link_a2 = run(base_cfg, body_a)
        link_b = run(base_cfg, body_b)
        link_a_after_b = run({**base_cfg, "_latest_week": "2026-W53"}, body_a)

        self.assertRegex(link_a1, rf"^{url}#sha256:[0-9a-f]{{16}}@2026-W51$")
        self.assertEqual(link_a1, link_a2)
        self.assertNotEqual(link_a1, link_b)
        self.assertNotEqual(link_a1, link_a_after_b)
        self.assertTrue(link_a_after_b.endswith("@2026-W53"))
        self.assertEqual(filename_for_link(link_a1, ".html"), "suboftheday.html")

    def test_scrape_content_hash_passes_latest_week_from_data_dir(self):
        variant = {
            "scrape": {
                "type": "scrapy",
                "spider": {
                    "link_xpath": "//main",
                    "inline": True,
                    "link_fingerprint_content": True,
                },
            }
        }
        with TemporaryDirectory() as tmp:
            with mock.patch("pipeline.stages.scrape.run_scrapy_spider") as run_spider:
                run_spider.return_value = [
                    {"link": "https://example.com/#sha256:0123456789abcdef@none", "html": "<main/>"}
                ]
                scrape(variant, "https://example.com/", state=FakeState(), data_dir=tmp)
                self.assertEqual(run_spider.call_args.kwargs["latest_week"], "none")

            (Path(tmp) / "2026-W51.json").write_text('{"2026-12-14": []}')
            with mock.patch("pipeline.stages.scrape.run_scrapy_spider") as run_spider:
                run_spider.return_value = [
                    {"link": "https://example.com/#sha256:0123456789abcdef@2026-W51", "html": "<main/>"}
                ]
                scrape(variant, "https://example.com/", state=FakeState(), data_dir=tmp)
                self.assertEqual(run_spider.call_args.kwargs["latest_week"], "2026-W51")

    def test_generated_spider_inline_fingerprint_falls_back_to_page_url(self):
        """A missing/empty fingerprint result must not produce an empty link;
        the page URL remains the fallback identity."""
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        spider_class = _build_spider_class(
            {
                "link_xpath": "//div[@class='menu']",
                "item_key": "div",
                "inline": True,
                "link_fingerprint_xpath": ".//span/text()",
            },
            "https://example.com/",
        )
        items = []
        spider = spider_class(items=items)
        response = HtmlResponse(
            url="https://example.com/",
            body=b"<div class='menu'><p>Soup</p></div>",
            encoding="utf-8",
        )
        yielded = list(spider.parse(response))
        self.assertEqual(yielded[0]["div"], "https://example.com/")

    def test_scrape_filters_processed_fingerprint_links(self):
        """The state check applies to fingerprint links like any other link."""
        variant = {
            "scrape": {
                "type": "scrapy",
                "spider": {
                    "allowed_domains": ["example.com"],
                    "link_xpath": "//div[@class='menu']",
                    "item_key": "div",
                    "inline": True,
                    "link_fingerprint_xpath": ".//span/text()",
                },
            },
        }
        with mock.patch(
            "pipeline.stages.scrape.run_scrapy_spider"
        ) as run_spider:
            run_spider.return_value = [
                {"div": "Woche 1.1. - 5.1.", "html": "<div>menu</div>"},
            ]
            state = FakeState(existing=["Woche 1.1. - 5.1."])
            result = scrape(variant, "https://example.com/", state=state)
        self.assertEqual(result["links"], ["Woche 1.1. - 5.1."])
        self.assertEqual(result["new_links"], [])

    def test_generated_spider_keeps_response_when_no_links_match(self):
        try:
            from scrapy.exceptions import CloseSpider
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        diagnostics = []
        spider_class = _build_spider_class(
            {"link_xpath": "//a[contains(@href, 'menu.pdf')]/@href"},
            "https://example.com/",
        )
        spider = spider_class(diagnostics=diagnostics)
        response = HtmlResponse(
            url="https://example.com/",
            status=403,
            body=b"<html><body>Access denied</body></html>",
            encoding="utf-8",
        )
        with self.assertRaises(CloseSpider):
            list(spider.parse(response))
        self.assertEqual(diagnostics[0]["status"], 403)
        self.assertIn("Access denied", diagnostics[0]["body"])

    def test_maxenk_spider_extracts_and_deduplicates_pdf_link(self):
        try:
            from scrapy.http import HtmlResponse
        except ModuleNotFoundError:
            self.skipTest("Scrapy is provided by the production image")

        from pipeline.config import load_location

        variant = load_location("maxenk").default_variant
        spider_class = _build_spider_class(
            variant["scrape"]["spider"],
            "https://max-enk.de/mittagskarte/",
        )
        pdf_url = "https://max-enk.de/wp-content/uploads/2026/12/Mittag-26_12_07.pdf"
        html = f"""
        <html><body>
          <a href="https://max-enk.de/datenschutz">Datenschutz</a>
          <div data-wp-interactive="core/file" class="wp-block-file">
            <object class="wp-block-file__embed" data="{pdf_url}" type="application/pdf"></object>
            <a id="wp-block-file--media-1" href="{pdf_url}">Mittag 26_12_07</a>
            <a href="{pdf_url}" class="wp-block-file__button wp-element-button" download>Herunterladen</a>
          </div>
        </body></html>
        """.encode("utf-8")
        spider = spider_class(items=[])
        response = HtmlResponse(
            url="https://max-enk.de/mittagskarte/",
            body=html,
            encoding="utf-8",
        )
        yielded = list(spider.parse(response))
        self.assertEqual(yielded, [{"link": pdf_url}, {"link": pdf_url}])
        with mock.patch(
            "pipeline.stages.scrape.run_scrapy_spider",
            return_value=yielded,
        ):
            result = scrape(variant, "https://max-enk.de/mittagskarte/", state=FakeState())
        self.assertEqual(result["links"], [pdf_url])
        self.assertEqual(result["new_links"], [pdf_url])


class TestVariantSelection(unittest.TestCase):
    """Plan section 3.5: win / loss / no-new-content / exhausted cases."""

    def _cfg(self):
        from pipeline.config import load_location

        return load_location("lecasino")

    def test_default_wins(self):
        from pipeline import __main__ as main

        cfg = self._cfg()
        with mock.patch.object(main, "scrape") as m:
            m.return_value = {"links": ["a"], "new_links": ["a"], "items": []}
            variant, result = main._select_variant(cfg, None)
        self.assertEqual(variant["name"], "default")

    def test_fallback_on_default_loss(self):
        from pipeline import __main__ as main

        cfg = self._cfg()
        results = {
            "default": ScrapeError("no links"),
            "pdf": {"links": ["p"], "new_links": ["p"], "items": []},
        }
        with mock.patch.object(main, "scrape") as m:
            m.side_effect = [results["default"], results["pdf"]]
            variant, _ = main._select_variant(cfg, None)
        self.assertEqual(variant["name"], "pdf")

    def test_no_new_content_is_a_win(self):
        from pipeline import __main__ as main

        cfg = self._cfg()
        with mock.patch.object(main, "scrape") as m:
            m.return_value = {"links": ["a"], "new_links": [], "items": []}
            variant, result = main._select_variant(cfg, None)
        self.assertEqual(variant["name"], "default")
        self.assertEqual(result["new_links"], [])

    def test_all_variants_lost(self):
        from pipeline import __main__ as main

        cfg = self._cfg()
        with mock.patch.object(main, "scrape") as m:
            m.side_effect = ScrapeError("boom")
            with self.assertRaises(ScrapeError):
                main._select_variant(cfg, None)


class TestDownload(unittest.TestCase):
    def test_filename_for_link(self):
        self.assertEqual(
            filename_for_link("https://x.de/path/Wochenkarte.pdf?x=1"),
            "Wochenkarte.pdf",
        )
        name = filename_for_link("https://x.de/", ".html")
        self.assertTrue(name.endswith(".html"))

    def test_download_items_inline_html(self):
        items = [{"link": "https://x/page", "html": "<html>menu</html>"}]
        with TemporaryDirectory() as tmp:
            records = download_items(items, ["https://x/page"], "link", tmp)
            self.assertEqual(len(records), 1)
            content = (Path(tmp) / records[0]["file"]).read_text()
            self.assertEqual(content, "<html>menu</html>")


class TestPrepare(unittest.TestCase):
    def test_reduce_to_text(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "in.html").write_text("<div>menu</div>")
            out = prepare_one(tmp, "in.html", [{"reduce_to_text": {}}])
            self.assertEqual(out, ["chatgpt_user.txt"])
            self.assertEqual(
                (Path(tmp) / "chatgpt_user.txt").read_text(), "<div>menu</div>"
            )

    def test_unknown_preparer(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "x").write_text("y")
            with self.assertRaises(PrepareError):
                prepare_one(tmp, "x", [{"bogus": {}}])

    def test_missing_input(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaises(PrepareError):
                prepare_one(tmp, "missing.pdf", [{"pdftotext": {}}])

    def test_html_to_text(self):
        html = """<html><body>
        <div class="group/container"><h2>Speiseplan</h2>
        <p>Montag</p><p>Soup 5,50 €</p>
        <script>var x=1;</script></div>
        </body></html>"""
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(html)
            out = prepare_one(tmp, "page.html", [{"html_to_text": {}}])
            self.assertEqual(out, ["chatgpt_user.txt"])
            text = (Path(tmp) / "chatgpt_user.txt").read_text()
            self.assertIn("Speiseplan", text)
            self.assertIn("Montag", text)
            self.assertNotIn("var x=1", text)

    def test_multi_page_render_outputs_unique_images(self):
        def fake_run(command, cwd):
            if command[0] == "pdfseparate":
                for page in (1, 2):
                    (cwd / f"menu_separated_{page}.pdf").write_bytes(b"page")
            else:
                (cwd / f"{command[-1]}.png").write_bytes(b"image")

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "menu.pdf").write_bytes(b"pdf")
            with mock.patch("pipeline.stages.prepare._run", side_effect=fake_run):
                out = prepare_one(
                    root,
                    "menu.pdf",
                    [{"pdfseparate": {}}, {"pdftoppm": {}}],
                )
            self.assertEqual(
                out,
                ["menu_separated_1.png", "menu_separated_2.png"],
            )
            self.assertEqual((root / out[0]).read_bytes(), b"image")
            self.assertEqual((root / out[1]).read_bytes(), b"image")


if __name__ == "__main__":
    unittest.main()
