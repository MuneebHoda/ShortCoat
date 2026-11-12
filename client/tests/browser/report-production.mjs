// Manual composed regression: actual built worker + actual FastAPI asset/CSP path.
// Run from client after npm run build, with the locked Python workspace on PYTHONPATH.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import {
  cp,
  mkdtemp,
  readFile,
  readdir,
  rm,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "@playwright/test";
import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";

const root = await mkdtemp(join(tmpdir(), "shortcoat-csp-"));
let server;
let browser;
let destination;
let forbiddenRequests = 0;
const logs = [];
const canary = "SYNTHETIC_PDF_PRIVACY_SENTINEL";
const detectsLeak = (values) => values.some((value) => value.includes(canary));
assert.equal(
  detectsLeak(["safe", canary]),
  true,
  "Leak detector positive control",
);
try {
  // A reachable, CORS-enabled loopback target avoids false positives from DNS,
  // mixed-content or CORS failures when verifying CSP's network restrictions.
  destination = createServer((_request, response) => {
    forbiddenRequests++;
    response.writeHead(200, {
      "Content-Type": "text/javascript",
      "Access-Control-Allow-Origin": "*",
    });
    response.end("export default 1;");
  });
  await new Promise((resolve) => destination.listen(0, "127.0.0.1", resolve));
  const target = `http://127.0.0.1:${destination.address().port}`;
  assert.equal(
    (await fetch(target)).status,
    200,
    "Destination positive control",
  );
  forbiddenRequests = 0;
  await cp("dist", root, { recursive: true });
  const worker = (await readdir(join(root, "assets"))).find((name) =>
    /^pdf\.worker-[\w-]+\.js$/.test(name),
  );
  assert.ok(worker, "Production PDF worker must exist");
  const probe = `
    self.onmessage = async () => {
      let wasm = false, evalBlocked = false, externalBlocked = false, externalScriptBlocked = false;
      try { await WebAssembly.instantiate(new Uint8Array([0,97,115,109,1,0,0,0])); wasm = true; } catch {}
      try { new Function("return 1")(); } catch { evalBlocked = true; }
      try { await fetch("${target}/"); } catch { externalBlocked = true; }
      try { await import("${target}/script.js"); } catch { externalScriptBlocked = true; }
      self.postMessage({wasm, evalBlocked, externalBlocked, externalScriptBlocked});
    };
  `;
  await writeFile(join(root, "assets/pdf.worker-CSPProbe.js"), probe);
  await writeFile(join(root, "assets/ordinary-CSPProbe.js"), probe);
  server = spawn(
    process.env.PYTHON ?? "python3.12",
    ["tests/browser/report-production-server.py", root, "18730"],
    { stdio: ["ignore", "pipe", "pipe"] },
  );
  server.stdout.on("data", (chunk) => logs.push(String(chunk)));
  server.stderr.on("data", (chunk) => logs.push(String(chunk)));
  const origin = "http://127.0.0.1:18730";
  let ready = false;
  for (let attempt = 0; attempt < 100; attempt++) {
    if (server.exitCode !== null) throw new Error("Synthetic server failed");
    try {
      ready = (await fetch(origin)).ok;
    } catch {}
    if (ready) break;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  assert.ok(ready, "Synthetic server must start");
  browser = await chromium.launch(
    process.env.CHROMIUM_EXECUTABLE
      ? { executablePath: process.env.CHROMIUM_EXECUTABLE }
      : { channel: "chrome" },
  );
  const page = await browser.newPage();
  const requests = [];
  page.on("console", (message) => logs.push(message.text()));
  page.on("pageerror", () => logs.push("page_error"));
  page.on("request", (request) =>
    requests.push(request.url() + (request.postData() ?? "")),
  );
  await page.goto(origin);
  const policy = async (name) => {
    const response = await fetch(`${origin}/assets/${name}`);
    assert.equal(response.status, 200);
    return response.headers.get("content-security-policy");
  };
  const ordinary = await policy("ordinary-CSPProbe.js");
  assert.equal(
    await policy(worker),
    ordinary.replace(
      "script-src 'self';",
      "script-src 'self' 'wasm-unsafe-eval';",
    ),
  );
  async function runWorker(name, data) {
    return page.evaluate(
      ({ name, data }) =>
        new Promise((resolve, reject) => {
          const child = new Worker(`/assets/${name}`, { type: "module" });
          const timer = setTimeout(() => {
            child.terminate();
            reject(new Error("Worker timeout"));
          }, 30000);
          child.onmessage = async (event) => {
            clearTimeout(timer);
            child.terminate();
            resolve(
              event.data.blob
                ? {
                    bytes: Array.from(
                      new Uint8Array(await event.data.blob.arrayBuffer()),
                    ),
                  }
                : event.data,
            );
          };
          child.onerror = () => {
            clearTimeout(timer);
            child.terminate();
            reject(new Error("Worker failed"));
          };
          child.postMessage(data);
        }),
      { name, data },
    );
  }
  assert.deepEqual(await runWorker("ordinary-CSPProbe.js", {}), {
    wasm: false,
    evalBlocked: true,
    externalBlocked: true,
    externalScriptBlocked: true,
  });
  assert.deepEqual(await runWorker("pdf.worker-CSPProbe.js", {}), {
    wasm: true,
    evalBlocked: true,
    externalBlocked: true,
    externalScriptBlocked: true,
  });
  const result = await runWorker(worker, {
    title: "Synthetic practice report",
    status: "Complete",
    filename: "synthetic.pdf",
    sections: [],
    transcript: [
      { id: "turn-1", speaker: "student", typed: true, text: canary },
    ],
  });
  assert.ok(result.bytes?.length > 0, "Real renderer must return a PDF");
  const task = getDocument({
    data: Uint8Array.from(result.bytes),
    useSystemFonts: false,
  });
  try {
    const pdf = await task.promise;
    let found = false;
    for (let i = 1; i <= pdf.numPages; i++) {
      const content = await (await pdf.getPage(i)).getTextContent();
      found ||= content.items.some(
        (item) => "str" in item && item.str.includes(canary),
      );
    }
    assert.equal(found, true, "Synthetic transcript must be in the PDF");
  } finally {
    await task.destroy();
  }
  assert.equal(detectsLeak(logs), false, "Logs must not contain content");
  assert.equal(forbiddenRequests, 0, "CSP must prevent cross-origin requests");
  assert.equal(
    detectsLeak(requests),
    false,
    "Network requests must not contain content",
  );
  assert.equal(
    await page.evaluate(
      (marker) =>
        [localStorage, sessionStorage].some((store) =>
          Object.keys(store).some((key) =>
            (key + store.getItem(key)).includes(marker),
          ),
        ),
      canary,
    ),
    false,
    "Browser storage must not contain content",
  );
  assert.equal(
    await page.evaluate(async () => (await indexedDB.databases()).length),
    0,
    "Isolated browser must not create IndexedDB databases",
  );
  for (const filename of await readdir(root, { recursive: true })) {
    try {
      const bytes = await readFile(join(root, filename));
      assert.equal(
        bytes.includes(Buffer.from(canary)),
        false,
        "No content in build files",
      );
    } catch (error) {
      if (error.code !== "EISDIR") throw error;
    }
  }
  console.log(
    "PASS: built PDF, transcript, scoped WASM, blocked JS eval/external fetch, content-free sinks",
  );
} finally {
  await browser?.close();
  if (destination) {
    await new Promise((resolve) => destination.close(resolve));
  }
  if (server && server.exitCode === null) {
    const stopped = new Promise((resolve) => server.once("exit", resolve));
    server.kill("SIGTERM");
    await stopped;
  }
  await rm(root, { recursive: true, force: true });
}
