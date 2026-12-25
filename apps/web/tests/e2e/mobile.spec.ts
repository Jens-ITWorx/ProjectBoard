import {expect, test} from "./fixtures";

test.use({viewport: {width: 375, height: 812}, hasTouch: true, isMobile: true});

test("phone layout: one header row, bottom bar, the work above the fold (PB-1409, PB-1701)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {
    title: "Op de telefoon",
    status: "in_progress",
  });
  await api.post(`/projects/${project.id}/tasks`, {title: "Voor later"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  await expect(page.getByRole("heading", {level: 1, name: project.name})).toBeVisible();
  expect((await page.getByRole("banner").boundingBox())!.height).toBeLessThan(70);

  const bar = page.getByRole("navigation", {name: "Snelmenu"});
  await expect(bar.getByRole("link")).toHaveText(["Vandaag", "Bord", "Projecten"]);

  // One column fills the screen, starting where the work is; the names above lead to the others.
  const card = page.getByRole("link", {name: /Op de telefoon/});
  await expect(card).toBeInViewport();
  const later = page.getByRole("link", {name: /Voor later/});
  await expect(later).not.toBeInViewport();
  const columns = page.getByRole("group", {name: "Kolom tonen"}).or(page.locator(".column-tabs")).first();
  await columns.getByRole("button", {name: /Backlog/}).tap();
  await expect(later).toBeInViewport({ratio: 0.9});
  await columns.getByRole("button", {name: /In uitvoering/}).tap();
  await expect(card).toBeInViewport({ratio: 0.9});
  const menu = page.getByRole("button", {name: "Acties voor " + task.key});
  expect((await menu.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);

  // The task fills the screen.
  await card.tap();
  const drawer = page.getByRole("dialog", {name: new RegExp(task.key)});
  await expect(drawer).toBeVisible();
  // A translated drawer can have a fractional bounding box while its entrance animation is running.
  await expect.poll(async () => (await drawer.boundingBox())?.width).toBe(375);
  await drawer.getByRole("button", {name: /sluiten/i}).click();

  // Everything else is under "Meer": projects, settings and signing out.
  await bar.getByRole("button", {name: "Meer"}).click();
  const sheet = page.getByRole("dialog", {name: "Meer"});
  await expect(sheet.getByRole("button", {name: "Afmelden"})).toBeVisible();
  await expect(sheet.getByRole("link", {name: project.name})).toBeVisible();
  await sheet.getByRole("link", {name: "Instellingen"}).click();
  await expect(sheet).toBeHidden();
  await expect(page).toHaveURL(/\/settings\/appearance$/);
});

test("cards keep the task key on one line on a phone (PB-1418)", async ({page, signIn, wid, project, api}) => {
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {title: "Smalle kaart"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  const key = page.locator(".card-key", {hasText: task.key});
  await expect(key).toBeVisible();
  const lineHeight = await key.evaluate(e => parseFloat(getComputedStyle(e).lineHeight));
  expect((await key.boundingBox())!.height).toBeLessThan(lineHeight * 1.5);
});
