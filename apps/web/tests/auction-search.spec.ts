import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import {
  auctionToday,
  effectiveSearch,
  auctionStatus,
} from "../shared/auction";
import { quantity } from "../shared/format";

test("Eastern sale day, mixed dates and explicit status", () => {
  const calendar = ["2031-06-03", "2031-06-01", "2030-05-15"].map(
    (auction_date) => ({ auction_date, count: 1, advertised: true }),
  );
  const lastMinute = auctionToday(new Date("2031-06-04T03:59:59Z"));
  expect(lastMinute).toBe("2031-06-03");
  const current = { date: "2031-06-03" };
  expect(effectiveSearch(current, calendar, lastMinute).status).toBe("ACTIVE");
  expect(
    effectiveSearch(
      current,
      calendar,
      auctionToday(new Date("2031-06-04T04:00:00Z")),
    ).status,
  ).toBeUndefined();
  expect(effectiveSearch({}, calendar, "2031-06-01").status).toBe("ACTIVE");
  for (const criteria of [
    { month: "all" },
    { month: "2031-06" },
    { year: "2030" },
    { date: "2031-06-01" },
  ])
    expect(
      effectiveSearch(criteria, calendar, lastMinute).status,
    ).toBeUndefined();
  expect(
    effectiveSearch({ ...current, status: "all" }, calendar, lastMinute).status,
  ).toBe("all");
  expect(
    effectiveSearch({ status: "stayed" }, calendar, lastMinute).status,
  ).toBe("STAYED");
  expect(auctionStatus("ACTIVE").label).toBe("Advertised");
  expect(auctionStatus(null).label).toBe("Unknown");
  expect(auctionStatus("NEW_CODE").label).toBe("New Code");
});

test("quantities distinguish zero, fractions and missing data", () => {
  for (const value of [undefined, null, ""])
    expect(quantity(value, "bed")).toBe("");
  expect(quantity(0, "bed")).toBe("0 beds");
  expect(quantity(1, "bed")).toBe("1 bed");
  expect(quantity("1.0", "bath")).toBe("1 bath");
  expect(quantity(1.5, "bath")).toBe("1.5 baths");
  expect(quantity(2, "bath")).toBe("2 baths");
  expect(quantity(1436, "sq ft")).toBe("1,436 sq ft");
  expect(quantity(1, "property")).toBe("1 property");
  expect(quantity(25, "property")).toBe("25 properties");
  expect(quantity(1, "record")).toBe("1 record");
  expect(quantity(25, "record")).toBe("25 records");
});

test("one status drives counts, list, map, history and pagination", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("response", (r) => {
    if (r.status() >= 400) errors.push(r.url());
  });
  await page.goto("/sheriff-sales?limit=1");
  const selected = page.locator(".status-options [aria-pressed=true]");
  await expect(selected).toHaveText(/Advertised\s*2/);
  await expect(page.getByLabel("Auction month")).toBeEnabled();
  await page.getByRole("button", { name: /All properties\s*3/ }).click();
  await expect(page).toHaveURL(/status=all/);
  await page.getByRole("link", { name: "Next" }).click();
  await expect(page).toHaveURL(/status=all.*page=2/);
  await expect(page.locator(".facts")).toContainText("1 bed");
  await expect(page.locator(".facts")).toContainText("1 bath");
  await expect(page.locator(".facts")).toContainText("1,436 sq ft");
  const marker = page.waitForResponse((r) =>
    r.url().includes("map/properties?status=POSTPONED"),
  );
  await page.getByRole("button", { name: /Postponed\s*1/ }).click();
  expect(
    (await (await marker).json()).items.map(
      (m: { listing_id: number }) => m.listing_id,
    ),
  ).toEqual([4]);
  await expect(page).not.toHaveURL(/page=2/);
  await expect(page.locator(".property-card")).toContainText(
    "Synthetic 4 Lane",
  );
  await expect(page.locator(".result-meta")).toContainText("1 property record");
  await expect(page.locator(".status-options .active")).toContainText("2");
  await page.goBack();
  await expect(selected).toContainText("All properties");
  await page.goForward();
  await expect(selected).toContainText("Postponed");
  await page.getByLabel("Minimum bedrooms").selectOption("3");
  await expect(page.locator(".status-options .active")).toContainText("1");
  await page.locator(".chips button").filter({ hasText: "Postponed" }).click();
  await expect(selected).toContainText("Advertised");
  await page.getByRole("link", { name: "Synthetic 1 Lane" }).click();
  await page
    .locator(".crumb")
    .getByRole("link", { name: "Property search" })
    .click();
  await expect(page.getByLabel("Minimum bedrooms")).toHaveValue("3");
  await page.getByRole("button", { name: "Clear all" }).click();
  await page.getByLabel("Auction month").selectOption("2001-12");
  await expect(selected).toContainText("All properties");
  await expect(page.locator(".property-card")).toContainText("Completed");
  await page.getByLabel("Auction month").selectOption("all");
  await expect(selected).toHaveText(/All properties\s*4/);
  expect(errors).toEqual([]);
});

