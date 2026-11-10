import type { Page } from "@playwright/test";

// GPU-less CI runners render WebGL in software, so an animated sculpture slows
// every unrelated step and fake-clock tests would replay hundreds of frames.
// Tests that do not assert 3D rendering exercise the supported SVG capability
// path instead; fluid.spec.ts tests real graphics. Motion remains enabled, so
// sample timers, controls and motion preferences stay unchanged.
export async function useStaticGraphics(page: Page) {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (
      this: HTMLCanvasElement,
      ...args
    ) {
      if (args[0] === "webgl" || args[0] === "webgl2") return null;
      return original.apply(this, args);
    } as typeof original;
  });
}
