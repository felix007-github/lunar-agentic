import { spawnSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const isCi = process.env.CI && !/^(0|false)$/i.test(process.env.CI);

if (isCi || process.env.NODE_ENV === "production") {
  console.log("Skipping local Git hooks in CI/production.");
  process.exit(0);
}

const git = spawnSync("git", ["rev-parse", "--show-toplevel"], {
  cwd: root,
  encoding: "utf8",
});
if (git.status !== 0) {
  console.log("Skipping Git hooks: this source tree has no Git checkout.");
  process.exit(0);
}
if (realpathSync(git.stdout.trim()).toLowerCase() !== realpathSync(root).toLowerCase()) {
  throw new Error("Refusing to install hooks into a parent repository.");
}

for (const args of [
  ["sync", "--locked", "--only-group", "dev"],
  ["run", "--locked", "--no-sync", "pre-commit", "install", "--install-hooks"],
]) {
  const result = spawnSync("uv", args, { cwd: root, stdio: "inherit" });
  if (result.error) {
    console.error("Git hook setup requires uv. Install uv, then rerun the project installation.");
    throw result.error;
  }
  if (result.status !== 0) process.exit(result.status ?? 1);
}
