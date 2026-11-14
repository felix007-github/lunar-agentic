import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const commands = [
  [process.execPath, ["scripts/install-git-hooks.mjs"]],
  ["uv", ["sync", "--locked", "--project", "services/core-service"]],
  ["uv", ["sync", "--locked", "--project", "services/orchestrator"]],
  ["pnpm", ["--dir", "frontend", "install", "--frozen-lockfile"]],
];

for (const [command, args] of commands) {
  const isWindowsPnpm = process.platform === "win32" && command === "pnpm";
  const result = spawnSync(isWindowsPnpm ? "cmd.exe" : command,
    isWindowsPnpm ? ["/d", "/s", "/c", "pnpm --dir frontend install --frozen-lockfile"] : args, {
    cwd: root,
    stdio: "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}

console.log("Project dependencies and local Git hooks are ready.");
