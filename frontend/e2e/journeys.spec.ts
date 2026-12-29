import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const errors: string[] = [];
test.beforeEach(({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
});
test.afterEach(() => expect(errors).toEqual([]));

async function quick(page: Page) {
  const s = await (await page.request.get("/api/settings")).json();
  s.settings.budget = { ...s.settings.budget, measure_seconds: 1, min_runs: 5, max_runs: 9, warmup_runs: 1 };
  s.settings.thresholds = { ...s.settings.thresholds, max_write_regression_pct: 1000, max_storage_overhead_pct: 1000 };
  expect((await page.request.put("/api/settings", { data: s.settings })).ok()).toBe(true);
}

test("from a slow query to a validated, recorded result", async ({ page }) => {
  await page.addInitScript(() => {
    const look = () => { if (/run \d+ of up to \d+/.test(document.body?.textContent ?? "")) (window as unknown as { sawLiveRun?: boolean }).sawLiveRun = true; };
    new MutationObserver(look).observe(document, { subtree: true, childList: true, characterData: true });
  });
  await quick(page);
  await page.goto("/");
  await expect(page.getByText("No investigations yet")).toBeVisible();
  await page.getByRole("link", { name: "Open Query Studio" }).click();

  await page.getByRole("button", { name: "Order count and last order per customer" }).click();
  await page.getByRole("button", { name: "Analyze" }).click();
  await expect(page.getByText("Plan preview")).toBeVisible();
  await expect(page.getByRole("group", { name: "Execution plan tree" }).getByText("Bottleneck")).toBeVisible();

  await page.getByRole("button", { name: "Optimize" }).click();
  await page.waitForURL(/investigations\/\w+$/);
  await expect(page.getByRole("region", { name: "Decision trace" }).getByText("Validated the statement")).toBeVisible();
  // A fast machine shows each live counter only for a moment, so an observer in the page records it instead of polling.
  await page.waitForFunction(() => (window as unknown as { sawLiveRun?: boolean }).sawLiveRun, undefined, { timeout: 60_000 });
  await page.getByRole("link", { name: "View results" }).click({ timeout: 80_000 });

  await expect(page.getByText("Identical")).toBeVisible();
  await expect(page.getByText("Safety audit")).toBeVisible();
  const wrong = page.getByRole("button", { name: /inner join/ }).first();
  await expect(wrong).toContainText(/Incorrect results|Probe counterexample/);
  await wrong.click();
  await page.getByRole("tab", { name: "Equivalence" }).click();
  await expect(page.getByText(/missing/i).first()).toBeVisible();
  await page.getByRole("tab", { name: "Change" }).click();
  await expect(page.locator(".monaco-diff-editor")).toBeVisible();

  await page.getByRole("button", { name: /Recommended/ }).click();
  await page.getByRole("tab", { name: "Plans" }).click();
  await expect(page.getByRole("group", { name: "Execution plan tree" })).toHaveCount(2);
  await page.getByRole("tab", { name: "Scripts" }).click();
  await expect(page.getByRole("heading", { name: "Rollback" })).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Export report" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.md$/);

  await page.getByRole("button", { name: "Mark as adopted" }).click();
  await page.getByLabel("Note (optional)").fill("Released with 4.2");
  await page.getByRole("button", { name: "Save decision" }).click();
  await expect(page.getByText("Marked as adopted")).toBeVisible();

  await page.getByRole("link", { name: "Time Machine" }).click();
  await expect(page.getByText("Released with 4.2")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Attempts" })).toBeVisible();
  await page.getByRole("link", { name: "Start a new version from this one" }).click();
  await expect(page.getByText(/Next version of/)).toBeVisible();
});

test("a race runs live and can be replayed as a replay", async ({ page }) => {
  await page.goto("/race");
  await page.getByRole("button", { name: "Start race" }).click();
  await page.waitForURL(/race\/\w+$/);
  await expect(page.getByRole("group", { name: /^Original: \d+ of [1-9]/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/in this race|won this race/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/The verified figure is/)).toBeVisible();
  await page.getByRole("button", { name: "Replay" }).click();
  await expect(page.getByText(/Stored laps from the finished race/)).toBeVisible();
  await expect(page.getByText("Every block is one real execution.")).toBeVisible();
});

test("rejected ideas are kept with their evidence", async ({ page }) => {
  await page.goto("/graveyard");
  await page.getByRole("combobox", { name: "Reason" }).click();
  await page.getByRole("option", { name: /Incorrect results|Probe counterexample/ }).first().click();
  await page.getByRole("button", { name: /inner join/ }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Result comparison" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.getByRole("textbox", { name: "Search" }).fill("nothing-like-this");
  await expect(page.getByText("No rejected optimization matches")).toBeVisible();
});

test("workload impact is measured on request", async ({ page }) => {
  const list = await (await page.request.get("/api/investigations?status=completed")).json();
  await page.goto(`/investigations/${list[0].id}/results`);
  await page.getByRole("button", { name: /index/i }).filter({ hasText: /Accepted|Recommended/ }).first().click();
  await page.getByRole("tab", { name: "Writes and workload" }).click();
  await page.getByRole("button", { name: "Simulate workload" }).click();
  await expect(page.getByText(/count as noise/)).toBeVisible({ timeout: 80_000 });
});

test("unsafe SQL and database errors are explained", async ({ page }) => {
  await page.goto("/studio");
  await page.locator(".monaco-editor .view-lines").click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type("DELETE FROM orders");
  await page.getByRole("button", { name: "Optimize" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Only SELECT statements are accepted" })).toBeVisible();
  await page.getByRole("tab", { name: "Schema" }).click();
  await page.getByRole("button", { name: /^orders/ }).click();
  await expect(page.getByText("customer_id").first()).toBeVisible();
});

test("an investigation can be cancelled", async ({ page }) => {
  const sql = "SELECT p.category_id, count(DISTINCT o.customer_id) AS buyers FROM order_items i JOIN orders o ON o.id = i.order_id JOIN products p ON p.id = i.product_id GROUP BY 1";
  const r = await page.request.post("/api/investigations", { data: { connection_id: "demo", sql, budget: { measure_seconds: 30, min_runs: 50, max_runs: 100 } } });
  await page.goto(`/investigations/${(await r.json()).id}`);
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("Cancelled", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("link", { name: "Run again" })).toBeVisible();
});

test("a benchmark runs from the lab and reports every query", async ({ page }) => {
  await page.goto("/benchmark");
  await page.getByRole("button", { name: "Run benchmark" }).first().click();
  await page.getByRole("combobox", { name: "Queries" }).click();
  await page.getByRole("option", { name: "Write heavy" }).click();
  await page.getByLabel("Measuring time per candidate (s)").fill("1");
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Every query" })).toBeVisible({ timeout: 80_000 });
  await expect(page.getByRole("button", { name: "Run benchmark" })).toBeVisible({ timeout: 80_000 });
  await expect(page.getByText("Compared with a one-shot baseline")).toBeVisible();
});

test("settings persist, connections are tested, memory is searchable", async ({ page }) => {
  await page.goto("/settings");
  await page.getByRole("button", { name: "Test", exact: true }).click();
  await expect(page.getByText(/Connected to PostgreSQL/)).toBeVisible();
  await page.getByLabel("Minimum speedup (x)").fill("1.5");
  await page.getByLabel("Minimum speedup (x)").blur();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Settings saved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Minimum speedup (x)")).toHaveValue("1.5");
  await page.getByRole("button", { name: "Add connection" }).click();
  for (const [k, v] of [["Name", "Broken"], ["Host", "127.0.0.1"], ["Port", "1"], ["Database", "x"], ["User", "x"]]) await page.getByLabel(k!, { exact: true }).fill(v!);
  await page.getByRole("dialog").getByRole("button", { name: "Test" }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("Connection failed");
  await page.goto("/memory");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText(/% similar/).first()).toBeVisible();
});

test("keyboard navigation and themes", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.keyboard.press("ControlOrMeta+K");
  await page.getByLabel("Filter").fill("grave");
  await page.keyboard.press("Enter");
  await page.waitForURL("/graveyard");
  await page.getByRole("button", { name: "Switch between light and dark" }).click();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
});

for (const theme of ["dark", "light"]) {
  test(`accessibility, ${theme}`, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem("theme", t), theme);
    const list = await (await page.request.get("/api/investigations?status=completed")).json();
    const id = list.find((i: { winner: string | null }) => i.winner).id;
    for (const path of ["/", "/studio", `/investigations/${id}`, `/investigations/${id}/results`, "/race", "/graveyard", "/history", "/memory", "/benchmark", "/settings"]) {
      await page.goto(path);
      await page.waitForLoadState("networkidle").catch(() => {});
      await page.waitForTimeout(400);
      const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).exclude(".monaco-editor").analyze();
      expect.soft(violations.map((v) => `${path} ${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
    }
  });
}
