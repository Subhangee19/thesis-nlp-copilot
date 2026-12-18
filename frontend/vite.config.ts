/// <reference types="vitest/config" />
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { safeDataset } from "./src/lib/dataset.ts";

// Backend the dev server proxies to. Never port 8000 (reserved for the
// developer's own server); the evaluated backend is unchanged.
const BACKEND = (process.env.VITE_BACKEND ?? "http://127.0.0.1:8001").replace(/\/+$/, "");
if (new URL(BACKEND).port === "8000") {
  throw new Error("VITE_BACKEND must not use port 8000 (reserved); use 8001 or higher.");
}

// /api/dataset is answered here, not proxied: only the safe fields
// (dataset, sha256, counts) reach the browser, never app_dir (a local path).
function safeDatasetEndpoint(): Plugin {
  return {
    name: "safe-dataset-endpoint",
    configureServer(server) {
      server.middlewares.use("/api/dataset", async (_req, res) => {
        res.setHeader("Content-Type", "application/json");
        try {
          const r = await fetch(`${BACKEND}/dataset`);
          const safe = r.ok ? safeDataset(await r.json()) : null;
          res.statusCode = safe ? 200 : 502;
          res.end(JSON.stringify(safe ?? { detail: "The backend returned no dataset information." }));
        } catch {
          res.statusCode = 502;
          res.end(JSON.stringify({ detail: "The backend is not reachable." }));
        }
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), safeDatasetEndpoint()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      // Allow-list: only the two endpoints the UI uses (dataset is handled above).
      "^/api/(health|query)$": {
        target: BACKEND,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
