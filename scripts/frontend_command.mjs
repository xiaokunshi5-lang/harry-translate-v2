import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";

const action = process.argv[2];
if (action !== "dev" && action !== "build") {
  console.error("usage: node scripts/frontend_command.mjs <dev|build>");
  process.exit(2);
}

const frontendDir = existsSync("../frontend") ? "../frontend" : "frontend";
const npmCommand = process.platform === "win32" ? "npm.cmd" : "npm";

const result = spawnSync(npmCommand, ["--prefix", frontendDir, "run", action], {
  stdio: "inherit",
  shell: process.platform === "win32",
});
if (result.error) {
  throw result.error;
}
process.exit(result.status ?? 1);
