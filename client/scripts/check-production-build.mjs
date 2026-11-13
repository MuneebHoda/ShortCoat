import { createHash } from "node:crypto";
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
// Camera feedback (#42): the reviewed MediaPipe runtime and model are self-hosted
// build assets with recorded checksums (client/CAMERA.md), and no built file names
// MediaPipe's usage-logging endpoint or any model or script CDN.
const cameraAssets = [
  {
    prefix: "face_landmarker-",
    extension: ".task",
    sha256: "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
  },
  {
    prefix: "vision_wasm_module_internal-",
    extension: ".wasm",
    sha256: "617b8e0248dbd27e9d7ece4218004eae4cefb499196d1bb4fa0e3fef21708756",
  },
  {
    prefix: "vision_wasm_module_internal-",
    extension: ".js",
    sha256: "1f1d6215324a1fe62f6742d49a3db911170987ca18ad8c1b75f1a1c82acf2b44",
  },
];
for (const { prefix, extension, sha256 } of cameraAssets) {
  const matches = files.filter(
    (name) => name.startsWith(prefix) && name.endsWith(extension),
  );
  if (matches.length !== 1)
    throw new Error("Camera feedback assets are missing or duplicated.");
  const actual = createHash("sha256")
    .update(await readFile(new URL(matches[0], assets)))
    .digest("hex");
  if (actual !== sha256)
    throw new Error(
      "Camera feedback asset does not match its reviewed checksum.",
    );
}
if (files.filter((name) => /^camera\.worker-.+\.js$/.test(name)).length !== 1)
  throw new Error("Camera analysis worker is missing or duplicated.");
const forbiddenHosts = [
  "odml.pa.googleapis.com",
  "storage.googleapis.com",
  "cdn.jsdelivr.net",
  "unpkg.com",
  "tfhub.dev",
  "www.kaggle.com",
];
for (const name of files) {
  const content = await readFile(new URL(name, assets), "latin1");
  if (forbiddenHosts.some((host) => content.includes(host)))
    throw new Error(
      "A built asset names a third-party model or telemetry host.",
    );
}
console.log(
  "Production build excludes development and synthetic media fixtures.",
);
console.log(
  "Camera feedback assets match their reviewed checksums and name no third-party host.",
);
