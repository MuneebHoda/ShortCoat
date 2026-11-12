import { expect, type Locator, type Page } from "@playwright/test";

/*
 * In-repository accessibility checks used by the #47 journey suite, matching
 * the existing browser tests (role/name queries, keyboard operation, live
 * regions and WCAG contrast arithmetic). No accessibility engine dependency is
 * added. These checks catch regressions only; they do not replace manual
 * assistive-technology and device QA, which remains with #49.
 */

const roles = [
  "button",
  "link",
  "textbox",
  "combobox",
  "checkbox",
  "radio",
] as const;

/** Every visible interactive control exposes a non-empty accessible name. */
export async function expectNamedControls(page: Page) {
  for (const role of roles)
    for (const control of await page.getByRole(role).all())
      if (await control.isVisible())
        await expect(
          control,
          `Visible ${role} must have an accessible name`,
        ).toHaveAccessibleName(/\S/);
}

/**
 * WCAG 2.x contrast of a control's text against its effective background
 * (translucent layers composited up to the first opaque ancestor).
 */
export async function expectReadable(locator: Locator) {
  const ratio = await locator.evaluate((element) => {
    type RGBA = [number, number, number, number];
    const parse = (value: string): RGBA => {
      const parts = (value.match(/[\d.]+/g) ?? []).map(Number);
      return [parts[0] ?? 0, parts[1] ?? 0, parts[2] ?? 0, parts[3] ?? 1];
    };
    const over = (top: RGBA, bottom: number[]) =>
      bottom.map(
        (channel, index) => top[index]! * top[3] + channel * (1 - top[3]),
      );
    const layers: RGBA[] = [];
    for (let node: Element | null = element; node; node = node.parentElement) {
      const color = parse(getComputedStyle(node).backgroundColor);
      if (color[3] > 0) layers.push(color);
      if (color[3] >= 1) break;
    }
    let background = [255, 255, 255];
    for (const layer of layers.reverse()) background = over(layer, background);
    const style = getComputedStyle(element);
    const luminance = (rgb: number[]) =>
      rgb
        .map((channel) => channel / 255)
        .map((channel) =>
          channel <= 0.04045
            ? channel / 12.92
            : ((channel + 0.055) / 1.055) ** 2.4,
        )
        .reduce(
          (sum, channel, index) =>
            sum + channel * [0.2126, 0.7152, 0.0722][index]!,
          0,
        );
    const contrast = (first: number[], second: number[]) => {
      const [low, high] = [luminance(first), luminance(second)].sort(
        (a, b) => a - b,
      );
      return (high! + 0.05) / (low! + 0.05);
    };
    return contrast(over(parse(style.color), background), background);
  });
  expect(ratio, "Text contrast must be at least 4.5:1").toBeGreaterThanOrEqual(
    4.5,
  );
}
