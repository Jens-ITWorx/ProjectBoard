/** Same rule as the server's suggest_key (PB-1414): keep the two in step. */
export const KEY_PATTERN = /^[A-Z][A-Z0-9]{1,11}$/;

/**
 * A project key from its name: initials of up to four words, or the first three letters of one word, padded to
 * two characters; a number is added when the key is taken. "Website vernieuwen" -> "WV", "Website" -> "WEB".
 */
export function suggestKey(name: string, taken: Iterable<string> = []): string {
  const used = new Set(taken);
  const words = name
    .normalize("NFKD")
    .toUpperCase()
    .split(/\s+/)
    .map(w => w.replace(/[^A-Z0-9]/g, "").replace(/^[0-9]+/, ""))
    .filter(Boolean);
  let base =
    words.length > 1
      ? words
          .slice(0, 4)
          .map(w => w[0])
          .join("")
      : (words[0] ?? "").slice(0, 3);
  if (base.length < 2) base = (base + "PRJ").slice(0, 3);
  let key = base.slice(0, 12);
  for (let n = 2; used.has(key); n++) key = base.slice(0, 12 - String(n).length) + n;
  return key;
}