for (const width of [375, 1280])
  test("draft filters and keyboard controls at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 830 });
    await page.goto("/sheriff-sales?status=all&bedsMin=1");
    await expect(page.getByLabel("Auction month")).toBeEnabled();
    const open = page.getByRole("button", { name: /More filters/ });
    const dialog = page.getByRole("dialog");
    await open.click();
    const section = dialog.getByRole("button", { name: /^Location/ });
    await dialog.getByText("Expand all").click();
    await expect(dialog.locator('[aria-expanded="true"]')).toHaveCount(7);
    const borough = dialog.getByLabel("Municipality");
    await borough.selectOption("Fixture Borough");
    await dialog.getByText("Collapse all").click();
    await expect(borough).not.toBeVisible();
    await section.click();
    await expect(borough).toHaveValue("Fixture Borough");
    await expect(section).toContainText("1");
    await expect(
      dialog.getByRole("button", { name: "Show 2 properties" }),
    ).toBeVisible();
    await dialog.getByText("Cancel").click();
    await expect(open).toBeFocused();
    await expect(page).not.toHaveURL(/municipality/);
    await open.click();
    await section.click();
    await expect(borough).toHaveValue("");
    await borough.selectOption("Other Borough");
    await dialog.getByText("Show 1 property").click();
    await expect(open).toContainText("(1)");
    await expect(page.locator(".property-card")).toHaveCount(1);
    await open.click();
    await expect(borough).toBeVisible();
    await dialog.getByRole("button", { name: "Reset Location" }).click();
    await expect(borough).toHaveValue("");
    const beds = dialog.getByRole("group", { name: "Bedrooms", exact: true });
    await beds.getByLabel("Maximum").fill("0");
    await expect(dialog.getByRole("alert")).toBeVisible();
    await expect(dialog.locator('[type="submit"]')).toBeDisabled();
    await page.keyboard.press("Escape");
    await expect(open).toBeFocused();
    await open.click();
    await dialog.getByText("Reset filters").click();
    await expect(beds.getByLabel("Minimum")).toHaveValue("1");
    await expect(dialog.getByText("Show 3 properties")).toBeVisible();
    expect(
      await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth),
    ).toBeTruthy();
    const audit = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    expect(audit.violations.map((v) => v.id)).toEqual([]);
    await dialog.getByText("Show 3 properties").click();
    await expect(page).not.toHaveURL(/municipality/);
    await expect(page).toHaveURL(/status=all.*bedsMin=1/);
    await page
      .getByLabel("Sale type", { exact: true })
      .selectOption("TAX LIEN");
    await page
      .getByLabel("Property type", { exact: true })
      .selectOption("SINGLE FAMILY");
    await expect(page.locator(".property-card")).toHaveCount(1);
    await expect(open).not.toContainText("(1)");
  });

test("map area and a mobile status selection survive navigation", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/sheriff-sales?status=WITHDRAWN");
  const selected = page.locator(".status-options [aria-pressed=true]");
  await expect(selected).toBeInViewport({ ratio: 1 });
  await expect(page.getByText("No matching properties")).toBeVisible();
  await page.getByRole("button", { name: /^Advertised/ }).click();
  await expect(selected).toHaveText(/Advertised/);
  await expect(selected).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "Show map" }).click();
  await page.getByRole("button", { name: "Zoom in" }).click();
  const search = page.waitForRequest(
    (r) => r.url().includes("/listings?") && r.url().includes("bbox="),
  );
  const markers = page.waitForRequest(
    (r) => r.url().includes("/map/properties?") && r.url().includes("bbox="),
  );
  await page.getByRole("button", { name: "Search this area" }).click();
  const area = new URL((await search).url()).searchParams.get("bbox");
  expect(area).toBeTruthy();
  expect(new URL((await markers).url()).searchParams.get("bbox")).toBe(area);
  await page.getByRole("button", { name: "Remove Map area" }).click();
  await expect(page).not.toHaveURL(/bbox=/);
  await page.goBack();
  await expect(page).toHaveURL(/bbox=/);
});

test("explicit all survives archive and saved property navigation", async ({
  page,
}) => {
  await page.goto("/sheriff-sales?status=all");
  await expect(page.getByLabel("Auction month")).toBeEnabled();
  await page.getByRole("link", { name: "Open auction archive" }).click();
  await expect(page).toHaveURL(/2097\/january\?status=all/);
  await expect(page.locator(".property-card")).toHaveCount(3);
  const postponed = page.locator("#record-4");
  await postponed.getByRole("button", { name: "Save property" }).click();
  await page.getByRole("link", { name: /Saved/ }).click();
  await expect(page.locator(".saved-grid .property-card .status")).toHaveText(
    "Postponed",
  );
  await expect(page.locator(".saved-grid .facts")).toContainText("1.5 baths");
});

test("a slow earlier selection cannot replace a newer result", async ({
  page,
}) => {
  await page.goto("/sheriff-sales");
  await expect(page.getByLabel("Auction month")).toBeEnabled();
  const slow = Promise.withResolvers<void>();
  const finished = Promise.withResolvers<void>();
  await page.route("**/api/v1/listings?status=POSTPONED", async (route) => {
    const response = await route.fetch();
    await slow.promise;
    await route.fulfill({ response });
    finished.resolve();
  });
  const request = page.waitForRequest("**/api/v1/listings?status=POSTPONED");
  await page.locator(".status-options .postponed").click();
  await request;
  await page.locator(".status-options .all").click();
  await expect(page.locator(".property-card")).toHaveCount(3);
  slow.resolve();
  await finished.promise;
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".property-card")).toHaveCount(3);
  await expect(page.locator(".status-options .all")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});
