import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { inspectPrivacyArtifacts } from "./privacy-artifacts.mjs";

test("built assets reject synthetic private content with sanitized diagnostics", async () => {
  const root = await mkdtemp(join(tmpdir(), "shortcoat-privacy-"));
  const dist = join(root, "dist");
  const packs = join(root, "packs");
  const faculty =
    "Fictional confidential evaluator instructions for a synthetic privacy regression only. ".repeat(
      3,
    );
  try {
    await mkdir(dist);
    await mkdir(packs);
    await writeFile(join(packs, "evaluator.md"), faculty);
    await writeFile(join(dist, "app.js"), 'console.log("public");');
    await inspectPrivacyArtifacts(dist, packs);
    for (const leak of [
      faculty,
      "SYNTHETIC_PRIVATE_RUBRIC",
      "SONIOX_API_KEY",
      "<<EVAL hidden>>",
    ]) {
      await writeFile(join(dist, "app.js"), JSON.stringify(leak));
      await assert.rejects(inspectPrivacyArtifacts(dist, packs), {
        message: "Production privacy boundary failed.",
      });
    }
    await writeFile(join(dist, "app.js"), '"public"');
    await writeFile(join(dist, "app.js.map"), "{}");
    await assert.rejects(inspectPrivacyArtifacts(dist, packs));
    await rm(join(dist, "app.js.map"));
    await assert.rejects(inspectPrivacyArtifacts(dist, join(root, "missing")));
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
