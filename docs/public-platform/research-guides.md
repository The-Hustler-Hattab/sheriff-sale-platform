# Publishing Research Guides

Work in `apps/web` with Node 24.15+ in the 24 series. The site builds trusted Markdown into a server-only Nitro virtual module using Marked. Nuxt renders the index and articles on the server. This keeps the browser free of the Markdown parser and avoids a content database. The existing FastAPI service and publication process need no changes.

## Add a guide

1. Copy a file under `content/guides` to a new `.md` file. Keep the JSON frontmatter between lines containing only `---`. Start with `"draft": true`. Draft bodies and metadata are omitted from the library, API, routes and sitemap. Everything under `public` is publicly servable even for drafts. Keep private material outside the project.
2. Use a unique lowercase hyphenated `slug`. Set `title`, `description` (the introduction), `author`, `published` and `updated` (YYYY-MM-DD), `category`, `tags`, `minutes`, `seoTitle` and `seoDescription`. Choose a numeric `order` for previous and next links. The first published featured guide leads the library. Other guides with `featured` set to true carry the featured label. Existing categories populate the filters automatically. Search matches title, introduction, tags and category.
3. Add a sanitized, rights-cleared landscape WebP to `public/guides` using a lowercase hyphenated filename. Set `image` to its filename and `alt` to a description. The current covers are 720 × 356 pixels. Keep key details near the center for responsive cropping. Use `related` for published slugs without paths. Use `references` for resource keys from `shared/research.ts`.
4. Write a short opening paragraph. Use plain, unique `##` headings to generate the contents links. Check any existing inbound anchors before renaming a heading. Link internally with `[Property search](/sheriff-sales)`. Use `[Sheriff’s FAQ](source:faq)` to cite an official URL listed in the guide’s references. Add new verified destinations once in the resources registry. Raw HTML and arbitrary external URLs are rejected.
5. Recheck every time-sensitive claim against current published instructions. Identify conflicts and cite the instructions near the claim. Date historical examples, distinguish firsthand opinions from hypothetical scenarios, and have counsel review legal interpretations. Check the last modified date. Set `draft` to false to preview locally, rebuild and test before including the file in a release.

## Blocks

Each directive starts at the beginning of a line and runs until the next directive. Use `::text` to resume ordinary Markdown. The page adds the H1, byline, sources, disclaimer, related cards and navigation.

```md
::info Key takeaways
Save the number and printed date together.

::text
## Check the notice

::steps
1. Match the sale number.
2. Check the latest [official list](source:sales).

::image sheriff-advertisement
::faq Where do I find the case ID?
Look for the Case Number column in the notice.
```

Use `::warning Title`, `::experience Title`, `::glossary` with a Markdown list, or `::table Accessible name` followed by a Markdown table. To compare dollar values, use `::chart Caption` followed by one line per bar in the form `Label | 23000`. Use `::calculator` and `::checklist` on their own lines. Checklist items live in `content/checklist.json`. The local storage key includes the verified property ID or a listing ID fallback. A general checklist is separate. Item text identifies saved checks, so changing wording resets that item. No calculator values are sent to the server.

## Source images

Build tutorial images only from the actual supplied records. Export permitted regions into new opaque images before annotation. Remove account information, party lists, addresses, irrelevant personal details and unrelated case notes. Discard embedded metadata. Inspect every exported size at full resolution. Never rely on styling or reversible layers. Register a new instructional image in `illustrations` in `shared/research.ts` with width, height, alt text and caption. Save full-size and half-size versions as `name.webp` and `name-small.webp` and reference `::image name`.

The January 1, 2027 case summary and result images do not display the historical judgment or its vacatur. Those facts came from the contributor’s separate review notes. The wildcard example and optional tiebreaker behavior came from the supplied county form capture. Do not automate authentication or verification. Check the live form manually when updating this walkthrough.

## Local verification

From `apps/web` in PowerShell, with Node 24 selected, run the following.

```powershell
npm ci
npm run typecheck
npm run build
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npx playwright test
```

Playwright starts local fixture and web servers. Set `MARKET_TEST_API_PORT` and `MARKET_TEST_WEB_PORT` to unused ports if needed. Review `test-results` for desktop and mobile captures. For an editorial preview run `npm run dev` and visit `/guides`. Restart after editing content if needed. Check print preview, keyboard access, page source, image links, `/sitemaps/pages.xml` and the configured `NUXT_PUBLIC_SITE_ORIGIN` before the usual web release. The sitemap also requires the public API. To withdraw a guide, remove inbound references, mark it as a draft, remove any associated public files no longer required, then rebuild.
