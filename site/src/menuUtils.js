const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const ISO_WEEK_RE = /^(\d{4})-W(\d{2})$/;

export function formatDateLocal(date = new Date()) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function parseIsoDateUtc(dateString) {
  if (typeof dateString !== 'string') {
    return null;
  }
  const match = ISO_DATE_RE.exec(dateString);
  if (!match) {
    return null;
  }

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);

  const date = new Date(Date.UTC(year, month - 1, day));
  date.setUTCFullYear(year);
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return null;
  }
  return date;
}

export function getIsoWeekString(dateString) {
  const date = parseIsoDateUtc(dateString);
  if (!date) {
    return null;
  }

  const isoDay = date.getUTCDay() || 7;
  date.setUTCDate(date.getUTCDate() + 4 - isoDay);
  const isoYear = date.getUTCFullYear();
  const yearStart = new Date(Date.UTC(isoYear, 0, 1));
  yearStart.setUTCFullYear(isoYear);
  const isoWeek = Math.ceil(((date - yearStart) / 86400000 + 1) / 7);
  return `${isoYear}-W${String(isoWeek).padStart(2, '0')}`;
}

export function getDateForIsoWeekAndDay(weekString, isoWeekday) {
  if (typeof weekString !== 'string') {
    return null;
  }
  const match = ISO_WEEK_RE.exec(weekString);
  if (!match) {
    return null;
  }
  if (!Number.isInteger(isoWeekday) || isoWeekday < 1 || isoWeekday > 7) {
    return null;
  }

  const isoYear = Number(match[1]);
  const isoWeek = Number(match[2]);
  if (isoWeek < 1 || isoWeek > 53) {
    return null;
  }

  const jan4 = new Date(Date.UTC(isoYear, 0, 4));
  jan4.setUTCFullYear(isoYear);
  const jan4IsoDay = jan4.getUTCDay() || 7;
  const week1Monday = new Date(jan4.getTime());
  week1Monday.setUTCDate(jan4.getUTCDate() - jan4IsoDay + 1);

  const target = new Date(week1Monday.getTime());
  target.setUTCDate(week1Monday.getUTCDate() + (isoWeek - 1) * 7 + (isoWeekday - 1));

  const year = String(target.getUTCFullYear()).padStart(4, '0');
  const month = String(target.getUTCMonth() + 1).padStart(2, '0');
  const day = String(target.getUTCDate()).padStart(2, '0');
  const formatted = `${year}-${month}-${day}`;
  return getIsoWeekString(formatted) === weekString ? formatted : null;
}

export function findEffectiveWeek(offers, selectedWeekString) {
  if (!offers || typeof offers !== 'object' || !selectedWeekString) {
    return null;
  }
  let best = null;
  for (const key of Object.keys(offers)) {
    let candidate = null;
    if (ISO_WEEK_RE.test(key)) {
      if (getDateForIsoWeekAndDay(key, 1) !== null) {
        candidate = key;
      }
    } else if (ISO_DATE_RE.test(key)) {
      candidate = getIsoWeekString(key);
    }
    if (candidate && candidate <= selectedWeekString && (best === null || candidate > best)) {
      best = candidate;
    }
  }
  return best;
}

export function filterLocationsForDate(locations, selectedDate) {
  if (!selectedDate) {
    return [];
  }
  const selectedDateUtc = parseIsoDateUtc(selectedDate);
  const selectedWeekString = getIsoWeekString(selectedDate);

  return (locations || []).map((location) => {
    const offers = location.offers || {};
    let day = [];
    let week = [];
    if (location.carryForward === true) {
      if (selectedDateUtc && selectedWeekString) {
        const effectiveWeek = findEffectiveWeek(offers, selectedWeekString);
        if (effectiveWeek) {
          const isoWeekday = selectedDateUtc.getUTCDay() || 7;
          const mappedDate = getDateForIsoWeekAndDay(effectiveWeek, isoWeekday);
          day = mappedDate && Object.hasOwn(offers, mappedDate) ? offers[mappedDate] : [];
          week = Object.hasOwn(offers, effectiveWeek) ? offers[effectiveWeek] : [];
        }
      }
    } else {
      day = Object.hasOwn(offers, selectedDate) ? offers[selectedDate] : [];
      week =
        selectedWeekString && Object.hasOwn(offers, selectedWeekString)
          ? offers[selectedWeekString]
          : [];
    }
    return {
      name: location.name,
      meals: { day, week },
      details: location.details,
      link: location.link,
    };
  });
}
