import fs from 'node:fs';
import { test, expect } from '@playwright/test';

const REFERENCE_DATE = '2026-10-29';
const SECONDARY_DATE = '2026-10-30';
const REFERENCE_WEEK = '2026-W44';
const REFERENCE_TIME_ISO = '2026-10-29T12:00:00+01:00';

const fixtureJson = fs.readFileSync(
  new URL('./fixtures/data.json', import.meta.url),
  'utf8'
);
const fixtureData = JSON.parse(fixtureJson);

const activeLocationsOnReferenceDate = fixtureData.locations.filter((loc) => {
  const dayMeals = loc.offers?.[REFERENCE_DATE] || [];
  const weekMeals = loc.offers?.[REFERENCE_WEEK] || [];
  return dayMeals.length > 0 || weekMeals.length > 0;
});

function collectMealsForDate(dateKey) {
  const meals = new Set();
  for (const loc of fixtureData.locations) {
    for (const meal of loc.offers?.[dateKey] || []) {
      meals.add(meal.desc);
    }
  }
  return meals;
}

const referenceDayMeals = collectMealsForDate(REFERENCE_DATE);
const secondaryDayMeals = collectMealsForDate(SECONDARY_DATE);
const mealOnlyOnReferenceDate = [...referenceDayMeals].find(
  (desc) => !secondaryDayMeals.has(desc)
);
const mealOnlyOnSecondaryDate = [...secondaryDayMeals].find(
  (desc) => !referenceDayMeals.has(desc)
);

if (!mealOnlyOnReferenceDate || !mealOnlyOnSecondaryDate) {
  throw new Error('Fixture must contain distinct daily meals for 2026-10-29 and 2026-10-30');
}

async function loadReferencePage(page, viewport) {
  await page.setViewportSize(viewport);

  const pageErrors = [];
  const failedRequests = [];
  const httpErrors = [];

  page.on('pageerror', (err) => pageErrors.push(err.message));
  page.on('requestfailed', (req) => {
    failedRequests.push(`${req.url()} (${req.failure()?.errorText || 'failed'})`);
  });
  page.on('response', (res) => {
    if (res.status() >= 400) {
      httpErrors.push(`${res.status()} ${res.url()}`);
    }
  });

  await page.route('**/data.json', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: fixtureJson,
    })
  );

  await page.clock.setFixedTime(new Date(REFERENCE_TIME_ISO));
  await page.goto('/', { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);

  await expect(
    page.getByRole('heading', { level: 1, name: "What's up for lunch?" })
  ).toBeVisible();

  const dateInput = page.locator('input[type="date"]');
  await expect(dateInput).toHaveValue(REFERENCE_DATE);

  await expect(page.locator('h2')).toHaveCount(fixtureData.locations.length);
  await expect(page.locator('table')).toHaveCount(activeLocationsOnReferenceDate.length);

  const svgCount = await page.locator('svg').count();
  expect(svgCount).toBeGreaterThanOrEqual(fixtureData.locations.length);

  const containerMaxWidth = await page
    .locator('.container')
    .evaluate((el) => getComputedStyle(el).maxWidth);
  expect(containerMaxWidth).toBe('1000px');

  await expect(page.getByText('Release SNAPSHOT | Source: main')).toBeVisible();

  expect(pageErrors).toEqual([]);
  expect(failedRequests).toEqual([]);
  expect(httpErrors).toEqual([]);

  return { dateInput };
}

test.describe('Lunch Deal UI visual stability', () => {
  test('desktop layout renders reference menus stably', async ({ page }) => {
    await loadReferencePage(page, { width: 1280, height: 720 });
    await expect(page).toHaveScreenshot('desktop-menus.png', { fullPage: true });
  });

  test('date picker opens cleanly and updates daily menus', async ({ page }) => {
    const { dateInput } = await loadReferencePage(page, {
      width: 1280,
      height: 720,
    });

    const box = await dateInput.boundingBox();
    expect(box).not.toBeNull();

    // Open the native calendar popup by clicking its picker icon on the right edge.
    await page.mouse.click(box.x + box.width - 10, box.y + box.height / 2);
    await page.evaluate(
      () =>
        new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve))
        )
    );

    await expect(page).toHaveScreenshot('desktop-datepicker-open.png', {
      fullPage: false,
    });

    await page.keyboard.press('Escape');
    await dateInput.fill(SECONDARY_DATE);
    await expect(dateInput).toHaveValue(SECONDARY_DATE);

    await expect(page.getByText(mealOnlyOnSecondaryDate, { exact: true })).toBeVisible();
    await expect(page.getByText(mealOnlyOnReferenceDate, { exact: true })).toHaveCount(0);
  });

  test('mobile layout renders reference menus stably', async ({ page }) => {
    await loadReferencePage(page, { width: 390, height: 844 });

    const hasHorizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth
    );
    expect(hasHorizontalOverflow).toBe(false);

    await expect(page).toHaveScreenshot('mobile-menus.png', { fullPage: true });
  });
});
