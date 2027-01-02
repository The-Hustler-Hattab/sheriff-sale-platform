import { themeBootstrap } from "./shared/theme";
import { buildLibrary } from "./build/research";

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
  watch: ["content/guides/**"],
  nitro: {
    compressPublicAssets: true,
    virtual: { "#research-library": buildLibrary(import.meta.dirname) },
  },
  app: {
    head: {
      htmlAttrs: { lang: "en" },
      script: [{ innerHTML: themeBootstrap, tagPriority: "critical" }],
      meta: [
        { name: "viewport", content: "width=device-width, initial-scale=1" },
      ],
      link: [{ rel: "icon", href: "/favicon.svg" }],
    },
  },
});
