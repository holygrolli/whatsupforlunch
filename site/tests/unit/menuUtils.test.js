import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  filterLocationsForDate,
  formatDateLocal,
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
