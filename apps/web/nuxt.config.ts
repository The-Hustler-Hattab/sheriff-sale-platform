export default defineNuxtConfig({
  compatibilityDate: "2025-07-15",
  modules: ["@nuxt/ui"],
  ui: { fonts: false, colorMode: false },
  devtools: { enabled: false },
  // Rolldown fails to decode the map chunk in Nuxt's stable-entry hook on Linux.
  experimental: { entryImportMap: false },
  css: ["~/assets/main.css"],
  typescript: { strict: true },
  vite: { ssr: { noExternal: ["lucide-vue-next"] } },
  runtimeConfig: {
    apiOrigin: "http://127.0.0.1:8000",
    public: {
      siteName: "Allegheny Sheriff Sales",
      siteOrigin: "http://localhost:3000",
      mapStyle: "",
      adsEnabled: false,
    },
  },
  nitro: { compressPublicAssets: true },
  app: {
    head: {
      htmlAttrs: { lang: "en" },
      meta: [
        { name: "viewport", content: "width=device-width, initial-scale=1" },
      ],
      link: [{ rel: "icon", href: "/favicon.svg" }],
    },
  },
});
