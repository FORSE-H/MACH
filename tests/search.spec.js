// End-to-end tests for MACH search + filters.
//
// These guard the exact bug class that broke search repeatedly: single-word
// "keyword" queries (a language) must route to the complete LOCAL filter (not
// the semantic API, which under-returns for generic words), and the local
// filters must keep working after a search. They need no network — the semantic
// API path is covered separately (and stubbed) so these stay fast + deterministic.

const { test, expect } = require('@playwright/test');

const SEARCH = '#entry-search';
const RUN = '#semantic-btn';
const STATUS = '#semantic-status';
const CARD = '.entry-card';

// Cards shown on the CURRENT page (the local filter paginates at 16/page).
async function visibleCount(page) {
  return await page.$$eval(CARD, (cards) =>
    cards.filter((c) => getComputedStyle(c).display !== 'none').length
  );
}

// The number of entries the active filters MATCH (across all pages). This is the
// real result of a filter — visibleCount() only shows the current page of it.
async function matchedCount(page) {
  return await page.evaluate(() =>
    (window.MACHFilters && window.MACHFilters.getVisible)
      ? window.MACHFilters.getVisible().length
      : -1
  );
}

test.beforeEach(async ({ page }) => {
  await page.goto('/index.html');
  await page.waitForSelector(CARD);               // cards rendered
  await page.waitForFunction(() => !!window.MACHFilters); // filter API ready
});

test('the search box is visible and usable', async ({ page }) => {
  const box = page.locator(SEARCH);
  await expect(box).toBeVisible();
  await expect(box).toBeEditable();
});

test('typing a language ("python") shows many entries, not a handful', async ({ page }) => {
  // How many Python entries exist in the catalogue (ground truth from the DOM)?
  const pythonTotal = await page.$$eval(CARD, (cards) =>
    cards.filter((c) => c.getAttribute('data-lang') === 'Python').length
  );
  expect(pythonTotal).toBeGreaterThan(40); // sanity: the catalogue really has many

  await page.fill(SEARCH, 'python');
  await page.click(RUN);

  // The language route should MATCH essentially all Python entries — this is the
  // regression guard (the bug matched 1, then 7, instead of ~all). The list
  // paginates, so we check the matched set, not just the visible page.
  await expect.poll(() => matchedCount(page)).toBeGreaterThan(pythonTotal - 5);
  await expect.poll(() => visibleCount(page)).toBeGreaterThan(0); // a page is shown

  // And the status should say it filtered by language.
  await expect(page.locator(STATUS)).toContainText(/Python/i);
});

test('clicking a category filter after a search resets the view (not stuck/blank)', async ({ page }) => {
  // Run a search first (puts the page into result mode).
  await page.fill(SEARCH, 'python');
  await page.click(RUN);
  await expect.poll(() => visibleCount(page)).toBeGreaterThan(10);

  // Now click a category filter chip (AI/ML models, say). This must escape
  // search mode and show the filtered list — the "filters do nothing after a
  // search / no reset" bug.
  const chip = page.locator('#filter-cat .filter-btn[data-value]').first();
  await chip.click();

  // Cards for that category should be visible, and the semantic status gone.
  await expect.poll(() => visibleCount(page)).toBeGreaterThan(0);
  await expect(page.locator(STATUS)).toBeHidden();

  // Every visible card matches the chosen category (the filter actually applied).
  const chosen = await chip.getAttribute('data-value');
  const offCategory = await page.$$eval(
    CARD,
    (cards, cat) =>
      cards.filter(
        (c) => getComputedStyle(c).display !== 'none' && c.getAttribute('data-cat') !== cat
      ).length,
    chosen
  );
  expect(offCategory).toBe(0);
});

test('typing a licence ("MIT") filters to MIT entries, not ~0', async ({ page }) => {
  // Ground truth: how many MIT-licensed entries exist (from the DOM)?
  const mitTotal = await page.$$eval(CARD, (cards) =>
    cards.filter((c) => c.getAttribute('data-license') === 'MIT').length
  );
  expect(mitTotal).toBeGreaterThan(40); // the catalogue really has many MIT entries

  await page.fill(SEARCH, 'MIT');
  await page.click(RUN);

  // The licence route must MATCH all MIT entries via the LOCAL filter — the bug
  // routed "MIT" to the semantic API, which returned ~0. We check the matched
  // set (across pages), not just the visible page.
  await expect.poll(() => matchedCount(page)).toBeGreaterThan(mitTotal - 5);
  await expect.poll(() => visibleCount(page)).toBeGreaterThan(0);

  // Every matched card is actually MIT-licensed (the filter applied correctly).
  const offLicence = await page.evaluate(() =>
    window.MACHFilters.getVisible().filter(
      (c) => c.getAttribute('data-license') !== 'MIT'
    ).length
  );
  expect(offLicence).toBe(0);
});

test('a two-word licence query ("MIT license") also routes to the local filter', async ({ page }) => {
  const mitTotal = await page.$$eval(CARD, (cards) =>
    cards.filter((c) => c.getAttribute('data-license') === 'MIT').length
  );
  await page.fill(SEARCH, 'MIT license');
  await page.click(RUN);
  // "MIT license" (two words) must still route locally, not fall through to the
  // semantic API — the exact reported bug ("MIT license" -> 0 results).
  await expect.poll(() => matchedCount(page)).toBeGreaterThan(mitTotal - 5);
});

test('search matches a word in the description/keywords, not just the name', async ({ page }) => {
  // Find a distinctive word that appears in some card's data-search (name + full
  // description + keywords) but NOT in its visible name — proving local search now
  // reaches description/keywords, not just the name (the old behaviour).
  const probe = await page.$$eval(CARD, (cards) => {
    for (const c of cards) {
      const hay = (c.getAttribute('data-search') || '');
      const name = (c.querySelector('.entry-name')?.textContent || '').toLowerCase();
      for (const w of ['wearable', 'segmentation', 'federated', 'radiology', 'ontology', 'duckdb']) {
        if (hay.includes(w) && !name.includes(w)) return w;
      }
    }
    return null;
  });
  expect(probe).not.toBeNull(); // such a word exists in the catalogue

  await page.fill(SEARCH, probe); // local filter on typing — no AI button needed
  await expect.poll(() => matchedCount(page)).toBeGreaterThan(0);

  // Every matched card actually contains the word in its data-search.
  const off = await page.evaluate(
    (w) =>
      window.MACHFilters.getVisible().filter(
        (c) => !((c.getAttribute('data-search') || '').includes(w))
      ).length,
    probe
  );
  expect(off).toBe(0);
});

test('multi-word search requires all words (AND)', async ({ page }) => {
  await page.fill(SEARCH, 'open source');
  // Every match must contain BOTH words somewhere in its data-search (AND, not OR).
  const off = await page.evaluate(() =>
    window.MACHFilters.getVisible().filter((c) => {
      const h = c.getAttribute('data-search') || '';
      return !(h.includes('open') && h.includes('source'));
    }).length
  );
  expect(off).toBe(0);
});

test('clearing the search returns to the full catalogue', async ({ page }) => {
  const allMatched = await matchedCount(page);   // every entry, unfiltered
  await page.fill(SEARCH, 'python');
  await page.click(RUN);
  await expect.poll(() => matchedCount(page)).toBeLessThan(allMatched); // narrowed

  // Clear the box → back to the normal (unfiltered) listing.
  await page.fill(SEARCH, '');
  await expect.poll(() => matchedCount(page)).toBe(allMatched);
});
