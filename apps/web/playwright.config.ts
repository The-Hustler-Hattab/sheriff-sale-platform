import { defineConfig } from "@playwright/test";
const apiPort = Number(process.env.MARKET_TEST_API_PORT || 8174);
const webPort = Number(process.env.MARKET_TEST_WEB_PORT || 3174);
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:" + webPort,
    channel: process.env.PLAYWRIGHT_CHANNEL || "chromium",
    viewport: { width: 1440, height: 900 },
    launchOptions: {
      args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
    },
  },
  webServer: [
    { command: "node tests/fixture.mjs", port: apiPort },
    {
      command: "node .output/server/index.mjs",
      port: webPort,
      env: {
        NITRO_HOST: "127.0.0.1",
        NITRO_PORT: String(webPort),
        NUXT_API_ORIGIN: "http://127.0.0.1:" + apiPort,
      },
    },
  ],
});
