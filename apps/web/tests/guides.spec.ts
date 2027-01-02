import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { buildLibrary } from "../build/research";
import { illustrations, paths, resources } from "../shared/research";

test("tutorial exports have no metadata or extra layers", () => {
  for (const name of Object.keys(illustrations)) {
    for (const suffix of ["", "-small"]) {
      const file = readFileSync(
        join("public", "guides", name + suffix + ".webp"),
      );
      expect(file.toString("ascii", 8, 12)).toBe("WEBP");
      expect(file.toString("ascii", 12, 16)).toBe("VP8L");
      const size = file.readUInt32LE(16);
      expect(file.length).toBe(20 + size + (size % 2));
    }
  }
});

test("draft bodies are never bundled", async ({}, info) => {
  const dir = info.outputPath("content/guides");
  mkdirSync(dir, { recursive: true });
  writeFileSync(
    join(dir, "draft.md"),
    '---\n{"draft":true}\n---\nPrivate draft',
  );
  expect(buildLibrary(info.outputDir)).toBe("export default []");
});

test("published routes, SSR, metadata, structured data and sitemap", async ({
  page,
  request,
}) => {
  test.setTimeout(90000);
  const titles = new Set(),
    descriptions = new Set();
  const sitemap = await (await request.get("/sitemaps/pages.xml")).text();
  for (const path of ["/guides", ...Object.values(paths)]) {
    expect(sitemap).toContain(path + "</loc>");
    const response = await page.goto(path + "?scope=property-101");
    expect(response?.status()).toBe(200);
    expect(await response!.text()).toContain(
      path === "/guides" ? "Featured guide" : "Key takeaways",
    );
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
      "href",
      "http://localhost:3000" + path,
    );
    titles.add(await page.title());
    descriptions.add(
      await page.locator('meta[name="description"]').getAttribute("content"),
    );
    const image = await page
      .locator('meta[property="og:image"]')
      .getAttribute("content");
    expect((await request.get(new URL(image!).pathname)).ok()).toBeTruthy();
    const data = (
      await page.locator('script[type="application/ld+json"]').allTextContents()
    ).map((text) => JSON.parse(text));
    const crumbs = data.find((d) => d["@type"] === "BreadcrumbList");
    expect(crumbs.itemListElement.at(-1).item).toBe(
      "http://localhost:3000" + path,
    );
    if (path !== "/guides") {
      const article = data.find((d) => d["@type"] === "Article");
      expect(article.headline).toBe(await page.locator("h1").innerText());
      expect(article.dateModified >= article.datePublished).toBe(true);
      expect(article.image).toBe(image);
      await expect(page.locator('meta[property="og:type"]')).toHaveAttribute(
        "content",
        "article",
      );
      expect(
        await page
          .locator(".contents nav a")
          .evaluateAll((links) =>
            links.every((a) =>
              document.getElementById(a.getAttribute("href")!.slice(1)),
            ),
          ),
      ).toBe(true);
    }
    const external = page.locator('.publication a[href^="https:"]');
    expect(await external.count()).toBeGreaterThan(0);
    expect(
      await external.evaluateAll((links) =>
        links.every(
          (a) =>
            a.getAttribute("target") === "_blank" &&
            a.getAttribute("rel") === "noopener noreferrer",
        ),
      ),
    ).toBe(true);
  }
  expect(titles.size).toBe(7);
  expect(descriptions.size).toBe(7);
  expect((await request.get("/guides/unpublished-example")).status()).toBe(404);
  expect((await request.get("/api/guides/unpublished-example")).status()).toBe(
    404,
  );
});

test("mobile navigation, search, category, contents and keyboard enlargement", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 850 });
  await page.goto("/sheriff-sales");
  await page.getByRole("link", { name: "Research Guides" }).click();
  await expect(page.locator(".story-card")).toHaveCount(5);
  await page.getByRole("button", { name: "Court Records" }).click();
  await expect(page.locator(".story-card")).toHaveCount(1);
  await page.getByRole("searchbox").fill("budget");
  await expect(page.locator(".story-card")).toHaveCount(0);
  await page.getByRole("button", { name: "Clear filters" }).click();
  await page.getByRole("searchbox").fill("mg-23-000226");
  await page.locator(".story-card").click();
  await expect(page).toHaveURL(new RegExp(paths.court + "$"));
  await page.reload();
  await page.locator(".contents summary").click();
  await page
    .locator(".contents details")
    .getByText("Search by case number")
    .click();
  await expect(page).toHaveURL(/#search-by-case-number$/);
  const open = page.getByRole("button", {
    name: /Enlarge image: Case number search/,
  });
  await open.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  await expect(
    page
      .getByRole("link", { name: "Department of Court Records", exact: false })
      .last(),
  ).toHaveAttribute("href", resources.court[2]);
});

