const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

export function formatDateLocal(date = new Date()) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function getIsoWeekString(dateString) {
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

  const isoDay = date.getUTCDay() || 7;
  date.setUTCDate(date.getUTCDate() + 4 - isoDay);
  const isoYear = date.getUTCFullYear();
  const yearStart = new Date(Date.UTC(isoYear, 0, 1));
  yearStart.setUTCFullYear(isoYear);
  const isoWeek = Math.ceil(((date - yearStart) / 86400000 + 1) / 7);
  return `${isoYear}-W${String(isoWeek).padStart(2, '0')}`;
}

export function filterLocationsForDate(locations, selectedDate) {
  if (!selectedDate) {
    return [];
  }
  const selectedWeekString = getIsoWeekString(selectedDate);

  return (locations || []).map((location) => {
    const offers = location.offers || {};
    const day = Object.hasOwn(offers, selectedDate) ? offers[selectedDate] : [];
    const week =
      selectedWeekString && Object.hasOwn(offers, selectedWeekString)
        ? offers[selectedWeekString]
        : [];
    return {
      name: location.name,
      meals: { day, week },
      details: location.details,
      link: location.link,
    };
  });
}
