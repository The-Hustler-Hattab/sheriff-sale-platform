export function usePageMeta(
  title: MaybeRefOrGetter<string>,
  description: MaybeRefOrGetter<string>,
  path: MaybeRefOrGetter<string>,
  noindex: MaybeRefOrGetter<boolean> = false,
  article?: { image: string; alt: string; title?: string },
) {
  const config = useRuntimeConfig().public;
  const canonical = computed(
    () => new URL(toValue(path), config.siteOrigin).href,
  );
  const fullTitle = computed(() => toValue(title) + " | " + config.siteName);
  useSeoMeta({
    title: fullTitle,
    description: () => toValue(description),
    ogTitle: fullTitle,
    ogDescription: () => toValue(description),
    ogUrl: canonical,
    ogType: article?.title ? "article" : "website",
    twitterCard: article ? "summary_large_image" : "summary",
    ...(article && {
      ogImage: new URL("/guides/" + article.image, config.siteOrigin).href,
      ogImageAlt: article.alt,
      twitterImage: new URL("/guides/" + article.image, config.siteOrigin).href,
      twitterImageAlt: article.alt,
    }),
    robots: () => (toValue(noindex) ? "noindex, follow" : "index, follow"),
  });
  useHead(() => ({
    link: [{ rel: "canonical", href: canonical.value }],
    script: [
      {
        type: "application/ld+json",
        textContent: JSON.stringify({
          "@context": "https://schema.org",
          "@type": "BreadcrumbList",
          itemListElement: [
            {
              "@type": "ListItem",
              position: 1,
              name: "Property search",
              item: new URL("/sheriff-sales", config.siteOrigin).href,
            },
            ...(article?.title
              ? [
                  {
                    "@type": "ListItem",
                    position: 2,
                    name: "Research Guides",
                    item: new URL("/guides", config.siteOrigin).href,
                  },
                ]
              : []),
            {
              "@type": "ListItem",
              position: article?.title ? 3 : 2,
              name: article?.title || toValue(title),
              item: canonical.value,
            },
          ],
        }).replace(/</g, "\\u003c"),
      },
    ],
  }));
}
