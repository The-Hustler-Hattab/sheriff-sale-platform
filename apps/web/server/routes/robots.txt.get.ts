export default defineEventHandler((event) => {
  setHeader(event, "Content-Type", "text/plain");
  return (
    "User-agent: *\nDisallow: /api/\nDisallow: /saved\nSitemap: " +
    useRuntimeConfig(event).public.siteOrigin +
    "/sitemap.xml\n"
  );
});
