// Two publication-wide resources have finite cache cardinality. Search URLs bypass this cache.
const metadataCache = new Map<string, { expires: number; body: unknown }>();
export default defineEventHandler(async (event) => {
  const path = getRouterParam(event, "path") || "";
  if (!/^[a-z0-9/-]+$/.test(path)) throw createError({ statusCode: 404 });
  const url = new URL("/api/v1/" + path, useRuntimeConfig(event).apiOrigin);
  url.search = getRequestURL(event).search;
  const cacheable = !url.search && (path === "auctions" || path === "filters");
  if (cacheable) {
    const entry = metadataCache.get(path);
    if (entry && entry.expires > Date.now()) {
      setHeader(event, "Cache-Control", "public, max-age=15");
      return entry.body;
    }
  }
  try {
    const response = await $fetch.raw(url.href, {
      retry: 0,
      timeout: 8000,
      ignoreResponseError: true,
    });
    setResponseStatus(event, response.status);
    setHeader(
      event,
      "Cache-Control",
      response.headers.get("cache-control") || "no-store",
    );
    if (cacheable && response.status === 200)
      metadataCache.set(path, {
        expires: Date.now() + 30000,
        body: response._data,
      });
    return response._data;
  } catch {
    throw createError({
      statusCode: 503,
      statusMessage: "Publication temporarily unavailable",
    });
  }
});
