import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";
export default defineConfig({
  plugins: [tailwindcss()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:8765" } } },
  build: {
    rolldownOptions: { input: ["index.html", "team.html"] },
    outDir: "../src/agent_studio/static",
    emptyOutDir: true,
  },
});
