import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import { pdfjsAssetsPlugin } from "./scripts/pdfjs-assets-plugin";

// https://vite.dev/config/
export default () => {
  return defineConfig({
    plugins: [react(), pdfjsAssetsPlugin()],
    server: {
      port: 5000,
      watch: {
        awaitWriteFinish: {
          stabilityThreshold: 1200,
          pollInterval: 100,
        },
      }
    },
    resolve: {
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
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
    worker: {
      format: "es",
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
