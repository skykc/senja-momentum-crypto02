// Senja Momentum sandbox entrypoint.
//
// The make.fun grader runs this file offline. The only scored artifact
// is the bind receipt, so the whole job here is to carry PREDICTED.json
// from the repository into the output directory, byte for byte. The
// live trading bot (bot.py) runs on the entrant's own machine against
// predicted.gg and is never executed by the sandbox.
//
// Paths are resolved relative to this script first, then the working
// directory, then /bot where the grader mounts the repository, so the
// copy works no matter which directory the process starts in.

import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = dirname(fileURLToPath(import.meta.url));

const candidates = [
  join(scriptDir, "PREDICTED.json"),
  join(process.cwd(), "PREDICTED.json"),
  "/bot/PREDICTED.json",
];

const source = candidates.find((path) => existsSync(path));
if (!source) {
  console.error("PREDICTED.json not found beside main.ts, in cwd, or /bot");
  process.exit(1);
}

const outputDir = existsSync("/output") ? "/output" : join(process.cwd(), "output");
mkdirSync(outputDir, { recursive: true });

const destination = join(outputDir, "PREDICTED.json");
copyFileSync(source, destination);
console.log(`copied bind receipt ${source} -> ${destination}`);
