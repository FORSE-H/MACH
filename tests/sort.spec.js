// End-to-end tests for the "Sort: Recently updated" control.
//
// The catalogue cards carry data-updated (the harvested last-commit date,
// YYYY-MM-DD; empty for entries with no repo). Selecting "Recently updated"
// reorders the visible cards newest-first, with undated entries last, and must
// keep working alongside the filters. These guard that behaviour with no network.

const { test, expect } = require('@playwright/test');

const CARD = '.entry-card';
const SORT = '#sort-by';

test.beforeEach(async ({ page }) => {
  await page.goto('/index.html');
  await page.waitForSelector(CARD);
  await page.waitForFunction(() => !!window.MACHFilters);
});

test('the sort control is present with the two options', async ({ page }) => {
  const sel = page.locator(SORT);
  await expect(sel).toBeVisible();
  const values = await sel.locator('option').evaluateAll((os) => os.map((o) => o.value));
  expect(values).toContain('');          // Catalogue order (default)
  expect(values).toContain('updated');   // Recently updated
});

test('the catalogue really has dated cards to sort', async ({ page }) => {
  const dated = await page.$$eval(CARD, (cards) =>
    cards.filter((c) => (c.getAttribute('data-updated') || '').length === 10).length
  );
  expect(dated).toBeGreaterThan(50); // sanity: many entries carry a last-commit date
});

test('"Recently updated" orders visible cards newest-first, undated last', async ({ page }) => {
  await page.selectOption(SORT, 'updated');

  // Read the data-updated of the cards in DOM order, limited to the first page
  // that is actually shown (display !== none).
  const order = await page.$$eval(CARD, (cards) =>
    cards
      .filter((c) => getComputedStyle(c).display !== 'none')
      .map((c) => c.getAttribute('data-updated') || '')
  );
  expect(order.length).toBeGreaterThan(0);

  // Within the shown page: dates must be descending, and once a blank (undated)
  // appears, everything after it is blank too (undated sink to the end).
  let seenBlank = false;
  for (let i = 0; i < order.length; i++) {
    if (order[i] === '') {
      seenBlank = true;
    } else {
      expect(seenBlank).toBe(false); // no dated card after an undated one
      if (i > 0 && order[i - 1] !== '') {
        expect(order[i] <= order[i - 1]).toBe(true); // descending
      }
    }
  }
});

test('sorting works together with a category filter', async ({ page }) => {
  // Pick a category chip, then sort — the shown cards stay in that category and
  // are still date-ordered.
  const chip = page.locator('#filter-cat .filter-btn[data-value]').first();
  const chosen = await chip.getAttribute('data-value');
  await chip.click();
  await page.selectOption(SORT, 'updated');

  const shown = await page.$$eval(
    CARD,
    (cards) =>
      cards
        .filter((c) => getComputedStyle(c).display !== 'none')
        .map((c) => ({ cat: c.getAttribute('data-cat'), up: c.getAttribute('data-updated') || '' })),
  );
  expect(shown.length).toBeGreaterThan(0);
  // every shown card is in the chosen category
  for (const s of shown) expect(s.cat).toBe(chosen);
  // and the dated ones are descending
  const dates = shown.map((s) => s.up).filter(Boolean);
  for (let i = 1; i < dates.length; i++) expect(dates[i] <= dates[i - 1]).toBe(true);
});

test('returning to "Catalogue order" is accepted (no error)', async ({ page }) => {
  await page.selectOption(SORT, 'updated');
  await page.selectOption(SORT, '');
  // getVisible still returns the full set; just assert the API is intact + no crash.
  const n = await page.evaluate(() => window.MACHFilters.getVisible().length);
  expect(n).toBeGreaterThan(0);
});
