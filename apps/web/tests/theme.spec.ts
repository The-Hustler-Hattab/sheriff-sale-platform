import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { paths } from "../shared/research";
import { themeKey, type Preference } from "../shared/theme";

test.use({ colorScheme: "light", reducedMotion: "reduce" });
const trigger = (page: Page) => page.getByRole("button", { name: /^Theme,/ });
async function choose(page: Page, choice: Preference) {
  await trigger(page).click();
  await page.getByRole("menuitemradio", { name: choice }).click();
  await expect(trigger(page)).toHaveAccessibleName("Theme, " + choice);
}
async function checkTheme(page: Page, scheme: "dark" | "light") {
  await expect(page.locator("html")).toHaveCSS("color-scheme", scheme);
  await expect(page.locator("body")).toHaveCSS("color-scheme", scheme);
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute(
    "content",
    scheme === "dark" ? "#0f172a" : "#fff",
  );
}

test("keyboard selection, dismissal, system updates and explicit overrides", async ({
  page,
}) => {
  await page.goto("/archive");
  await checkTheme(page, "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await checkTheme(page, "dark");
  await trigger(page).focus();
  await page.keyboard.press("Enter");
  const current = page.getByRole("menuitemradio", { checked: true });
  await expect(current).toHaveAccessibleName("System");
  await expect(current).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(trigger(page)).toBeFocused();
  await checkTheme(page, "light");
  await page.emulateMedia({ colorScheme: "light" });
  await page.emulateMedia({ colorScheme: "dark" });
  await checkTheme(page, "light");
  await page.reload();
  await checkTheme(page, "light");
  await choose(page, "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await page.locator(".mast .guides-link").click();
  await expect(page).toHaveURL(/\/guides$/);
  await checkTheme(page, "dark");
  await trigger(page).click();
  await page.keyboard.press("Escape");
  await expect(trigger(page)).toBeFocused();
  await trigger(page).click();
  await page.locator("h1").click();
  await expect(page.getByRole("menu")).toHaveCount(0);
  await choose(page, "system");
  await checkTheme(page, "light");
  await expect
    .poll(() => page.evaluate((key) => localStorage.getItem(key), themeKey))
    .toBe("system");
});

test("the server-rendered document has its stored theme before hydration", async ({
  page,
}) => {
  await page.addInitScript(
    (key) => localStorage.setItem(key, "dark"),
    themeKey,
  );
  await page.route(/\/_nuxt\/.*\.m?js(\?|$)/, (route) => route.abort());
  await page.goto("/archive");
  await expect(page.locator("html")).not.toHaveClass(/theme-ready/);
  await expect(page.locator("html")).toHaveCSS(
    "background-color",
    "rgb(11, 17, 32)",
  );
  await expect(page.locator(".theme-trigger .dark")).toBeVisible();
  const response = await page.request.get("/archive");
  const html = await response.text();
  expect(html.indexOf(themeKey)).toBeLessThan(html.indexOf("<body"));
});

test("invalid preferences fall back to system and changes sync between tabs", async ({
  context,
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/archive");
  await page.evaluate((key) => localStorage.setItem(key, "invalid"), themeKey);
  await page.reload();
  await checkTheme(page, "dark");
  await expect(trigger(page)).toHaveAccessibleName("Theme, system");
  const other = await context.newPage();
  await other.goto("/saved");
  await checkTheme(other, "light");
  await choose(other, "light");
  await checkTheme(page, "light");
  await choose(page, "dark");
  await checkTheme(other, "dark");
  await choose(other, "system");
  await expect(trigger(page)).toHaveAccessibleName("Theme, system");
  await checkTheme(other, "light");
  await checkTheme(page, "dark");
});

test("blocked storage retains the choice during client navigation", async ({
  page,
}) => {
  await page.addInitScript(() =>
    Object.defineProperty(window, "localStorage", {
      get() {
        throw new DOMException("blocked", "SecurityError");
      },
    }),
  );
  await page.goto("/archive");
  await checkTheme(page, "light");
  await choose(page, "dark");
  await page.locator(".mast .guides-link").click();
  await expect(page).toHaveURL(/\/guides$/);
  await checkTheme(page, "dark");
});

test("switching preserves query, month, status, selection, sort and page without requests", async ({
  page,
}) => {
  await page.goto(
    "/sheriff-sales?month=2097-01&status=all&bedsMin=1&q=Synthetic&sort=address&limit=1&page=2",
  );
  const card = page.locator(".property-card");
  await expect(card).toContainText("Synthetic 2 Lane");
  await page.locator(".selectable-card input").check();
  await card.locator(".save").click();
  const before = page.url();
  const requests: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/api/v1/")) requests.push(r.url());
  });
  await choose(page, "dark");
  await expect(page).toHaveURL(before);
  await expect(page.getByRole("searchbox")).toHaveValue("Synthetic");
  await expect(page.getByLabel("Sort results")).toHaveValue("address");
  await expect(page.getByLabel("Auction month")).toHaveValue("2097-01");
  await expect(page.getByLabel("Minimum bedrooms")).toHaveValue("1");
  await expect(page.locator(".status-options .all")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.locator(".selectable-card input")).toBeChecked();
  await expect(card.locator(".save")).toHaveAttribute("aria-pressed", "true");
  expect(requests).toEqual([]);
  await page.locator('.mast a[href="/saved"]').click();
  await expect(card).toContainText("Synthetic 2 Lane");
  await checkTheme(page, "dark");
});

test("map, camera, active layer, labels and popup survive repaint", async ({
  page,
}) => {
  test.setTimeout(60000);
  await page.goto("/sheriff-sales");
  const canvas = page.locator(".maplibregl-canvas");
  await expect(async () => {
    await canvas.click();
    await expect(page.locator(".map-preview")).toBeVisible({ timeout: 1500 });
  }).toPass({ timeout: 15000 });
  await page.mouse.move(1, 1);
  await expect(page.locator(".maplibregl-ctrl-scale")).toHaveText(/ft/);
  await page.getByLabel("Map layer").selectOption("median_price");
  await expect(page.locator(".market-controls")).toContainText("2025Q4");
  const legend = page.locator(".market-bin i").last();
  const light = await legend.evaluate(
    (el) => getComputedStyle(el).backgroundColor,
  );
  const original = await canvas.elementHandle();
  const scale = await page.locator(".maplibregl-ctrl-scale").innerText();
  const requests: string[] = [];
  page.on("request", (r) => requests.push(r.url()));
  await choose(page, "dark");
  await expect(legend).not.toHaveCSS("background-color", light);
  await expect(page.locator(".map-preview")).toContainText("Synthetic 1 Lane");
  await expect(page.locator(".property-card.selected")).toBeVisible();
  await expect(page.getByLabel("Map layer")).toHaveValue("median_price");
  await expect(page.locator(".maplibregl-ctrl-scale")).toHaveText(scale);
  expect(await original!.evaluate((el) => el.isConnected)).toBe(true);
  expect(
    requests.filter((u) => u.includes("/api/v1/") || u.endsWith(".geojson")),
  ).toEqual([]);
  await page.getByRole("button", { name: "Search this area" }).click();
  await expect(page).toHaveURL(/bbox=/);
  const bounds = new URL(page.url()).searchParams
    .get("bbox")!
    .split(",")
    .map(Number);
  expect((bounds[0]! + bounds[2]!) / 2).toBeCloseTo(-79.999, 2);
  expect((bounds[1]! + bounds[3]!) / 2).toBeCloseTo(40.444, 2);
  const areaURL = page.url();
  await choose(page, "light");
  await expect(page).toHaveURL(areaURL);
  await expect(page.getByLabel("Map layer")).toHaveValue("median_price");
});

test("charts repaint in place, research inputs persist and print remains light", async ({
  page,
}) => {
  await page.goto("/property/synthetic-1-lane-101");
  const line = page.locator(".chart polyline");
  await expect(line).toBeVisible();
  const stroke = await line.evaluate((el) => getComputedStyle(el).stroke);
  await choose(page, "dark");
  await expect(line).not.toHaveCSS("stroke", stroke);
  await page.goto(paths.bid);
  const price = page.locator(".bid-inputs input").first();
  await price.fill("123456");
  await choose(page, "light");
  await expect(price).toHaveValue("123456");
  await page.goto(paths.checklist);
  const box = page.locator(".check-tool input").first();
  await box.check();
  await choose(page, "dark");
  await expect(box).toBeChecked();
  await page.emulateMedia({ media: "print" });
  await expect(page.locator("html")).toHaveCSS("color-scheme", "light");
  await expect(trigger(page)).not.toBeVisible();
});

for (const scheme of ["dark", "light"] as const) {
  test(scheme + " search layout, console and contrast", async ({ page }) => {
    test.setTimeout(90000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error" || /hydration/i.test(m.text()))
        errors.push(m.text());
    });
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await checkTheme(page, scheme);
    for (const width of [1920, 1440, 1280, 1024, 768, 390, 375]) {
      await page.setViewportSize({ width, height: 850 });
      await expect(trigger(page)).toBeInViewport();
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      await trigger(page).click();
      await expect(page.getByRole("menu")).toBeInViewport({ ratio: 1 });
      await page.keyboard.press("Escape");
    }
    await trigger(page).click();
    const audit = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .analyze();
    expect(
      audit.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
    ).toEqual([]);
    await page.goto("/archive");
    const archiveAudit = await new AxeBuilder({ page })
      .withRules(["link-in-text-block", "color-contrast"])
      .analyze();
    expect(archiveAudit.violations.map((v) => v.id)).toEqual([]);
    expect(errors).toEqual([]);
  });
}

