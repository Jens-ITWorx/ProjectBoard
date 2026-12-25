import {expect, test} from "./fixtures";
test("PB-1804 return to the filtered table and reveal selected settings tab on resize", async ({
  page,
  api,
  project,
  signIn,
  wid,
}) => {
  await api.post("/projects/" + project.id + "/tasks", {title: "Contexttest"});
  await signIn();
  await page.setViewportSize({width: 1440, height: 900});
  const path = "/w/" + wid + "/p/" + project.id + "?view=table&q=Contexttest";
  await page.goto(path);
  await expect(page.getByRole("link", {name: "Contexttest"})).toBeVisible();
  await page.getByRole("link", {name: "Projectinstellingen"}).click();
  const tab = page.getByRole("tab", {name: "Import en export"});
  await tab.click();
  await page.setViewportSize({width: 375, height: 812});
  await expect(tab).toBeInViewport({ratio: 0.98});
  await page.getByRole("link", {name: "Terug naar " + project.name}).click();
  await expect(page).toHaveURL(path);
  await expect(page.getByRole("link", {name: "Contexttest"})).toBeVisible();
});
test("PB-1804 workspace calendar, recent projects and workload", async ({page, api, project, signIn, wid}) => {
  const title = "Agenda " + project.key;
  await api.post("/projects/" + project.id + "/tasks", {title});
  await signIn();
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto("/w/" + wid + "/p/" + project.id);
  await page.getByRole("link", {name: "Mijn werk", exact: true}).click();
  const main = page.getByRole("main");
  await main.getByRole("button", {name: "Recent"}).click();
  await expect(main.getByRole("link", {name: project.name})).toBeVisible();
  for (const name of ["Agenda", "Werkdruk"]) {
    await main.getByRole("button", {name}).click();
    await expect(main.getByRole("link").filter({hasText: title})).toBeVisible();
  }
});

test("PB-1904 planning remembers scope and displays weekly evidence", async ({page, api, project, signIn, wid}) => {
  const title = "Week " + project.key;
  const task = await api.post<{id: string}>("/projects/" + project.id + "/tasks", {title});
  await api.post("/projects/" + project.id + "/tasks/bulk", {
    task_ids: [task.id],
    set_due_date: true,
    due_date: "2027-01-03",
  });
  await signIn();
  await page.setViewportSize({width: 375, height: 812});
  const url = "/w/" + wid + "/work?show=calendar&range=2&day=2027-01-03&project=" + project.id;
  await page.goto(url);
  const main = page.getByRole("main");
  const cell = main.locator(".work-month button").filter({has: page.locator("b")});
  await expect(cell).toHaveCount(1);
  await cell.click();
  await expect(page).toHaveURL(/range=0/);
  await main.locator(".work-item").filter({hasText: title}).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/range=0/);
  await expect(main.locator(".work-item").filter({hasText: title})).toBeVisible();
  await main.getByRole("button", {name: "Gezondheid"}).click();
  await expect(main.locator(".weekly meter")).toHaveCount(4);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
