import {expect, test} from "./fixtures";

test("the menu has three places and your projects; the rest is in settings (PB-1701)", async ({
  page,
  signIn,
  wid,
  project,
}) => {
  await signIn();
  // With many projects the menu lists those with work in them and the one you were in last.
  await page.goto(`/w/${wid}/p/${project.id}`);
  await expect(page.getByRole("heading", {level: 1, name: project.name})).toBeVisible();
  await page.goto(`/w/${wid}`);
  const menu = page.getByRole("navigation", {name: "Hoofdmenu"});
  await expect(menu.getByRole("link")).toHaveText(["Vandaag", "Bord", "Projecten"]);
  await expect(menu.getByRole("link", {name: "Vandaag"})).toHaveAttribute("aria-current", "page");

  const mine = page.getByRole("navigation", {name: "Projecten in dit menu"}).getByRole("link", {name: project.name});
  await mine.click();
  await expect(page).toHaveURL(new RegExp(`/w/${wid}/p/${project.id}$`));
  await expect(mine).toHaveAttribute("aria-current", "page");

  // One project, three ways to look at it.
  const views = page.getByRole("navigation", {name: "Weergave van het project"});
  await expect(views.getByRole("link")).toHaveText(["Bord", "Planning", "Tabel"]);
  await views.getByRole("link", {name: "Planning"}).click();
  await expect(page.getByRole("region", {name: "Tijdlijn"}).first()).toBeVisible();
  await expect(views.getByRole("link", {name: "Planning"})).toHaveAttribute("aria-current", "page");

  // Repositories, integrations and agents have no page of their own.
  await page.getByRole("link", {name: "Projectinstellingen"}).click();
  await page.getByRole("tab", {name: "Koppelingen"}).click();
  await expect(page.getByRole("button", {name: "Repositories", exact: true})).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("button", {name: "Integraties", exact: true})).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", {name: "Agents", exact: true}).click();
  await expect(page.getByText("Agent registreren", {exact: false}).first()).toBeVisible();
});

test("addresses from before the new menu still lead somewhere sensible (PB-1701)", async ({
  page,
  signIn,
  wid,
  project,
}) => {
  await signIn();
  const base = `/w/${wid}`;
  const own = `${base}/p/${project.id}`;
  for (const [old, now] of [
    [`${base}/focus`, base],
    [`${base}/inbox`, `${base}/board`],
    [`${base}/mine`, `${base}/board?who=me`],
    [`${base}/templates`, `${base}/settings/templates`],
    [`${own}/roadmap`, `${own}?view=plan`],
    [`${own}/verification`, `${own}/settings/quality`],
    [`${own}/agents`, `${own}/settings/connections`],
  ]) {
    await page.goto(old);
    await expect(page).toHaveURL(now);
    await expect(page.getByRole("heading", {level: 1})).toBeVisible();
  }
});

test("light and dark are one click away and remembered (PB-1701)", async ({page, signIn, wid}) => {
  await page.emulateMedia({colorScheme: "light"});
  await signIn();
  await page.goto(`/w/${wid}`);
  const theme = () => page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor);
  await expect(page.getByRole("heading", {level: 1})).toBeVisible();
  const light = await theme();
  await page.getByRole("button", {name: "Donkere modus"}).click();
  await expect(page.getByRole("button", {name: "Lichte modus"})).toBeVisible();
  expect(await theme()).not.toBe(light);
  await page.reload();
  await expect(page.getByRole("button", {name: "Lichte modus"})).toBeVisible();
  // The language is in settings, next to the theme.
  await page.goto(`/w/${wid}/settings`);
  await expect(page.getByRole("radio", {name: "Donker"})).toBeChecked();
  await expect(page.getByRole("combobox", {name: "Taal"})).toBeVisible();
});
