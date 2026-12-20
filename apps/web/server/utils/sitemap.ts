export function xmlMap(paths: string[], origin: string, index = false) {
  const tag = index ? "sitemap" : "url",
    root = index ? "sitemapindex" : "urlset";
  const entries = [...new Set(paths)].map(
    (path) =>
      "<" +
      tag +
      "><loc>" +
      new URL(path, origin).href
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;") +
      "</loc></" +
      tag +
      ">",
  );
  return (
    '<?xml version="1.0" encoding="UTF-8"?><' +
    root +
    ' xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' +
    entries.join("") +
    "</" +
    root +
    ">"
  );
}
