import {Fragment, useMemo, type ReactNode} from "react";

/**
 * A small, safe Markdown subset for task descriptions. It builds React elements and never
 * injects HTML, so text from people, agents or imports cannot run script or change the page.
 * Supported: paragraphs, # to ### headings, - / * and 1. lists, > quotes, ``` code blocks,
 * `code`, **bold**, *italic* and links to http(s) or mailto addresses.
 *
 * Descriptions are untrusted, so parsing is linear in the input: the inline scanner never
 * backtracks, very long lines are shown as plain text and quotes nest only a few levels deep.
 */
export function Markdown({text, className}: {text: string; className?: string}) {
  const content = useMemo(() => blocks(text, 0), [text]);
  return <div className={className ? `markdown ${className}` : "markdown"}>{content}</div>;
}

/** Lines longer than this are rendered as plain text instead of being scanned for inline styles. */
export const MAX_INLINE_LENGTH = 20_000;
/** Deeper `>` quotes are shown as plain text instead of nesting further. */
export const MAX_QUOTE_DEPTH = 8;

function blocks(text: string, depth: number): ReactNode[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const out: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    if (line.startsWith("```")) {
      const code: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) code.push(lines[i++]);
      i++;
      out.push(
        <pre key={out.length}>
          <code>{code.join("\n")}</code>
        </pre>,
      );
      continue;
    }
    // Only the marker is matched; the text after it is cut off. A pattern for the whole line backtracks quadratically
    // on "# ", many spaces and a line separator.
    const heading = /^#{1,3}(?=\s)/.exec(line);
    if (heading) {
      // Headings sit below the drawer title (h2), so they start at h3.
      const Tag = (["h3", "h4", "h5"] as const)[heading[0].length - 1];
      out.push(<Tag key={out.length}>{inline(line.slice(heading[0].length).trimStart())}</Tag>);
      i++;
      continue;
    }
    const list = /^\s*([-*]|\d+[.)])\s+/;
    if (list.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const items: string[] = [];
      while (i < lines.length && list.test(lines[i]) && /^\s*\d/.test(lines[i]) === ordered)
        items.push(lines[i++].replace(list, ""));
      const Tag = ordered ? "ol" : "ul";
      out.push(
        <Tag key={out.length}>
          {items.map((item, n) => (
            <li key={n}>{inline(item)}</li>
          ))}
        </Tag>,
      );
      continue;
    }
    if (line.startsWith(">")) {
      const quote: string[] = [];
      while (i < lines.length && lines[i].startsWith(">")) quote.push(lines[i++]);
      out.push(
        depth < MAX_QUOTE_DEPTH ? (
          <blockquote key={out.length}>
            {blocks(quote.map(q => q.replace(/^>\s?/, "")).join("\n"), depth + 1)}
          </blockquote>
        ) : (
          paragraph(quote, out.length)
        ),
      );
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(```|#{1,3}\s|>|\s*([-*]|\d+[.)])\s)/.test(lines[i]))
      para.push(lines[i++]);
    out.push(paragraph(para, out.length));
  }
  return out;
}

function paragraph(lines: string[], key: number): ReactNode {
  return (
    <p key={key}>
      {lines.map((p, n) => (
        <Fragment key={n}>
          {n > 0 && <br />}
          {inline(p)}
        </Fragment>
      ))}
    </p>
  );
}

export function safeHref(href: string): string | null {
  return /^(https?:\/\/|mailto:)/i.test(href) ? href : null;
}

export type InlineToken = {kind: "text" | "code" | "strong" | "em" | "link" | "url"; raw: string};

const SPACE = /\s/;
const URL_STOP = /[\s<>()]/;
const URL_TRAILING = /[.,;:!?]/;

/**
 * Returns a lookup for the next index at or after a position whose character passes `test`
 * (-1: none). Lookups must not move backwards; each part of the text is then examined at most
 * once, which keeps scanning linear.
 */
function nextWhere(text: string, test: (ch: string) => boolean) {
  let from = 0;
  let found = -2; // not searched yet
  return (i: number) => {
    if (found === -2 || i < from || (found !== -1 && i > found)) {
      from = i;
      found = -1;
      for (let k = i; k < text.length; k++)
        if (test(text[k])) {
          found = k;
          break;
        }
    }
    return found;
  };
}

/**
 * Splits one line into inline tokens. It matches the same tokens, with the same leftmost-first
 * priority, as the regular expression
 * (`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(\[[^\]]+\]\([^)\s]+\))|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?])
 * but in linear time: that expression takes quadratic time on input such as many "[".
 */