test("all eight analytical layers retain their thresholds and position across theme changes", async ({
  page,
}) => {
  test.setTimeout(60000);
  await page.goto("/sheriff-sales");
  const selector = page.getByLabel("Map layer");
  await expect(selector.locator("option")).toHaveCount(9);
  const options = await selector
    .locator("option")
    .evaluateAll((nodes) =>
      nodes.map((node) => node.getAttribute("value") || ""),
    );
  const metrics = options.filter((value) => value !== "standard");
  expect(metrics).toHaveLength(8);
  const controls = page.locator(".market-controls");
  for (const [index, metric] of metrics.entries()) {
    await selector.selectOption(metric);
    await expect(controls).toContainText(
      ["activity_score", "residential_turnover"].includes(metric)
        ? "2026-09-30"
        : "2025Q4",
    );
    const legend = controls.locator(".market-bin");
    const thresholds = await legend.allTextContents();
    expect(thresholds).toHaveLength(6);
    const before = await page.locator(".map-pane").boundingBox();
    const fill = await legend
      .last()
      .locator("i")
      .evaluate((el) => getComputedStyle(el).backgroundColor);
    await choose(page, index % 2 === 0 ? "dark" : "light");
    await expect(selector).toHaveValue(metric);
    await expect(legend.last().locator("i")).not.toHaveCSS(
      "background-color",
      fill,
    );
    expect(await legend.allTextContents()).toEqual(thresholds);
    expect(await page.locator(".map-pane").boundingBox()).toEqual(before);
    await expect(controls).not.toContainText("could not load");
  }
});
