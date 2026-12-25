/// <reference types="node" />
import {readFileSync} from "node:fs";
const css = readFileSync(new URL("./tokens.css", import.meta.url), "utf8");
import {describe, expect, it} from "vitest";

// Parses tokens.css and checks WCAG AA contrast for every pair the UI uses.

function block(selector: string): Record<string, string> {
  const start = css.indexOf(selector + " {");
  const body = css.slice(css.indexOf("{", start) + 1, css.indexOf("}", start));
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})/gi)].map(m => [m[1], m[2]]));
}

const rgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
function luminance(c: number[]) {
  const [r, g, b] = c.map(v => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const contrast = (a: number[], b: number[]) => {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};
// color-mix(in srgb, tone var(--tint)=8%, surface)
const mix = (tone: number[], base: number[], amount: number) =>
  tone.map((v, i) => Math.round(v * amount + base[i] * (1 - amount)));

const rail = block(".on-rail");
const tokens = block("\n:root");
const themes = {dark: block(':root[data-theme="dark"]'), light: block(':root[data-theme="light"]')};

it("text on every project colour meets 4.5:1", () => {
  for (let i = 0; i < 8; i++)
    expect(contrast(rgb(tokens["on-pc"]), rgb(block(`.pc-${i}`).pc)), `pc-${i}`).toBeGreaterThanOrEqual(4.5);
});

describe.each(Object.entries(themes))("%s theme", (_, t) => {
  it.each(["text", "muted", "primary", "critical"])("%s meets 4.5:1 on the frame and its controls", fg => {
    for (const bg of [t.rail, rail.surface]) expect(contrast(rgb(rail[fg]), rgb(bg))).toBeGreaterThanOrEqual(4.5);
  });
  const c = (name: string) => rgb(t[name]);
  it("button text meets 4.5:1", () => {
    for (const action of [t.action, rail.action])
      expect(contrast(rgb(tokens["on-action"]), rgb(action))).toBeGreaterThanOrEqual(4.5);
  });
  it("defines every token", () => {
    for (const name of [
      "bg",
      "sunk",
      "surface",
      "surface-2",
      "border",
      "input-border",
      "text",
      "muted",
      "primary",
      "on-primary",
      "success",
      "warning",
      "critical",
      "neutral",
      "info",
    ])
      expect(t[name], name).toMatch(/^#/);
  });
  it.each([
    ["text", "bg"],
    ["text", "surface"],
    ["text", "surface-2"],
    ["muted", "bg"],
    ["text", "sunk"],
    ["muted", "sunk"],
    ["critical", "sunk"],
    ["warning", "surface"],
    ["muted", "surface"],
    ["primary", "bg"],
    ["primary", "surface"],
    ["on-primary", "primary"],
    ["critical", "bg"],
    ["critical", "surface"],
  ])("%s on %s meets 4.5:1", (fg, bg) => {
    expect(contrast(c(fg), c(bg))).toBeGreaterThanOrEqual(4.5);
  });
  it.each(["success", "warning", "critical", "neutral", "info"])("%s badge text on its tint meets 4.5:1", tone => {
    expect(contrast(c(tone), mix(c(tone), c("surface"), 0.08))).toBeGreaterThanOrEqual(4.5);
  });
  it("input borders meet 3:1 against surfaces", () => {
    expect(contrast(c("input-border"), c("surface"))).toBeGreaterThanOrEqual(3);
    expect(contrast(c("input-border"), c("bg"))).toBeGreaterThanOrEqual(3);
  });
});

it("light media-query block matches the explicit light theme", () => {
  const media = css.slice(css.indexOf("@media (prefers-color-scheme: light)"));
  const auto = Object.fromEntries(
    [...media.slice(0, media.indexOf("}\n}")).matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})/gi)].map(m => [m[1], m[2]]),
  );
  expect(auto).toEqual(themes.light);
});
