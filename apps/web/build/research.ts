/// <reference types="node" />
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { Marked } from "marked";
import { slug } from "../shared/format";
import {
  blockTypes,
  resources,
  illustrations,
  type GuideArticle,
  type GuideMeta,
  type Resource,
} from "../shared/research";

function validate(meta: GuideMeta, root: string) {
  for (const field of [
    meta.title,
    meta.description,
    meta.slug,
    meta.image,
    meta.alt,
    meta.author,
    meta.category,
    meta.seoTitle,
    meta.seoDescription,
  ]) {
    if (typeof field !== "string" || !field.trim())
      throw Error("Missing guide metadata");
  }
  for (const value of [meta.published, meta.updated]) {
    if (
      !/^\d{4}-\d\d-\d\d$/.test(value) ||
      new Date(value).toISOString().slice(0, 10) !== value
    )
      throw Error("Invalid guide date");
  }
  if (
    meta.updated < meta.published ||
    meta.slug !== slug(meta.slug) ||
    !Number.isInteger(meta.order) ||
    !Number.isInteger(meta.minutes) ||
    meta.minutes < 1 ||
    typeof meta.featured !== "boolean" ||
    meta.draft !== false
  )
    throw Error("Invalid guide metadata");
  if (
    !/^[a-z0-9-]+\.webp$/.test(meta.image) ||
    !existsSync(join(root, "public/guides", meta.image))
  )
    throw Error("Missing cover");
  for (const values of [meta.references, meta.tags, meta.related]) {
    if (
      !Array.isArray(values) ||
      !values.length ||
      values.some((v) => typeof v !== "string" || !v.trim())
    )
      throw Error("Invalid guide list");
  }
  if (meta.references.some((key) => !Object.hasOwn(resources, key)))
    throw Error("Unknown reference");
}

function compile(meta: GuideMeta, body: string): GuideArticle {
  const toc: GuideArticle["toc"] = [];
  const parser = new Marked({
    async: false,
    renderer: {
      html() {
        throw Error("Raw HTML is not supported");
      },
      image() {
        throw Error("Use an image block");
      },
      link(token) {
        if (token.href.startsWith("source:")) {
          const key = token.href.slice(7) as Resource;
          if (!meta.references.includes(key))
            throw Error("Undeclared source " + key);
          token.href = resources[key][2];
        } else if (!/^\/(?!\/)[a-z0-9/#-]+$/.test(token.href))
          throw Error("Use internal paths or source keys");
        const external = token.href.startsWith("https://")
          ? ' target="_blank" rel="noopener noreferrer"'
          : "";
        return (
          '<a href="' +
          token.href +
          '"' +
          external +
          ">" +
          this.parser.parseInline(token.tokens) +
          "</a>"
        );
      },
      heading({ depth, text }) {
        const id = slug(text);
        if (
          depth !== 2 ||
          !id ||
          toc.some((h) => h.id === id) ||
          /[<>]/.test(text)
        )
          throw Error("Expected unique plain H2");
        toc.push({ id, label: text });
        return '<h2 id="' + id + '">' + text + "</h2>";
      },
    },
  });
  const blocks = body
    .trim()
    .split(/^::/m)
    .map((chunk, index) => {
      const [header = "", ...lines] = chunk.split("\n");
      const [name, ...label] = header.trim().split(" ");
      const kind = index === 0 ? "text" : blockTypes.find((t) => t === name);
      const title = index === 0 ? "" : label.join(" ");
      if (!kind || (kind === "image" && !Object.hasOwn(illustrations, title)))
        throw Error("Unknown block " + header);
      if (kind === "chart") {
        const rows = lines
          .filter((line) => line.trim())
          .map((line): [string, number] => {
            const match = /^(.+) \| (\d+)$/.exec(line);
            if (!match?.[1] || !Number.isSafeInteger(Number(match[2])))
              throw Error("Expected chart label | whole dollars");
            return [match[1], Number(match[2])];
          });
        if (!rows.length) throw Error("Empty chart");
        return { kind, title, html: "", rows };
      }
      const html = parser.parse(index === 0 ? chunk : lines.join("\n"), {
        async: false,
      });
      return { kind, title, html };
    })
    .filter((b) => b.kind !== "text" || b.html);
  if (!toc.length) throw Error("Missing sections");
  return { ...meta, blocks, toc };
}

// Only published articles enter the Nitro bundle. No runtime filesystem or database.
export function buildLibrary(root: string) {
  const dir = join(root, "content/guides");
  const articles: GuideArticle[] = [];
  for (const file of readdirSync(dir).filter((file) => file.endsWith(".md"))) {
    try {
      const raw = readFileSync(join(dir, file), "utf8").replaceAll(
        "\r\n",
        "\n",
      );
      const match = /^---\n([\s\S]+?)\n---\n([\s\S]+)$/.exec(raw);
      if (!match?.[1] || !match[2])
        throw Error("Expected JSON frontmatter and body");
      const meta: GuideMeta = JSON.parse(match[1]);
      if (meta.draft === true) continue;
      validate(meta, root);
      if (
        articles.some(
          (a) =>
            a.slug === meta.slug ||
            a.seoTitle === meta.seoTitle ||
            a.seoDescription === meta.seoDescription,
        )
      )
        throw Error("Duplicate slug or SEO metadata");
      articles.push(compile(meta, match[2]));
    } catch (err) {
      throw Error(file + ": " + String(err));
    }
  }
  for (const a of articles) {
    for (const related of a.related)
      if (
        related === a.slug ||
        !articles.some((other) => other.slug === related)
      )
        throw Error("Invalid related guide " + related);
  }
  return (
    "export default " +
    JSON.stringify(articles.sort((a, b) => a.order - b.order))
  );
}
