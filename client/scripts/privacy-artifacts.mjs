import { lstat, readdir, readFile } from "node:fs/promises";
import { join } from "node:path";

// Never include matched text or filenames in errors: both can contain content.
const rejected = () => new Error("Production privacy boundary failed.");
const privateMarkers = [
  "SYNTHETIC_PRIVATE_",
  "SYNTHETIC_REPORT_PRIVATE",
  "SYNTHETIC_STUDENT_EVALUATOR_CANARY",
  "BOSTON_HEALTH_AI_API_KEY",
  "SONIOX_API_KEY",
  "ANTHROPIC_API_KEY",
  "LIVEKIT_API_SECRET",
  "AGENT_SHARED_SECRET",
  "EMAIL_HASH_SECRET",
  "PILOT_CODE_SECRET",
  "SESSION_SECRET",
  "<<EVAL",
];

async function files(root) {
  const result = [];
  for (const name of await readdir(root)) {
    const path = join(root, name);
    const stat = await lstat(path);
    if (stat.isSymbolicLink()) throw rejected();
    if (stat.isDirectory()) result.push(...(await files(path)));
    else if (stat.isFile()) result.push(path);
  }
  return result;
}

function normalize(text) {
  return text
    .replace(/\\u([\da-f]{4})/gi, (_, hex) =>
      String.fromCharCode(parseInt(hex, 16)),
    )
    .replace(/\\[nrt]/g, " ")
    .replace(/\\(["'\\])/g, "$1")
    .replace(/\s+/g, " ");
}

export async function inspectPrivacyArtifacts(dist, instructions) {
  try {
    const sourceFiles = (await files(instructions)).filter(
      (name) =>
        /\.(yaml|yml|md)$/.test(name) &&
        !/(?:^|[/\\])(?:AGENTS|README)\.md$/.test(name),
    );
    if (!sourceFiles.length) throw rejected();
    const fragments = new Set(privateMarkers);
    for (const source of sourceFiles) {
      // Only compare in memory. Do not copy faculty text into reports or fixtures.
      for (const line of (await readFile(source, "utf8")).split(/\r?\n/)) {
        const value = normalize(
          line.replace(/^\s*(?:-\s*)?[\w.-]+:\s*/, "").trim(),
        );
        // Long fragments avoid matching public specialty names and metadata.
        for (let offset = 0; offset + 80 <= value.length; offset += 40)
          fragments.add(value.slice(offset, offset + 80));
      }
    }
    const outputs = await files(dist);
    if (!outputs.some((name) => name.endsWith(".js"))) throw rejected();
    for (const output of outputs) {
      if (/\.(?:map|ya?ml|md|py|env)$/i.test(output)) throw rejected();
      const text = normalize(await readFile(output, "utf8"));
      if ([...fragments].some((fragment) => text.includes(fragment)))
        throw rejected();
    }
  } catch {
    throw rejected();
  }
}
