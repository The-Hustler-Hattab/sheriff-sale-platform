import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:3174",
    channel: process.env.PLAYWRIGHT_CHANNEL || "chromium",
    viewport: { width: 1440, height: 900 },
    launchOptions: {
      args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
    },
  },
  webServer: [
    { command: "node tests/fixture.mjs", port: 8174 },
    {
      command: "node .output/server/index.mjs",
      port: 3174,
      env: {
        NITRO_HOST: "127.0.0.1",
        NITRO_PORT: "3174",
        NUXT_API_ORIGIN: "http://127.0.0.1:8174",
      },
    },
  ],
});
