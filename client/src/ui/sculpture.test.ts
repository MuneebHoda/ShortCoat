import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BufferGeometry, Material, type Scene, type Group } from "three";
import { createSculpture } from "./sculpture";

const gpu = vi.hoisted(() => ({
  debug: { onShaderError: undefined as undefined | (() => void) },
  render: vi.fn(),
  dispose: vi.fn(),
  forceContextLoss: vi.fn(),
  setSize: vi.fn(),
  setPixelRatio: vi.fn(),
  environment: vi.fn(),
  targetDispose: vi.fn(),
  generatorDispose: vi.fn(),
}));
vi.mock("three", async (original) => {
  const real = await original<typeof import("three")>();
  return {
    ...real,
    WebGLRenderer: class {
      debug = gpu.debug;
      render = gpu.render;
      dispose = gpu.dispose;
      forceContextLoss = gpu.forceContextLoss;
      setSize = gpu.setSize;
      setPixelRatio = gpu.setPixelRatio;
    },
    PMREMGenerator: class {
      fromScene = gpu.environment;
      dispose = gpu.generatorDispose;
    },
  };
});
let frames: Map<number, FrameRequestCallback>;
let nextId: number;
let now: number;
let observer: ResizeObserverCallback;
const disconnect = vi.fn();
let canvas: HTMLCanvasElement;

beforeEach(() => {
  vi.resetAllMocks();
  frames = new Map();
  nextId = 0;
  now = 100;
  gpu.environment.mockReturnValue({
    texture: null,
    dispose: gpu.targetDispose,
  });
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.set(++nextId, callback);
    return nextId;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: ResizeObserverCallback) {
        observer = callback;
      }
      observe() {}
      disconnect = disconnect;
    },
  );
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({ matches: false })),
  );
  canvas = document.createElement("canvas");
  vi.spyOn(canvas, "getBoundingClientRect").mockReturnValue({
    width: 320,
    height: 280,
  } as DOMRect);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
function tick(milliseconds = 17) {
  now += milliseconds;
  const callbacks = [...frames.values()];
  frames.clear();
  for (const callback of callbacks) callback(now);
}
const active = {
  active: true,
  moving: true,
  activity: "idle",
  accent: 0,
} as const;

