import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import type { Plugin } from "vite";

const frontendRoot = fileURLToPath(new URL(".", import.meta.url));

export function developmentReadiness(): Plugin {
  return {
    name: "lunar-development-readiness",
    configureServer(server) {
      // Keep launcher probes independent of page compilation.
      server.middlewares.use((request, response, next) => {
        if (request.method !== "GET" || request.url !== "/__lunar_dev_health") return next();
        response.setHeader("Content-Type", "application/json");
        response.setHeader("Cache-Control", "no-store");
        response.end(JSON.stringify({ status: "ok", service: "lunar-web" }));
      });
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, frontendRoot, ''), ...process.env };
  const proxy = { '/api': { target: `http://127.0.0.1:${env.LUNAR_API_PORT || 8000}`, changeOrigin: true } };
  const frontendPort = Number(env.LUNAR_FRONTEND_PORT || env.FRONTEND_PORT || 5100);
  return {
    plugins: [developmentReadiness(), react()],
    server: {
      host: '127.0.0.1',
      port: frontendPort,
      strictPort: true,
      proxy,
      watch: {
        ignored: ['**/.cache/**', '**/coverage/**'],
        awaitWriteFinish: {
          stabilityThreshold: 1200,
        },
      }
    },
    preview: { port: frontendPort },
    resolve: {
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
      },
      dedupe: ["react", "react-dom"],
    },
    css: {
      devSourcemap: true,
    },
    optimizeDeps: {
      // This is a single-page app; test HTML and cached builds are not entries.
      entries: ["index.html"],
      // Logo URLs are relative to the published modules' import.meta.url.
      // Preserve that location instead of moving UI modules into .vite/deps.
      exclude: ["@mache-hangar/components"],
    },
  };
});