test("calculator adds costs in cents, rejects malformed and missing amounts", async ({
  page,
}) => {
  await page.goto(paths.bid + "#maximum-bid-calculator");
  const inputs = page.locator(".bid-inputs input");
  const result = page.locator(".bid-result output");
  for (const [i, v] of [
    "150,000.00",
    "35000",
    "12000",
    "5000",
    "3000",
    "5000",
    "10000",
    "15000",
  ].entries())
    await inputs.nth(i).fill(v);
  await expect(result).toHaveText("$65,000.00");
  await inputs.nth(2).fill("12000.01");
  await expect(result).toHaveText("$64,999.99");
  for (const value of ["", "-1", "abc", "1e6", "1.003", "1,2"]) {
    await inputs.first().fill(value);
    await expect(result).toHaveText("Complete all amounts");
  }
  await inputs.first().fill("0");
  await expect(result).toHaveText("-$85,000.01");
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await expect(inputs.nth(1)).toHaveValue("");
});

test("the reported status uses the search label and links to its guide section", async ({
  page,
}) => {
  await page.goto("/listing/1");
  const status = page.getByText("Reported status", { exact: true }).locator("..");
  await expect(status.getByText("Advertised", { exact: true })).toBeVisible();
  const popup = page.waitForEvent("popup");
  await status.getByRole("link", { name: "What does this status mean?" }).click();
  const guide = await popup;
  await expect(guide).toHaveURL(paths.start + "#sale-status");
  await expect(guide.locator("#sale-status")).toBeVisible();
});

test("clipboard and checklist remain tied to the selected property", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/property/synthetic-1-lane-101");
  for (const [label, value] of [
    ["case number", "TEST"],
    ["parcel ID", "0000A00000000001"],
  ]) {
    await page.getByRole("button", { name: "Copy " + label }).click();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      value,
    );
  }
  const popup = page.waitForEvent("popup");
  await page.getByRole("link", { name: "Due diligence checklist" }).click();
  const list = await popup;
  await expect(list).toHaveURL(/scope=property-101#property-checklist/);
  await expect(list.getByRole("checkbox")).toHaveCount(34);
  await list.getByRole("checkbox").first().check();
  await list.reload();
  await expect(list.getByRole("checkbox").first()).toBeChecked();
  await expect(list.getByText("1 of 34 complete")).toBeVisible();
  await list.emulateMedia({ media: "print" });
  await expect(list.locator(".contents")).toBeHidden();
  await expect(list.locator("fieldset")).toHaveCount(6);
  await expect(list.getByRole("checkbox").first()).toBeVisible();
  await expect(list.getByRole("heading", { level: 1 })).toBeVisible();
  await list.pdf({
    path: test.info().outputPath("checklist.pdf"),
    format: "Letter",
    margin: { top: "0.5in", bottom: "0.5in", left: "0.5in", right: "0.5in" },
  });
  await list.emulateMedia({ media: "screen" });
  await list.goto(paths.checklist + "?scope=listing-101");
  await expect(list.getByRole("checkbox").first()).not.toBeChecked();
  await list.goto(paths.checklist);
  await expect(list.getByRole("checkbox").first()).not.toBeChecked();
  await list.goto(paths.checklist + "?scope=property-101");
  list.once("dialog", (dialog) => dialog.accept());
  await list.getByRole("button", { name: "Reset" }).click();
  await list.reload();
  await expect(list.getByRole("checkbox").first()).not.toBeChecked();
});

test("guides open without disturbing filtered results and map", async ({
  page,
}) => {
  await page.goto("/sheriff-sales?bedsMin=3");
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await page.getByRole("button", { name: "Research tools" }).click();
  const newTab = page.waitForEvent("popup");
  await page.getByRole("link", { name: "How to check for liens" }).click();
  const guide = await newTab;
  await expect(guide).toHaveURL(new RegExp(paths.liens));
  await guide.close();
  await expect(page.getByLabel("Minimum bedrooms")).toHaveValue("3");
  await expect(page.locator(".property-card")).toHaveCount(1);
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
});

for (const width of [390, 1440]) {
  test("guide layout and accessibility at " + width, async ({ page }, info) => {
    test.setTimeout(120000);
    await page.setViewportSize({ width, height: 900 });
    for (const [name, path] of Object.entries({
      library: "/guides",
      ...paths,
    })) {
      await page.goto(path);
      await expect(page.locator(".publication")).toBeVisible();
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
        name,
      ).toBeLessThanOrEqual(width);
      await page.screenshot({
        path: info.outputPath(name + "-" + width + ".png"),
      });
      if (name === "court" || name === "bid" || name === "checklist") {
        const selector =
          name === "court"
            ? "#search-by-case-number"
            : name === "bid"
              ? "#maximum-bid-calculator"
              : "#property-checklist";
        await page.locator(selector).evaluate((el) => el.scrollIntoView());
        if (name === "court") {
          await expect(
            page.locator(".record-image>button img").nth(1),
          ).toHaveJSProperty("complete", true);
          if (width > 800)
            await expect(page.locator(".contents")).toBeInViewport();
        }
        await page.screenshot({
          path: info.outputPath(name + "-detail-" + width + ".png"),
        });
      }
      if (["court", "library", "bid", "checklist"].includes(name)) {
        const audit = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
          .analyze();
        expect
          .soft(
            audit.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
            name,
          )
          .toEqual([]);
      }
    }
  });
}