describe("procedural sculpture renderer", () => {
  it("renders bounded original geometry, rotates/resets and caps resolution", () => {
    vi.stubGlobal("devicePixelRatio", 4);
    const sculpture = createSculpture(canvas, vi.fn());
    expect(gpu.setPixelRatio).toHaveBeenCalledWith(1.5);
    sculpture.update(active);
    tick();
    const scene = gpu.render.mock.calls[0][0] as Scene;
    const group = scene.children[0] as Group;
    expect(group.children).toHaveLength(3);
    expect(group.children.every((child) => child.type === "Mesh")).toBe(true);
    sculpture.orient(Math.PI / 2, 99);
    tick();
    expect(group.rotation.y).toBeCloseTo(Math.PI / 2 - 0.25);
    expect(group.rotation.x).toBeCloseTo(0.45);
    sculpture.reset();
    tick();
    expect(group.rotation.y).toBeCloseTo(-0.25);
    sculpture.dispose();
  });
  it("keeps a single scheduled frame, stops when unavailable and disposes all resources once", () => {
    const geometries = vi.spyOn(BufferGeometry.prototype, "dispose");
    const materials = vi.spyOn(Material.prototype, "dispose");
    const remove = vi.spyOn(canvas, "removeEventListener");
    const sculpture = createSculpture(canvas, vi.fn());
    sculpture.update(active);
    sculpture.ripple();
    sculpture.ripple();
    sculpture.point(1, 1);
    expect(frames.size).toBe(1);
    tick();
    const stale = [...frames.values()][0];
    sculpture.update({ ...active, active: false });
    expect(frames.size).toBe(0);
    const count = gpu.render.mock.calls.length;
    stale(500);
    expect(gpu.render).toHaveBeenCalledTimes(count);
    sculpture.update(active);
    tick();
    sculpture.dispose();
    sculpture.dispose();
    observer([], {} as ResizeObserver);
    sculpture.ripple();
    sculpture.update(active);
    expect(frames.size).toBe(0);
    expect(gpu.dispose).toHaveBeenCalledOnce();
    expect(gpu.forceContextLoss).toHaveBeenCalledOnce();
    expect(gpu.targetDispose).toHaveBeenCalledOnce();
    expect(gpu.generatorDispose).toHaveBeenCalledOnce();
    expect(geometries.mock.calls.length).toBeGreaterThanOrEqual(2);
    expect(materials.mock.calls.length).toBeGreaterThanOrEqual(2);
    expect(disconnect).toHaveBeenCalledOnce();
    expect(remove).toHaveBeenCalledWith(
      "webglcontextlost",
      expect.any(Function),
    );
  });
  it("renders still views on demand and bounds a ripple without an endless loop", () => {
    const sculpture = createSculpture(canvas, vi.fn());
    sculpture.update({ ...active, moving: false });
    tick();
    expect(frames.size).toBe(0);
    sculpture.ripple();
    for (let index = 0; index < 100; index++) tick(34);
    expect(frames.size).toBe(0);
    expect(gpu.render.mock.calls.length).toBeLessThan(45);
    sculpture.dispose();
  });
  it("caps mobile rendering at30fps and uses a smaller drawing buffer", () => {
    vi.mocked(window.matchMedia).mockReturnValue({
      matches: true,
    } as MediaQueryList);
    vi.stubGlobal("devicePixelRatio", 3);
    const sculpture = createSculpture(canvas, vi.fn());
    expect(gpu.setPixelRatio).toHaveBeenCalledWith(1.25);
    sculpture.update(active);
    tick(17);
    tick(17);
    expect(gpu.render).toHaveBeenCalledTimes(1);
    tick(17);
    expect(gpu.render).toHaveBeenCalledTimes(2);
    sculpture.dispose();
  });
  it("releases partially initialized GPU resources on initialization failure", () => {
    gpu.environment.mockImplementation(() => {
      throw new Error("synthetic GPU failure");
    });
    expect(() => createSculpture(canvas, vi.fn())).toThrow(
      "Sculpture rendering is unavailable.",
    );
    expect(gpu.dispose).toHaveBeenCalledOnce();
    expect(gpu.forceContextLoss).toHaveBeenCalledOnce();
    expect(gpu.generatorDispose).toHaveBeenCalledOnce();
  });
  it("cleans observers/listeners when the initial resize fails", () => {
    gpu.setSize.mockImplementation(() => {
      throw new Error("synthetic resize failure");
    });
    const remove = vi.spyOn(window, "removeEventListener");
    expect(() => createSculpture(canvas, vi.fn())).toThrow(
      "Sculpture rendering is unavailable.",
    );
    expect(disconnect).toHaveBeenCalledOnce();
    expect(remove).toHaveBeenCalledWith("resize", expect.any(Function));
    expect(gpu.targetDispose).toHaveBeenCalledOnce();
  });
  it("falls back safely after a later resize failure", () => {
    const failed = vi.fn();
    createSculpture(canvas, failed).update(active);
    gpu.setSize.mockImplementation(() => {
      throw new Error("resize");
    });
    observer([], {} as ResizeObserver);
    expect(failed).toHaveBeenCalledOnce();
    expect(frames.size).toBe(0);
    expect(disconnect).toHaveBeenCalledOnce();
  });
  it.each(["lost", "render", "shader"])(
    "falls back once for %s failure with no remaining loop",
    (failure) => {
      const failed = vi.fn();
      const sculpture = createSculpture(canvas, failed);
      sculpture.update(active);
      if (failure === "lost")
        canvas.dispatchEvent(
          new Event("webglcontextlost", { cancelable: true }),
        );
      else {
        gpu.render.mockImplementation(() => {
          if (failure === "shader") gpu.debug.onShaderError!();
          else throw new Error("synthetic GPU failure");
        });
        tick();
      }
      expect(failed).toHaveBeenCalledOnce();
      expect(frames.size).toBe(0);
      sculpture.dispose();
      expect(gpu.dispose).toHaveBeenCalledOnce();
    },
  );
});
