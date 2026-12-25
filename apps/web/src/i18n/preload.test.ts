// @vitest-environment jsdom
import script from "../../public/lang.js?raw";
import {afterEach, expect, it, vi} from "vitest";
import {detectLanguage} from "./core";

afterEach(() => {
  document.head.replaceChildren();
  localStorage.clear();
  vi.restoreAllMocks();
});

it.each([
  {stored: "nl", browser: ["en-GB"]},
  {stored: "en", browser: ["nl-BE"]},
  {stored: null, browser: ["nl-BE", "en"]},
  {stored: null, browser: ["en-US", "NL"]},
  {stored: null, browser: ["fr-BE"]},
  {stored: "xx", browser: ["nl"]},
])("public/lang.js preloads the language the app starts in ($stored, $browser)", ({stored, browser}) => {
  if (stored) localStorage.setItem("pref:lang", stored);
  vi.spyOn(navigator, "languages", "get").mockReturnValue(browser);
  const tag = document.createElement("script");
  tag.dataset.en = "/assets/en-1.js";
  tag.dataset.nl = "/assets/nl-1.js";
  vi.spyOn(document, "currentScript", "get").mockReturnValue(tag);
  new Function(script)();
  const hrefs = (rel: string) =>
    Array.from(document.head.querySelectorAll(`link[rel="${rel}"]`), link => link.getAttribute("href"));
  const lang = detectLanguage(stored, browser);
  expect(hrefs("modulepreload")).toEqual([`/assets/${lang}-1.js`]);
  expect(hrefs("prefetch")).toEqual([`/assets/${lang === "nl" ? "en" : "nl"}-1.js`]);
});
