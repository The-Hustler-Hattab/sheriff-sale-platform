import library from "#research-library";
export default defineEventHandler((event) => {
  const article = library.find(
    (item) => item.slug === getRouterParam(event, "slug"),
  );
  if (!article)
    throw createError({ statusCode: 404, statusMessage: "Guide not found" });
  return article;
});
