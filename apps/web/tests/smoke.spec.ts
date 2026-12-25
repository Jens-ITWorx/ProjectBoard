import AxeBuilder from "@axe-core/playwright";
import {test, expect} from "@playwright/test";
test("mobile shell and manifest without configured identity", async ({page, request}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.goto("http://127.0.0.1:4173");
  await expect(page.getByText("ProjectBoard", {exact: true})).toBeVisible();
  await expect(page.getByRole("heading", {level: 1})).toBeVisible();
  await expect(page.getByRole("status")).toContainText("OIDC is not configured");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await expect(page.getByRole("combobox", {name: "Language"})).toBeVisible();
  const accessibility = await new AxeBuilder({page}).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(accessibility.violations).toEqual([]);
  const manifest = await request.get("http://127.0.0.1:4173/manifest.webmanifest");
  expect(manifest.ok()).toBeTruthy();
  expect((await manifest.json()).display).toBe("standalone");
});
