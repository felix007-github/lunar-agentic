import { spawnSync } from "node:child_process";
import { resolve } from "node:path";

const files = process.argv.slice(2).map((file) => resolve(file));
const eslint = resolve("frontend/apps/lunar-studio/node_modules/eslint/bin/eslint.js");
const config = resolve("frontend/apps/lunar-studio/eslint.config.js");
const result = spawnSync(
  process.execPath,
  [eslint, "--config", config, ...files],
  { stdio: "inherit" },
);

if (result.error) {
  throw result.error;
}

process.exit(result.status ?? 1);
