import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  filterLocationsForDate,
  formatDateLocal,
  getDateForIsoWeekAndDay,
  getIsoWeekString,
} from '../../src/menuUtils.js';

describe('formatDateLocal', () => {
  it('pads single-digit months and days with leading zeros', () => {
    assert.equal(formatDateLocal(new Date(2026, 0, 5, 12, 0, 0)), '2026-01-05');
  });

  it('formats double-digit months and days accurately', () => {
    assert.equal(formatDateLocal(new Date(2026, 9, 29, 12, 0, 0)), '2026-10-29');
  });
});

describe('getIsoWeekString', () => {
  it('computes expected ISO week strings for reference dates', () => {
    assert.equal(getIsoWeekString('2026-10-29'), '2026-W44');
    assert.equal(getIsoWeekString('2026-10-30'), '2026-W44');
    assert.equal(getIsoWeekString('2026-11-01'), '2026-W44');
    assert.equal(getIsoWeekString('2026-11-02'), '2026-W45');
  });

  it('handles year-boundary ISO week-year edge cases matching Python %G-W%V', () => {
    assert.equal(getIsoWeekString('2025-12-29'), '2026-W01');
    assert.equal(getIsoWeekString('2026-01-01'), '2026-W01');
    assert.equal(getIsoWeekString('2026-12-31'), '2026-W53');
    assert.equal(getIsoWeekString('2027-01-01'), '2026-W53');
    assert.equal(getIsoWeekString('2027-01-04'), '2027-W01');
    assert.equal(getIsoWeekString('2021-01-01'), '2020-W53');
  });

  it('handles leap day', () => {
    assert.equal(getIsoWeekString('2024-02-29'), '2024-W09');
  });

  it('returns null for invalid or malformed dates', () => {
    assert.equal(getIsoWeekString(''), null);
    assert.equal(getIsoWeekString('2026-02-29'), null);
    assert.equal(getIsoWeekString('not-a-date'), null);
    assert.equal(getIsoWeekString(null), null);
  });
});

describe('filterLocationsForDate', () => {
  const sampleLocations = [
    {
      name: 'Daily and Weekly',
      link: 'https://example.com/both',
      details: ['Card payment'],
      offers: {
        '2026-10-29': [{ desc: 'Daily Dish', price: '8.50' }],
        '2026-W44': [{ desc: 'Weekly Pasta', price: '7.50' }],
      },
    },
    {
      name: 'Daily Only',
      link: 'https://example.com/daily',
      details: [],
      offers: {
        '2026-10-29': [{ desc: 'Schnitzel', price: '9.90' }],
      },
    },
    {
      name: 'Weekly Only',
      link: 'https://example.com/weekly',
      details: ['Lunch 11-14'],
      offers: {
        '2026-W44': [{ desc: 'Curry', price: '8.00' }],
      },
    },
    {
      name: 'Empty Offers',
      link: 'https://example.com/empty',
      details: [],
      offers: {},
    },
    {
      name: 'Missing Offers',
      link: 'https://example.com/missing',
      details: ['Closed'],
    },
  ];

  it('returns an empty array when no date is selected', () => {
    assert.deepEqual(filterLocationsForDate(sampleLocations, ''), []);
  });

  it('extracts daily, weekly, and empty offers per location', () => {
    const result = filterLocationsForDate(sampleLocations, '2026-10-29');
    assert.deepEqual(result, [
      {
        name: 'Daily and Weekly',
        link: 'https://example.com/both',
        details: ['Card payment'],
        meals: {
          day: [{ desc: 'Daily Dish', price: '8.50' }],
          week: [{ desc: 'Weekly Pasta', price: '7.50' }],
        },
      },
      {
        name: 'Daily Only',
        link: 'https://example.com/daily',
        details: [],
        meals: {
          day: [{ desc: 'Schnitzel', price: '9.90' }],
          week: [],
        },
      },
      {
        name: 'Weekly Only',
        link: 'https://example.com/weekly',
        details: ['Lunch 11-14'],
        meals: {
          day: [],
          week: [{ desc: 'Curry', price: '8.00' }],
        },
      },
      {
        name: 'Empty Offers',
        link: 'https://example.com/empty',
        details: [],
        meals: {
          day: [],
          week: [],
        },
      },
      {
        name: 'Missing Offers',
        link: 'https://example.com/missing',
        details: ['Closed'],
        meals: {
          day: [],
          week: [],
        },
      },
    ]);
  });

  it('does not leak Object.prototype properties on crafted date keys', () => {
    const result = filterLocationsForDate(sampleLocations, 'toString');
    assert.equal(result.length, sampleLocations.length);
    for (const loc of result) {
      assert.deepEqual(loc.meals, { day: [], week: [] });
    }
  });
});

