import { readdir, readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { inspectPrivacyArtifacts } from "./privacy-artifacts.mjs";

await inspectPrivacyArtifacts(
  fileURLToPath(new URL("../dist/", import.meta.url)),
  fileURLToPath(new URL("../../instruction-sets/", import.meta.url)),
);

const assets = new URL("../dist/assets/", import.meta.url);
const files = await readdir(assets);
if (files.some((name) => name.endsWith(".ttf"))) {
  throw new Error(
    "PDF fonts must be bundled; the production server rejects TTF assets.",
  );
}
const scripts = files.filter((name) => name.endsWith(".js"));
if (scripts.length === 0) {
  throw new Error("Production build has no JavaScript assets.");
}
for (const name of scripts) {
  const content = await readFile(new URL(name, assets), "utf8");
  if (
    content.includes("Matchwise Development Preview") ||
    content.includes("SHORTCOAT_CONFIGURATION_PREVIEW_FIXTURE")
  ) {
    throw new Error(
      "Development configuration fixture reached the production build.",
    );
  }
  if (content.includes("SHORTCOAT_MEDIA_BROWSER_FIXTURE")) {
    throw new Error(
      "Synthetic media browser fixture reached the production build.",
    );
  }
  if (
    content.includes("SHORTCOAT_INTERVIEW_BROWSER_FIXTURE") ||
    content.includes("SHORTCOAT_REPORT_BROWSER_FIXTURE") ||
    content.includes("SHORTCOAT_ADMIN_SYNTHETIC_PREVIEW") ||
    content.includes("synthetic-v1+1234abcd") ||
    content.includes("SHORTCOAT_SETUP_DEVELOPMENT_DEMO") ||
    content.includes("SHORTCOAT_E2E_JOURNEY_FIXTURE") ||
    content.includes("synthetic-room.invalid") ||
    content.includes("synthetic-unusable-token")
  ) {
    throw new Error(
      "Synthetic interview fixtures reached the production build.",
    );
  }
}
console.log(
  "Production build excludes development and synthetic media fixtures.",
);
