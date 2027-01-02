import type { Auction, Place } from "~~/shared/types";
import { archivePath, slug, propertyPath } from "~~/shared/format";
import { guides } from "~~/shared/guides";
import library from "#research-library";
export default defineEventHandler(async (event) => {
  const config = useRuntimeConfig(event),
    base = config.apiOrigin + "/api/v1",
    name = getRouterParam(event, "shard");
  const paths: string[] = [];
  if (name === "pages.xml") {
    paths.push(
      "/sheriff-sales",
      "/archive",
      "/guides",
      ...library.map((article) => "/guides/" + article.slug),
      ...Object.keys(guides).map((k) => "/" + k),
    );
    const [dates, munis, zips] = await Promise.all([
      $fetch<Auction[]>(base + "/auctions"),
      $fetch<Place[]>(base + "/municipalities"),
      $fetch<Place[]>(base + "/municipalities", {
        query: { kind: "zip_code" },
      }),
    ]);
    for (const d of dates.filter((d) => d.count >= 3))
      paths.push(
        archivePath(d.auction_date),
        "/sheriff-sales/" + d.auction_date.slice(0, 4),
      );
    for (const p of munis.filter((p) => p.count >= 3))
      paths.push("/municipality/" + slug(p.name));
    for (const p of zips.filter((p) => p.count >= 3 && /^\d{5}$/.test(p.name)))
      paths.push("/zip/" + p.name);
  } else {
    const n = name?.match(/^([1-9]\d{0,3})\.xml$/)?.[1];
    if (!n) throw createError({ statusCode: 404 });
    const records = await $fetch<{ property_id: number; address: string }[]>(
      base + "/sitemap/properties",
      { query: { page: n } },
    );
    if (!records.length) throw createError({ statusCode: 404 });
    for (const p of records) paths.push(propertyPath({ ...p, listing_id: 0 }));
  }
  setHeader(event, "Content-Type", "application/xml");
  setHeader(event, "Cache-Control", "public, max-age=120");
  return xmlMap(paths, config.public.siteOrigin);
});
