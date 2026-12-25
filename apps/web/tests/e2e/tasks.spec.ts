import {expect, test, toast} from "./fixtures";

test("create a task with quick add", async ({page, signIn, wid, project, api}) => {
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}?view=table`);
  const quickAdd = page.getByRole("textbox", {name: "Nieuwe taak"});

  // PB-1404: a token that is not understood is reported and nothing is saved.
  await quickAdd.fill("Inlogpagina vertalen !belangrijk @piet");
  await expect(page.getByText("!belangrijk is geen prioriteit", {exact: false})).toBeVisible();
  await expect(page.getByText("@piet is geen lid van deze workspace")).toBeVisible();
  await expect(page.getByRole("button", {name: "Taak toevoegen"})).toBeDisabled();
  await quickAdd.press("Enter");

  // Dutch tokens, a member's first name and a relative date, shown before saving.
  await quickAdd.fill("Inlogpagina vertalen !hoog @eva ^morgen");
  await expect(page.getByText("Wordt toegevoegd als")).toBeVisible();
  await expect(page.getByText("voor Eva Eigenaar")).toBeVisible();
  await quickAdd.press("Enter");

  await expect(toast(page, `${project.key}-0001 toegevoegd`)).toBeVisible();
  const row = page.getByRole("row").filter({hasText: "Inlogpagina vertalen"});
  await expect(row).toContainText(`${project.key}-0001`);
  await expect(row).toContainText("Hoog");
  await expect(row).toContainText("Eva Eigenaar");
  // Quick add keeps the cursor for the next task.
  await expect(quickAdd).toBeFocused();
  await expect(quickAdd).toHaveValue("");

  const tasks = await api.get<{id: string; title: string; priority: string}[]>(`/projects/${project.id}/tasks`);
  expect(tasks).toEqual([expect.objectContaining({title: "Inlogpagina vertalen", priority: "high"})]);
  const plan = await api.get<{assignee: string; due_date: string}>(`/projects/${project.id}/tasks/${tasks[0].id}/plan`);
  const tomorrow = new Date(Date.now() + 864e5).toLocaleDateString("en-CA", {timeZone: "Europe/Brussels"});
  expect(plan).toMatchObject({assignee: "e2e-owner", due_date: tomorrow});
});

test("a thought goes to the inbox from anywhere and is sorted on the board (PB-1411, PB-1702)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  const title = `Idee voor later ${project.key}`;
  await page.getByRole("button", {name: "Nieuwe taak"}).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("combobox", {name: "Project"})).toHaveValue(project.id);
  await expect(dialog.getByRole("combobox", {name: "Kolom"})).toHaveValue("inbox");
  await dialog.getByRole("textbox", {name: "Nieuwe taak"}).fill(title);
  await page.keyboard.press("Enter");
  const inbox = page.locator('.column[data-status="inbox"]');
  const card = inbox.locator("[data-card-id]", {hasText: title});
  await expect(card).toBeVisible();
  await card.hover();
  await card.getByRole("button", {name: /naar Backlog$/}).click();
  await expect(page.locator('.column[data-status="backlog"]').getByText(title)).toBeVisible();
  await expect
    .poll(async () => (await api.get<{title: string; status: string}[]>(`/projects/${project.id}/tasks`))[0].status)
    .toBe("backlog");
});