describe('getDateForIsoWeekAndDay', () => {
  it('computes dates for normal ISO weeks', () => {
    assert.equal(getDateForIsoWeekAndDay('2026-W51', 1), '2026-12-14');
    assert.equal(getDateForIsoWeekAndDay('2026-W51', 3), '2026-12-16');
    assert.equal(getDateForIsoWeekAndDay('2026-W51', 5), '2026-12-18');
    assert.equal(getDateForIsoWeekAndDay('2026-W51', 7), '2026-12-20');
  });

  it('handles ISO year boundaries and 53-week years', () => {
    assert.equal(getDateForIsoWeekAndDay('2026-W01', 1), '2025-12-29');
    assert.equal(getDateForIsoWeekAndDay('2026-W01', 4), '2026-01-01');
    assert.equal(getDateForIsoWeekAndDay('2026-W53', 4), '2026-12-31');
    assert.equal(getDateForIsoWeekAndDay('2026-W53', 5), '2027-01-01');
    assert.equal(getDateForIsoWeekAndDay('2027-W01', 1), '2027-01-04');
    assert.equal(getDateForIsoWeekAndDay('2020-W53', 5), '2021-01-01');
  });

  it('handles leap day', () => {
    assert.equal(getDateForIsoWeekAndDay('2024-W09', 4), '2024-02-29');
  });

  it('returns null for invalid weeks or weekdays', () => {
    assert.equal(getDateForIsoWeekAndDay('2025-W53', 1), null);
    assert.equal(getDateForIsoWeekAndDay('2026-W54', 1), null);
    assert.equal(getDateForIsoWeekAndDay('2026-W00', 1), null);
    assert.equal(getDateForIsoWeekAndDay('2026-W51', 0), null);
    assert.equal(getDateForIsoWeekAndDay('2026-W51', 8), null);
    assert.equal(getDateForIsoWeekAndDay('bad', 1), null);
  });
});

