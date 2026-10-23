/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backend = process.env.NEXUS3D_BACKEND_URL ?? "http://127.0.0.1:8000";

// Coolify and similar platforms pass the commit as SOURCE_COMMIT.
const commit = (process.env.SOURCE_COMMIT ?? process.env.GIT_COMMIT ?? "").slice(0, 7);

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: {
    __BUILD__: JSON.stringify({ time: new Date().toISOString(), commit }),
  },
  server: {
    host: "127.0.0.1",
    // Keep the browser's Host header so the backend's same-origin check sees one origin,
    // as it would behind a reverse proxy that preserves Host.
    proxy: { "/api": { target: backend, changeOrigin: false, ws: true } },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
