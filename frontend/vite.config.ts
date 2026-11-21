import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { createHash } from "node:crypto";
import { readFileSync, realpathSync, unwatchFile, watchFile } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath, URL } from "node:url";

const studioRoot = fileURLToPath(new URL(".", import.meta.url));

function editorPackageFingerprint() {
  return ["lunar-editor-core", "lunar-editor-react"].map(name => {
    const manifest = resolve(studioRoot, "node_modules/@mache-hangar", name, "package.json");
    try {
      return `${realpathSync(manifest)}:${readFileSync(manifest, "utf8")}`;
    } catch {
      return `${name}:not-installed`;
    }
  }).join("\n");
}

function refreshInstalledEditors(initial: string): Plugin {
  return {
    name: "refresh-installed-editors",
    configureServer(server) {
      let previous = initial;
      // pnpm writes this marker after installing the new package links. Watching
      // package.json alone can restart too early, before installation finishes.
      const marker = resolve(studioRoot, "../node_modules/.modules.yaml");
      const onInstall = () => {
        const current = editorPackageFingerprint();
        if (current === previous || current.includes(":not-installed")) return;
        previous = current;
        void server.restart().catch(error => server.config.logger.error(String(error)));
      };
      watchFile(marker, { interval: 1000, persistent: false }, onInstall);
      server.httpServer?.once("close", () => unwatchFile(marker, onInstall));
    },
  };
}

// https://vite.dev/config/
export default ({ mode }: { mode: string }) => {
  const env = { ...loadEnv(mode, studioRoot, ''), ...process.env };
  const proxy = { '/api': { target: `http://127.0.0.1:${env.LUNAR_API_PORT || 8000}`, changeOrigin: true } };
  const frontendPort = Number(env.LUNAR_FRONTEND_PORT || env.FRONTEND_PORT || 5000);
  const fingerprint = editorPackageFingerprint();
  const editorCacheKey = createHash("sha256").update(fingerprint).digest("hex").slice(0, 12);
  return defineConfig({
    cacheDir: resolve(studioRoot, "node_modules/.vite", `editor-${editorCacheKey}`),
    plugins: [react(), refreshInstalledEditors(fingerprint)],
    server: {
      host: '127.0.0.1',
      port: frontendPort,
      strictPort: true,
      proxy,
      watch: {
        awaitWriteFinish: {
          stabilityThreshold: 1200,
          pollInterval: 100,
        },
      }
    },
    preview: { host: '127.0.0.1', port: frontendPort, strictPort: true, proxy },
    resolve: {
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
        "@studio": fileURLToPath(new URL("./src/modules/studio", import.meta.url)),
      },
      dedupe: ["react", "react-dom"],
    },
    css: {
      devSourcemap: true,
      preprocessorOptions: {
        less: {
          javascriptEnabled: true,
        },
      },
    },
    // 开启 source map，以便在开发时能够看到源码级别的错误位置
    esbuild: {
      sourcemap: true,
    },
    optimizeDeps: {
      // Logo URLs are relative to the published modules' import.meta.url.
      // Preserve that location instead of moving UI modules into .vite/deps.
      exclude: ["@mache-hangar/components"],
    },
    build: {
      sourcemap: false,
      commonjsOptions: {
        include: [/node_modules/],
      },
    },
  });
};