describe('filterLocationsForDate with carryForward', () => {
  const subwayLocations = [
    {
      name: 'Subway (Sub des Tages)',
      link: 'https://www.subway.com/de-de/campaigns/suboftheday',
      details: ['15 cm 3,99 €'],
      carryForward: true,
      offers: {
        '2026-12-14': [{ desc: 'Mon Sub v1', price: 3.99 }],
        '2026-12-16': [{ desc: 'Wed Sub v1', price: 3.99 }],
        '2026-12-18': [{ desc: 'Fri Sub v1', price: 3.99 }],
        '2026-W51': [{ desc: 'Week Cookie', price: 1.5 }],
        '2027-03-08': [{ desc: 'Mon Sub v2', price: 4.49 }],
        '2027-03-10': [],
        '2027-W10': [{ desc: 'Week Cookie v2', price: 1.7 }],
      },
    },
    {
      name: 'Regular Location',
      link: 'https://example.com',
      details: [],
      offers: {
        '2026-12-14': [{ desc: 'Mon Regular', price: 8.5 }],
      },
    },
  ];

  it('returns empty meals before the first stored week', () => {
    const result = filterLocationsForDate(subwayLocations, '2026-10-29');
    assert.deepEqual(result[0].meals, { day: [], week: [] });
    const prevFri = filterLocationsForDate(subwayLocations, '2026-12-11');
    assert.deepEqual(prevFri[0].meals, { day: [], week: [] });
  });

  it('returns exact meals inside the stored week and empty day meals on weekends', () => {
    const wed = filterLocationsForDate(subwayLocations, '2026-12-16');
    assert.deepEqual(wed[0].meals, {
      day: [{ desc: 'Wed Sub v1', price: 3.99 }],
      week: [{ desc: 'Week Cookie', price: 1.5 }],
    });
    const sat = filterLocationsForDate(subwayLocations, '2026-12-19');
    assert.deepEqual(sat[0].meals, {
      day: [],
      week: [{ desc: 'Week Cookie', price: 1.5 }],
    });
  });

  it('carries forward meals across subsequent weeks, ISO year boundaries, and months', () => {
    const w52Wed = filterLocationsForDate(subwayLocations, '2026-12-23');
    assert.deepEqual(w52Wed[0].meals, {
      day: [{ desc: 'Wed Sub v1', price: 3.99 }],
      week: [{ desc: 'Week Cookie', price: 1.5 }],
    });

    // 2027-01-01 is Friday of 2026-W53
    const y2026w53Fri = filterLocationsForDate(subwayLocations, '2027-01-01');
    assert.deepEqual(y2026w53Fri[0].meals, {
      day: [{ desc: 'Fri Sub v1', price: 3.99 }],
      week: [{ desc: 'Week Cookie', price: 1.5 }],
    });

    // 2027-01-04 is Monday of 2027-W01
    const y2027w01Mon = filterLocationsForDate(subwayLocations, '2027-01-04');
    assert.deepEqual(y2027w01Mon[0].meals, {
      day: [{ desc: 'Mon Sub v1', price: 3.99 }],
      week: [{ desc: 'Week Cookie', price: 1.5 }],
    });

    // 2027-03-01 is Monday of 2027-W09 (still before 2027-W10)
    const w09Mon = filterLocationsForDate(subwayLocations, '2027-03-01');
    assert.deepEqual(w09Mon[0].meals, {
      day: [{ desc: 'Mon Sub v1', price: 3.99 }],
      week: [{ desc: 'Week Cookie', price: 1.5 }],
    });

    // 2027-03-08 is Monday of 2027-W10 (switches to v2)
    const v2Mon = filterLocationsForDate(subwayLocations, '2027-03-08');
    assert.deepEqual(v2Mon[0].meals, {
      day: [{ desc: 'Mon Sub v2', price: 4.49 }],
      week: [{ desc: 'Week Cookie v2', price: 1.7 }],
    });
  });

  it('switches cleanly to a newer menu version without leaking removed or empty days', () => {
    const v2Wed = filterLocationsForDate(subwayLocations, '2027-03-10');
    assert.deepEqual(v2Wed[0].meals, {
      day: [],
      week: [{ desc: 'Week Cookie v2', price: 1.7 }],
    });
    const v2Fri = filterLocationsForDate(subwayLocations, '2027-03-12');
    assert.deepEqual(v2Fri[0].meals, {
      day: [],
      week: [{ desc: 'Week Cookie v2', price: 1.7 }],
    });
    const v2LaterMon = filterLocationsForDate(subwayLocations, '2027-04-05');
    assert.deepEqual(v2LaterMon[0].meals, {
      day: [{ desc: 'Mon Sub v2', price: 4.49 }],
      week: [{ desc: 'Week Cookie v2', price: 1.7 }],
    });
  });

  it('does not affect locations without carryForward enabled', () => {
    const nextWeek = filterLocationsForDate(subwayLocations, '2026-12-21');
    assert.deepEqual(nextWeek[1].meals, { day: [], week: [] });
  });

  it('returns empty meals for crafted prototype keys', () => {
    const result = filterLocationsForDate(subwayLocations, 'toString');
    assert.deepEqual(result[0].meals, { day: [], week: [] });
  });
});
