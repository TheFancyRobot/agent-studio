import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "tests",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:18765",
    // Most run tests use the actions behind this remembered disclosure.
    storageState: {
      cookies: [],
      origins: [
        {
          origin: "http://127.0.0.1:18765",
          localStorage: [{ name: "runActions", value: "true" }],
        },
      ],
    },
  },
  webServer: {
    command: "../.venv/bin/python tests/server.py",
    url: "http://127.0.0.1:18765/api/project",
    reuseExistingServer: false,
  },
});
