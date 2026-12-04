// End-to-end smoke tests for the reuse graph (graph.html).
//
// SCOPE (honest): cytoscape renders to a canvas and its `cy` instance is
// closure-private, so these do NOT simulate a node click. They verify the page
// loads cleanly, the graph data carries what the clickable-node feature needs
// (a url per tool node), and the graph actually draws. The click interaction
// itself (inspector "Repository" link, double-click-to-repo) is verified by eye
// on the live page — there is no test hook on the page for it.

const { test, expect } = require('@playwright/test');

test('graph.html loads with no JS console errors', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });

  await page.goto('/graph.html');
  // the cytoscape container gets a <canvas> once the graph renders
  await page.waitForSelector('#cy canvas', { timeout: 15000 });

  // no uncaught errors / console errors during load + render
  expect(errors).toEqual([]);
});

test('graph.json carries a url on tool (entry) nodes — the clickable-node data', async ({ page }) => {
  // Fetch the same graph.json the page uses, assert tool nodes have a url.
  await page.goto('/graph.html');
  const stats = await page.evaluate(async () => {
    const g = await fetch('graph.json').then((r) => r.json());
    const tools = g.nodes.filter((n) => String(n.type).startsWith('entry:'));
    const withUrl = tools.filter((n) => n.url);
    return { tools: tools.length, withUrl: withUrl.length, sample: withUrl[0] || null };
  });
  expect(stats.tools).toBeGreaterThan(0);
  expect(stats.withUrl).toBe(stats.tools);          // every tool node has a url
  expect(stats.sample.url).toMatch(/^https?:\/\//); // and it's a real URL
});

test('the graph inspector, search and legend are present', async ({ page }) => {
  await page.goto('/graph.html');
  await page.waitForSelector('#cy canvas', { timeout: 15000 });
  await expect(page.locator('#search')).toBeVisible();   // search box
  await expect(page.locator('#legend')).toBeVisible();   // type legend
  await expect(page.locator('#details')).toBeVisible();  // inspector panel
});
