export default defineEventHandler(async (event) => {
  const config = useRuntimeConfig(event);
  const count = await $fetch<number>(
    config.apiOrigin + "/api/v1/sitemap/count",
    { timeout: 8000, retry: 0 },
  );
  setHeader(event, "Content-Type", "application/xml");
  setHeader(event, "Cache-Control", "public, max-age=120");
  return xmlMap(
    [
      "/sitemaps/pages.xml",
      ...Array.from(
        { length: Math.ceil(count / 1000) },
        (_, i) => "/sitemaps/" + (i + 1) + ".xml",
      ),
    ],
    config.public.siteOrigin,
    true,
  );
});