export function inlineTokens(text: string): InlineToken[] {
  const out: InlineToken[] = [];
  if (text.length > MAX_INLINE_LENGTH) return [{kind: "text", raw: text}];
  const nextTick = nextWhere(text, ch => ch === "`");
  const nextStar = nextWhere(text, ch => ch === "*");
  const nextClose = nextWhere(text, ch => ch === "]");
  const nextHrefEnd = nextWhere(text, ch => ch === ")" || SPACE.test(ch));
  // Several URL starts can share one run of URL characters; remember where it ends.
  let runFrom = -1;
  let runEnd = -1;
  let plain = 0;
  let i = 0;
  const push = (kind: InlineToken["kind"], end: number) => {
    if (i > plain) out.push({kind: "text", raw: text.slice(plain, i)});
    out.push({kind, raw: text.slice(i, end)});
    i = plain = end;
  };
  while (i < text.length) {
    const ch = text[i];
    if (ch === "`") {
      const close = nextTick(i + 1);
      if (close > i + 1) {
        push("code", close + 1);
        continue;
      }
    } else if (ch === "*") {
      if (text[i + 1] === "*") {
        const close = nextStar(i + 2);
        if (close > i + 2 && text[close + 1] === "*") {
          push("strong", close + 2);
          continue;
        }
      } else if (i + 1 < text.length && !SPACE.test(text[i + 1])) {
        const close = nextStar(i + 2);
        if (close !== -1) {
          push("em", close + 1);
          continue;
        }
      }
    } else if (ch === "[") {
      const close = nextClose(i + 1);
      if (close > i + 1 && text[close + 1] === "(") {
        const end = nextHrefEnd(close + 2);
        const linkEnd = end > close + 2 && text[end] === ")" ? end + 1 : -1;
        if (linkEnd !== -1) {
          push("link", linkEnd);
          continue;
        }
      }
    } else if (ch === "h" && text.startsWith("http", i)) {
      const scheme = text[i + 4] === "s" ? i + 5 : i + 4;
      if (text.startsWith("://", scheme)) {
        const start = scheme + 3;
        if (!(start >= runFrom && start <= runEnd)) {
          runFrom = start;
          runEnd = start;
          while (runEnd < text.length && !URL_STOP.test(text[runEnd])) runEnd++;
        }
        // The last character may not be trailing punctuation, and at least one character precedes it.
        let last = runEnd - 1;
        while (last > start && URL_TRAILING.test(text[last])) last--;
        if (last > start) {
          push("url", last + 1);
          continue;
        }
      }
    }
    i++;
  }
  if (plain < text.length) out.push({kind: "text", raw: text.slice(plain)});
  return out;
}

function inline(text: string): ReactNode[] {
  return inlineTokens(text).map(({kind, raw}, key) => {
    if (kind === "text") return raw;
    if (kind === "code") return <code key={key}>{raw.slice(1, -1)}</code>;
    if (kind === "strong") return <strong key={key}>{inline(raw.slice(2, -2))}</strong>;
    if (kind === "em") return <em key={key}>{inline(raw.slice(1, -1))}</em>;
    const [label, href] =
      kind === "link" ? [raw.slice(1, raw.indexOf("](")), raw.slice(raw.indexOf("](") + 2, -1)] : [raw, raw];
    const safe = safeHref(href);
    return safe ? (
      <a key={key} href={safe} target="_blank" rel="noopener noreferrer">
        {label}
      </a>
    ) : (
      label
    );
  });
}
