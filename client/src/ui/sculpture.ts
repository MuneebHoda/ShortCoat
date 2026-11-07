import {
  DirectionalLight,
  Group,
  HemisphereLight,
  Mesh,
  MeshPhysicalMaterial,
  PerspectiveCamera,
  PMREMGenerator,
  Scene,
  SphereGeometry,
  TorusGeometry,
  Vector3,
  WebGLRenderer,
} from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import type { VoiceActivity } from "./VoicePresence";

export type SculptureState = {
  active: boolean;
  moving: boolean;
  activity: VoiceActivity;
  accent: number;
};
export type Sculpture = {
  update: (state: SculptureState) => void;
  orient: (yaw: number, pitch: number) => void;
  point: (x: number, y: number) => void;
  ripple: () => void;
  reset: () => void;
  dispose: () => void;
};

// Only presentation enums and numeric gestures cross this boundary, never content.
export function createSculpture(
  canvas: HTMLCanvasElement,
  onFailure: () => void,
  onReady: () => void = () => {},
): Sculpture {
  const renderer = new WebGLRenderer({
    canvas,
    alpha: true,
    antialias: true,
    powerPreference: "low-power",
  });
  renderer.debug.onShaderError = () => {
    throw new Error("Sculpture shader is unavailable.");
  };
  const resources: (() => void)[] = [
    () => renderer.forceContextLoss(),
    () => renderer.dispose(),
  ];
  const release = () => {
    for (const dispose of resources.splice(0).reverse()) dispose();
  };
  try {
    const scene = new Scene();
    const camera = new PerspectiveCamera(36, 1, 0.1, 20);
    camera.position.set(0, 0, 5.6);
    const group = new Group();
    group.rotation.set(-0.15, -0.25, -0.16);
    scene.add(group);
    const environment = new RoomEnvironment();
    resources.push(() => environment.dispose());
    const generator = new PMREMGenerator(renderer);
    resources.push(() => generator.dispose());
    const target = generator.fromScene(environment, 0.04);
    resources.push(() => target.dispose());
    scene.environment = target.texture;

    scene.add(new HemisphereLight(0xe3f5ff, 0x123688, 1.4));
    const light = new DirectionalLight(0xe4f8ff, 2.5);
    light.position.set(-3, 4, 5);
    scene.add(light);
    const edge = new DirectionalLight(0x78b9ff, 4);
    edge.position.set(3, 1, -2);
    scene.add(edge);

    const geometry = new SphereGeometry(1, 64, 40);
    resources.push(() => geometry.dispose());
    const positions = geometry.attributes.position;
    const vector = new Vector3();
    for (let index = 0; index < positions.count; index++) {
      vector.fromBufferAttribute(positions, index);
      const shape =
        1 +
        0.07 *
          Math.sin(vector.y * 4 + vector.x * 2) *
          Math.cos(vector.z * 3 - vector.y);
      vector.multiplyScalar(shape);
      positions.setXYZ(index, vector.x, vector.y * 1.04, vector.z * 0.94);
    }
    geometry.computeVertexNormals();
    const material = new MeshPhysicalMaterial({
      color: 0x245ee9,
      metalness: 0.55,
      roughness: 0.23,
      clearcoat: 1,
      clearcoatRoughness: 0.16,
      envMapIntensity: 1.05,
    });
    resources.push(() => material.dispose());
    const time = { value: 0 };
    const pulse = { value: 0 };
    material.onBeforeCompile = (shader) => {
      shader.uniforms.sculptureTime = time;
      shader.uniforms.sculpturePulse = pulse;
      shader.vertexShader =
        `uniform float sculptureTime; uniform float sculpturePulse;\n${shader.vertexShader}`.replace(
          "#include <begin_vertex>",
          `#include <begin_vertex>
        float wave = sin(position.y * 5.0 + sculptureTime * 1.2) * cos(position.x * 4.0 - sculptureTime * 0.7);
        float ripple = sin(position.y * 11.0 - sculptureTime * 8.0) * sculpturePulse;
        transformed += normal * (wave * 0.025 + ripple * 0.065);`,
        );
    };
    group.add(new Mesh(geometry, material));
    const ribbonGeometry = new TorusGeometry(1.27, 0.07, 10, 120);
    resources.push(() => ribbonGeometry.dispose());
    const ribbonMaterial = new MeshPhysicalMaterial({
      color: 0x9bd5ff,
      metalness: 0.8,
      roughness: 0.2,
      clearcoat: 1,
      envMapIntensity: 1.4,
    });
    resources.push(() => ribbonMaterial.dispose());
    const ribbon = new Mesh(ribbonGeometry, ribbonMaterial);
    ribbon.rotation.set(1.14, -0.4, -0.55);
    ribbon.scale.set(1, 0.91, 0.4);
    group.add(ribbon);
    const secondRibbon = new Mesh(ribbonGeometry, ribbonMaterial);
    secondRibbon.rotation.set(0.8, 0.8, 0.75);
    secondRibbon.scale.set(1.03, 0.89, 0.24);
    group.add(secondRibbon);

    let state: SculptureState = {
      active: false,
      moving: false,
      activity: "idle",
      accent: 0,
    };
    let disposed = false;
    let frame = 0;
    let last = 0;
    let yaw = 0;
    let pitch = 0;
    let hoverX = 0;
    let hoverY = 0;
    let transient = 0;
    const mobile = window.matchMedia?.("(max-width: 720px), (pointer: coarse)");
    const narrow = () => mobile?.matches ?? false;
    let painted = false;

    function resize() {
      if (disposed) return;
      const { width, height } = canvas.getBoundingClientRect();
      if (!width || !height) return;
      renderer.setPixelRatio(
        Math.min(window.devicePixelRatio || 1, narrow() ? 1.25 : 1.5),
      );
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      request();
    }
    function resized() {
      try {
        resize();
      } catch {
        fail();
      }
    }
    function request() {
      if (!disposed && state.active && !frame)
        frame = requestAnimationFrame(render);
    }
    function render(now: number) {
      frame = 0;
      if (disposed || !state.active) return;
      const interval = 1000 / (narrow() ? 30 : 60);
      if (last && now - last < interval - 1) {
        request();
        return;
      }
      const dt = last ? Math.min((now - last) / 1000, 0.05) : 0;
      last = now;
      time.value += dt;
      transient = Math.max(0, transient - dt);
      pulse.value = Math.max(0, pulse.value - dt * 0.85);
      const energy =
        state.activity === "speaking"
          ? 1
          : state.activity === "listening"
            ? 0.35
            : 0.16;
      const breath = state.moving
        ? Math.sin(time.value * (state.activity === "speaking" ? 2.4 : 0.7)) *
          0.014 *
          (1 + energy)
        : 0;
      group.scale.setScalar(1 + breath);
      group.rotation.set(
        -0.15 + pitch + hoverY * 0.08,
        -0.25 + yaw + hoverX * 0.12,
        -0.16 + (state.moving ? Math.sin(time.value * 0.24) * 0.04 : 0),
      );
      group.position.y = state.moving ? Math.sin(time.value * 0.65) * 0.035 : 0;
      try {
        renderer.render(scene, camera);
        if (!painted) {
          painted = true;
          onReady();
        }
      } catch {
        fail();
        return;
      }
      if (state.moving || transient > 0 || pulse.value > 0) request();
    }
    function stop() {
      cancelAnimationFrame(frame);
      frame = 0;
      last = 0;
      transient = 0;
      pulse.value = 0;
    }
    function dispose() {
      if (disposed) return;
      disposed = true;
      release();
    }
    function fail() {
      dispose();
      onFailure();
    }
    function lost(event: Event) {
      event.preventDefault();
      fail();
    }
    resources.push(stop);
    canvas.addEventListener("webglcontextlost", lost);
    resources.push(() => canvas.removeEventListener("webglcontextlost", lost));
    const observer =
      typeof ResizeObserver === "function"
        ? new ResizeObserver(resized)
        : undefined;
    resources.push(() => observer?.disconnect());
    observer?.observe(canvas);
    window.addEventListener("resize", resized);
    resources.push(() => window.removeEventListener("resize", resized));
    resize();

    return {
      update(next) {
        if (disposed) return;
        if (next.accent !== state.accent && next.active) {
          pulse.value = 0.35;
          transient = 0.5;
        }
        state = next;
        material.color.setHex(
          [0x245ee9, 0x2867e8, 0x365ddd, 0x1f58d8][
            Math.max(0, Math.min(Math.round(next.accent), 3))
          ],
        );
        if (!next.active) stop();
        else request();
      },
      orient(nextYaw, nextPitch) {
        yaw = nextYaw;
        pitch = Math.max(-0.6, Math.min(0.6, nextPitch));
        request();
      },
      point(x, y) {
        hoverX = x;
        hoverY = y;
        request();
      },
      ripple() {
        if (state.active) {
          pulse.value = 1;
          transient = 1.2;
          request();
        }
      },
      reset() {
        yaw = 0;
        pitch = 0;
        hoverX = 0;
        hoverY = 0;
        pulse.value = 0;
        transient = 0;
        request();
      },
      dispose,
    };
  } catch {
    release();
    throw new Error("Sculpture rendering is unavailable.");
  }
}
