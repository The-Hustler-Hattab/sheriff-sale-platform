export default defineEventHandler(async (event) => {
  return proxyRequest(
    event,
    new URL("/api/v1/listings/export", useRuntimeConfig(event).apiOrigin).href,
    { headers: { "accept-encoding": "identity" } },
  );
});
