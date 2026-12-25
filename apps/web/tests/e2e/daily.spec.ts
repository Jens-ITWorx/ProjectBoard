import {expect, test} from "./fixtures";
test("Today counts link to the same scope and the gallery switches to a compact list (PB-1802)", async ({
  page,
  api,
  project,
  signIn,
  wid,
}) => {
  await api.post(`/projects/${project.id}/tasks`, {title: "Compact"});
  await api.post(`/workspaces/${wid}/projects`, {name: "Other " + project.key, key: "A" + project.key});
  await signIn();
  const base = `/w/${wid}`;
  await page.setViewportSize({width: 375, height: 812});
  await page.goto(base);
  const counts = page.locator(".day-counts");
  await expect(counts.getByRole("link")).toHaveCount(4);
  await counts.getByRole("link", {name: /^\d+ Open$/}).click();
  await expect(page).toHaveURL(base + "/board?only=open");
  await page.goto(base + "/projects");
  await page.getByRole("button", {name: "Compacte lijst"}).click();
  const filter = page.getByRole("combobox", {name: "Projectfilter"});
  await filter.selectOption("empty");
  await expect(page.getByRole("main").getByRole("link", {name: "Other " + project.key, exact: true})).toBeVisible();
  await filter.selectOption("open");
  await expect(page).toHaveURL(base + "/projects?filter=open");
  await page
    .locator(".gallery-tools select")
    .filter({has: page.locator('option[value="progress"]')})
    .selectOption("progress");
  await expect(page.locator(".dense-projects").getByRole("heading", {name: project.name, exact: true})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
