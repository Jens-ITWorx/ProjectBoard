// @vitest-environment jsdom
import {act, cleanup, render, screen} from "@testing-library/react";
import {afterEach, beforeEach, expect, it, vi} from "vitest";

// The setup file registers both catalogs; these tests start from a fresh module without any.
beforeEach(() => {
  vi.resetModules();
  localStorage.clear();
});
afterEach(cleanup);

it("loads a catalog only when asked, once", async () => {
  const core = await import("./core");
  expect(core.catalog("en")).toBeUndefined();
  expect(core.catalog("nl")).toBeUndefined();
  const first = core.loadCatalog("nl");
  expect(core.loadCatalog("nl")).toBe(first);
  const nl = await first;
  expect(core.catalog("nl")).toBe(nl);
  expect(core.translate(nl, "common.close")).toBe("Sluiten");
  expect(core.catalog("en")).toBeUndefined();
  expect(core.activeMessages()).toBe(nl);
});

it("switches language only once the new catalog is there", async () => {
  const i18n = await import("./index");
  await i18n.loadCatalog("en");
  let switchTo: (lang: "en" | "nl") => void = () => {};
  function Probe() {
    const {t, lang, setLang} = i18n.useI18n();
    switchTo = setLang;
    return <p>{`${lang}: ${t("common.close")}`}</p>;
  }
  render(
    <i18n.I18nProvider initial="en">
      <Probe />
    </i18n.I18nProvider>,
  );
  expect(screen.getByText("en: Close")).toBeTruthy();
  act(() => switchTo("nl"));
  // Still English while Dutch loads: never the bare key.
  expect(screen.getByText("en: Close")).toBeTruthy();
  expect(await screen.findByText("nl: Sluiten")).toBeTruthy();
  expect(localStorage.getItem(i18n.LANG_KEY)).toBe("nl");
  expect(i18n.catalog("nl")).toBeDefined();
});

it("renders once a catalog that was not loaded arrives", async () => {
  const i18n = await import("./index");
  function Probe() {
    return <p>{i18n.useI18n().t("common.close")}</p>;
  }
  render(
    <i18n.I18nProvider initial="nl">
      <Probe />
    </i18n.I18nProvider>,
  );
  expect(await screen.findByText("Sluiten")).toBeTruthy();
});
