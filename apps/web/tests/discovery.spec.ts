import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
test("SSR, history, filters, shared state, saved cards and missing data", async ({
  page,
  request,
}) => {
  expect(await (await request.get("/sheriff-sales")).text()).toContain(
    "Synthetic 1 Lane",
  );
  await page.goto("/sheriff-sales");
  await expect(page.locator(".property-card")).toHaveCount(2);
  await page.getByLabel("Auction month").selectOption("2001-12");
  await expect(
    page.getByRole("link", { name: "Synthetic 3 Lane" }),
  ).toBeVisible();
  await page.getByLabel("Auction month").selectOption("2097-01");
  await page.getByLabel("Minimum bedrooms").selectOption("3");
  await page.getByLabel("Minimum bathrooms").selectOption("2");
  await page.getByRole("searchbox").fill("Synthetic 1");
  await expect(page).toHaveURL(/q=Synthetic/);
  await page.reload();
  await expect(page.locator(".property-card")).toHaveCount(1);
  await page
    .getByRole("button", { name: "Save property", exact: true })
    .click();
  await page.getByRole("link", { name: "Synthetic 1 Lane" }).click();
  await expect(
    page.getByRole("heading", { name: "Market value estimate unavailable" }),
  ).toBeVisible();
  await page.goBack();
  await expect(page.getByLabel("Minimum bedrooms")).toHaveValue("3");
  await page.getByRole("searchbox").fill("No such address");
  await expect(page.getByText("No matching properties")).toBeVisible();
});
test("map selection and accessible responsive search", async ({ page }) => {
  await page.goto("/sheriff-sales");
  const canvas = page.locator(".maplibregl-canvas");
  await expect(canvas).toBeVisible();
  await expect(async () => {
    await canvas.click();
    await expect(page.locator(".map-preview")).toBeVisible({ timeout: 1500 });
  }).toPass({ timeout: 15000 });
  const popup = page.locator(".map-preview");
  await popup.getByRole("button", { name: "Research tools" }).click();
  await expect(
    popup.getByRole("link", { name: "View on Google Maps" }),
  ).toHaveAttribute("target", "_blank");
  await popup.getByRole("button", { name: "Research tools" }).click();
  for (const width of [375, 390, 768, 1024, 1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 850 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
  }
  await page.setViewportSize({ width: 390, height: 850 });
  await page.getByRole("button", { name: "More filters" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Close filters" }).click();
  const audit = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(audit.violations.map((v) => v.id)).toEqual([]);
});

test("advanced numeric filters, generic service failure and recovery", async ({
  page,
}) => {
  await page.goto("/sheriff-sales");
  await page.getByRole("button", { name: "More filters" }).click();
  await page.getByRole("button", { name: "Property characteristics" }).click();
  await page
    .getByRole("group", { name: "Bedrooms", exact: true })
    .getByLabel("Minimum")
    .fill("3");
  await page
    .getByRole("button", { name: /Show (matching properties|1 property)/ })
    .click();
  await expect(page).toHaveURL(/bedsMin=3/);
  await expect(page.locator(".property-card")).toHaveCount(1);
  await page.goto("/sheriff-sales?q=fixture-service-error");
  await expect(
    page.getByRole("heading", { name: "Records temporarily unavailable" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Clear all" }).click();
  await expect(page.locator(".property-card")).toHaveCount(2);
});

test("a replacement version can display a point without bounds", async ({
  page,
}) => {
  await page.goto("/listing/901");
  const card = page.locator(".value-box");
  await expect(card).toContainText("$200,000");
  await expect(card).toContainText("fixture-two basis");
  await expect(card).toContainText("Too few eligible reference parcels");
  await expect(card).not.toContainText("286 sheriff-linked");
});

test("clipboard fallback leaves the exact property link selectable", async ({
  page,
}) => {
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "clipboard", {
      value: undefined,
      configurable: true,
    }),
  );
  await page.goto("/property/synthetic-1-lane-101");
  const panel = page.getByRole("region", { name: "Property research" });
  await panel.getByRole("button", { name: "Copy property link" }).click();
  await expect(panel.getByLabel("Text to copy")).toBeFocused();
  await expect(panel.getByLabel("Text to copy")).toHaveValue(page.url());
});
for (const width of [390, 768, 1440]) {
  test("Legal notice at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/listing/1");
    await expect(
      page.getByRole("heading", { name: "Sheriff Sale & Legal Information" }),
    ).toBeVisible();
    await expect(
      page.getByText("Example Bank vs. Example Trust"),
    ).toBeVisible();
    await expect(page.getByText("Published remarks")).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
  });
}
for (const width of [390, 1440]) {
  test(
    "market overlays and listing history at " + width,
    async ({ page }, testInfo) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/sheriff-sales");
      if (width < 600)
        await page.getByRole("button", { name: "Show map" }).click();
      const selector = page.getByLabel("Map layer");
      await selector.selectOption("median_price");
      await page.getByLabel("Market geography").selectOption("neighborhood");
      await expect(page.locator(".market-controls")).toContainText("2025Q4");
      await page
        .locator(".county-map")
        .screenshot({ path: testInfo.outputPath("market-map.png") });
      await selector.selectOption("activity_score");
      await expect(page.locator(".market-controls")).toContainText(
        "2026-09-30",
      );
      await page.getByLabel("Annual period").selectOption("2020-12-31");
      await selector.selectOption("residential_turnover");
      await expect(page.locator(".market-controls")).toContainText(
        "2020-12-31",
      );
      await selector.selectOption("standard");
      await expect(page.getByLabel("Market geography")).toHaveCount(0);
      if (width < 600)
        await page.getByRole("button", { name: "Show list" }).click();
      await page
        .getByRole("link", { name: "Synthetic 1 Lane" })
        .first()
        .click();
      await expect(
        page.getByRole("heading", { name: "Neighborhood Market Intelligence" }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: "Fixture neighborhood" }),
      ).toBeVisible();
    },
  );
}

test("small desktop users can resize and tuck away the layer panel", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("/sheriff-sales");
  const panel = page.locator(".market-controls");
  const toggle = page.getByRole("button", { name: "Layers", exact: true });
  const metric = page.getByLabel("Map layer");
  const geography = page.getByLabel("Market geography");
  await metric.selectOption("median_price");
  await geography.selectOption("neighborhood");
  await expect(panel).toContainText("2025Q4");

  await panel.scrollIntoViewIfNeeded();
  const before = (await panel.boundingBox())!;
  const cornerX = before.x + before.width - 5;
  const cornerY = before.y + before.height - 5;
  await page.mouse.move(cornerX, cornerY);
  await page.mouse.down();
  await page.mouse.move(cornerX - 50, cornerY - 60, { steps: 8 });
  await page.mouse.up();
  const smaller = (await panel.boundingBox())!;
  expect(smaller.width).toBeLessThan(before.width);
  expect(smaller.height).toBeLessThan(before.height);
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  );

  await toggle.click();
  await expect(panel).toBeHidden();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await toggle.press("Enter");
  await expect(panel).toBeVisible();
  await expect(metric).toHaveValue("median_price");
  await expect(geography).toHaveValue("neighborhood");
  expect((await panel.boundingBox())!.width).toBeCloseTo(smaller.width);
  expect((await panel.boundingBox())!.height).toBeCloseTo(smaller.height);
});
