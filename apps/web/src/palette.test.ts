import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import indexCss from "./index.css?raw";

const TOKENS = ["confirmed", "unknown", "refused", "error", "unasked", "unread"].map((name) => `--cap-${name}`);

// Vitest runs with `css: false`, which may hand back an empty string: read the file itself then.
const css = indexCss || readFileSync(join(__dirname, "index.css"), "utf8");

function block(selector: string): string {
  const start = css.indexOf(`${selector} {`);
  expect(start, `${selector} block`).toBeGreaterThanOrEqual(0);
  return css.slice(start, css.indexOf("\n}", start));
}

/** The page background is a grey written as oklch(L 0 0); anything with colour in it needs a real converter. */
function grey(value: string): number {
  const match = /oklch\(\s*([\d.]+)\s+0\s+0\s*\)/.exec(value);
  expect(match, `--background must be a grey in oklch: ${value}`).not.toBeNull();
  const linear = Number(match![1]) ** 3;
  return linear;
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r = 0, g = 0, b = 0] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

const contrast = (a: number, b: number) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);

describe("the capture analytics colours", () => {
  for (const [theme, selector] of [["light", ":root"], ["dark", ".dark"]] as const) {
    it(`are all defined and read 3 to 1 against the ${theme} page`, () => {
      const text = block(selector);
      const background = /--background:\s*([^;]+);/.exec(text)?.[1] ?? "";
      const page = grey(background);
      const found = TOKENS.map((token) => [token, new RegExp(`${token}:\\s*(#[0-9a-fA-F]{6});`).exec(text)?.[1]] as const);
      expect(found.filter(([, hex]) => hex !== undefined)).toHaveLength(TOKENS.length);
      for (const [token, hex] of found) {
        expect(contrast(luminance(hex!), page), `${token} ${hex}`).toBeGreaterThanOrEqual(3);
      }
    });
  }
});
