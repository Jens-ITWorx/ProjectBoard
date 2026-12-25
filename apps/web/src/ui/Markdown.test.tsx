// @vitest-environment jsdom
import {describe, expect, it} from "vitest";
import {render} from "@testing-library/react";
import {inlineTokens, Markdown, MAX_INLINE_LENGTH, MAX_QUOTE_DEPTH, type InlineToken} from "./Markdown";

const html = (text: string) => render(<Markdown text={text} />).container.firstElementChild!.innerHTML;

describe("Markdown", () => {
  it("renders headings, lists, quotes and code", () => {
    expect(html("# Scope\n- Home\n- About\n\n1. First\n2. Second")).toBe(
      "<h3>Scope</h3><ul><li>Home</li><li>About</li></ul><ol><li>First</li><li>Second</li></ol>",
    );
    expect(html("> Note\n\n```\nnpm ci\n```")).toBe(
      "<blockquote><p>Note</p></blockquote><pre><code>npm ci</code></pre>",
    );
  });
  it("renders inline styles and keeps line breaks in a paragraph", () =>
    expect(html("Go **live** with *care*\nand `npm ci`")).toBe(
      "<p>Go <strong>live</strong> with <em>care</em><br>and <code>npm ci</code></p>",
    ));
  it("only links to http(s) and mailto", () => {
    expect(html("[docs](https://example.com/a) and https://example.org.")).toBe(
      '<p><a href="https://example.com/a" target="_blank" rel="noopener noreferrer">docs</a> and <a href="https://example.org" target="_blank" rel="noopener noreferrer">https://example.org</a>.</p>',
    );
    expect(html("[click](javascript:alert(1))")).not.toContain("href");
  });
  it("never turns text into HTML", () => {
    const out = html('<img src=x onerror="alert(1)"> <script>x</script>');
    expect(out).not.toContain("<img");
    expect(out).toContain("&lt;img");
  });
});

// The previous regular expression, kept as the reference for which tokens the scanner must find.
const REFERENCE =
  /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(\[[^\]]+\]\([^)\s]+\))|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?])/;
const KINDS = ["code", "strong", "em", "link", "url"] as const;
function referenceTokens(text: string): InlineToken[] {
  const out: InlineToken[] = [];
  let rest = text;
  while (rest) {
    const m = REFERENCE.exec(rest);
    if (!m) {
      out.push({kind: "text", raw: rest});
      break;
    }
    if (m.index) out.push({kind: "text", raw: rest.slice(0, m.index)});
    out.push({kind: KINDS[m.slice(1).findIndex(Boolean)], raw: m[0]});
    rest = rest.slice(m.index + m[0].length);
  }
  return out;
}

const elapsed = (run: () => void) => {
  const start = performance.now();
  run();
  return performance.now() - start;
};

describe("Markdown with hostile input", () => {
  it("finds the same inline tokens as the old regular expression", () => {
    const pieces = ["[", "]", "(", ")", "`", "*", "**", " ", "a", "b", ".", "http://", "https://", "x.y", "mailto:a"];
    let seed = 1;
    const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
    for (let n = 0; n < 5000; n++) {
      let text = "";
      const length = 1 + Math.floor(random() * 14);
      for (let k = 0; k < length; k++) text += pieces[Math.floor(random() * pieces.length)];
      expect(inlineTokens(text), JSON.stringify(text)).toEqual(referenceTokens(text));
    }
  });

  it.each([
    ["[", 50_000],
    ["[](", 20_000],
    ["[a](", 20_000],
    ["**", 25_000],
    ["*a", 25_000],
    ["`", 50_000],
    ["http://.", 10_000],
    ["[a]", 20_000],
    ["http://(", 10_000],
    ["> ", 10_000],
  ])("renders %j repeated %i times quickly", (piece, times) => {
    const text = piece.repeat(times);
    expect(elapsed(() => inlineTokens(text.slice(0, MAX_INLINE_LENGTH)))).toBeLessThan(100);
    expect(elapsed(() => html(text))).toBeLessThan(500);
  });

  it("scans long lines in linear time and shows longer lines as plain text", () => {
    const line = "[".repeat(MAX_INLINE_LENGTH);
    expect(elapsed(() => inlineTokens(line))).toBeLessThan(100);
    expect(inlineTokens("**bold** ".repeat(MAX_INLINE_LENGTH))).toEqual([
      {kind: "text", raw: "**bold** ".repeat(MAX_INLINE_LENGTH)},
    ]);
  });

  it("reads a heading marker in linear time, whatever follows it", () => {
    const line = "# " + " ".repeat(20_000) + "\u2028x\u2028y";
    // The old pattern took over a second for one such description.
    expect(elapsed(() => html(line))).toBeLessThan(100);
    expect(elapsed(() => html(Array(20).fill(line).join("\n")))).toBeLessThan(500);
    expect(html("#   Spaced  \n#\n#none\n#### four")).toBe("<h3>Spaced  </h3><p>#<br>#none<br>#### four</p>");
  });

  it("limits how deeply quotes nest", () => {
    const text = ">".repeat(50_000) + " deep";
    let out = "";
    expect(elapsed(() => (out = html(text)))).toBeLessThan(500);
    expect(out.match(/<blockquote>/g)).toHaveLength(MAX_QUOTE_DEPTH);
    expect(html("> > nested")).toBe("<blockquote><blockquote><p>nested</p></blockquote></blockquote>");
  });
});
