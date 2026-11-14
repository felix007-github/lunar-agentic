import type { IncomingMessage, ServerResponse } from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, URL } from "node:url";
import type { Plugin, ViteDevServer } from "vite";

const pdfjsAssetDirs = ["cmaps", "iccs", "standard_fonts", "wasm"];

function pdfjsAssetContentType(filePath: string) {
  if (filePath.endsWith(".js")) {
    return "text/javascript";
  }
  if (filePath.endsWith(".wasm")) {
    return "application/wasm";
  }
  if (filePath.endsWith(".bcmap") || filePath.endsWith(".pfb") || filePath.endsWith(".icc")) {
    return "application/octet-stream";
  }
  return "text/plain";
}

export function pdfjsAssetsPlugin(): Plugin {
  const appRoot = fileURLToPath(new URL("../", import.meta.url));
  const pdfjsRoot = path.resolve(appRoot, "node_modules/pdfjs-dist");

  return {
    name: "pdfjs-assets",
    configureServer(server: ViteDevServer) {
      server.middlewares.use("/pdfjs", (request: IncomingMessage, response: ServerResponse, next: () => void) => {
        const requestUrl = request.url || "";
        const cleanUrl = decodeURIComponent(requestUrl.split("?")[0]).replace(/^\/+/, "");
        const filePath = path.resolve(pdfjsRoot, cleanUrl);

        if (!filePath.startsWith(pdfjsRoot) || !fs.existsSync(filePath)) {
          next();
          return;
        }

        response.setHeader("Content-Type", pdfjsAssetContentType(filePath));
        fs.createReadStream(filePath).pipe(response);
      });
    },
    generateBundle() {
      for (const dirName of pdfjsAssetDirs) {
        const sourceDir = path.join(pdfjsRoot, dirName);
        for (const fileName of fs.readdirSync(sourceDir)) {
          const filePath = path.join(sourceDir, fileName);
          if (!fs.statSync(filePath).isFile()) {
            continue;
          }

          this.emitFile({
            type: "asset",
            fileName: `pdfjs/${dirName}/${fileName}`,
            source: fs.readFileSync(filePath),
          });
        }
      }
    },
  };
}
