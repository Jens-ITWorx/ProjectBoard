import type {Locator, Page} from "@playwright/test";
import {expect, test, toast} from "./fixtures";

type Task = {id: string; key: string; status: string; title: string};
const card = (page: Page, id: string) => page.locator(`[data-card-id="${id}"]`);
const column = (page: Page, status: string) => page.locator(`.column[data-status="${status}"]`);

/** Cards follow the pointer, so a drag needs a few moves on the way. */
async function drag(page: Page, from: Locator, to: Locator, at?: {x: number; y: number}) {
  const start = (await from.boundingBox())!;
  await page.mouse.move(start.x + 40, start.y + 14);
  await page.mouse.down();
  await page.mouse.move(start.x + 60, start.y + 30, {steps: 4});
  const end = (await to.boundingBox())!;
  await page.mouse.move(end.x + (at?.x ?? end.width / 2), end.y + (at?.y ?? 80), {steps: 12});
}

test("drag a card to another column, then undo", async ({page, signIn, wid, project, api}) => {
  const task = await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Zoekfunctie"});
  const status = async () =>
    (await api.get<Task[]>(`/projects/${project.id}/tasks`)).find(t => t.id === task.id)?.status;
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  await expect(column(page, "backlog").locator(`[data-card-id="${task.id}"]`)).toBeVisible();

  await drag(page, card(page, task.id), column(page, "in_progress"));
  // The gap shows where the card will land.
  await expect(column(page, "in_progress").locator("[data-slot]")).toBeVisible();
  await page.mouse.up();
  await expect(column(page, "in_progress").locator(`[data-card-id="${task.id}"]`)).toBeVisible();
  // Dropping a card is not a click: the task stays closed.
  await expect(page).toHaveURL(new RegExp(`/p/${project.id}$`));
  const undo = toast(page, `${task.key} verplaatst naar In uitvoering`);
  await expect(undo).toBeVisible();
  await expect.poll(status).toBe("in_progress");

  await undo.getByRole("button", {name: "Ongedaan maken"}).click();
  await expect(column(page, "backlog").locator(`[data-card-id="${task.id}"]`)).toBeVisible();
  await expect.poll(status).toBe("backlog");
});

test("cards keep the order you give them, and Escape puts a card back (PB-1702)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  for (const title of ["Een", "Twee", "Drie"]) await api.post<Task>(`/projects/${project.id}/tasks`, {title});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  const titles = column(page, "backlog").locator(".card-title");
  await expect(titles).toHaveCount(3);
  const before = await titles.allTextContents();
  const cards = column(page, "backlog").locator("[data-card-id]");

  await drag(page, cards.nth(2), cards.nth(0), {x: 60, y: 4});
  await page.keyboard.press("Escape");
  await page.mouse.up();
  await expect(titles).toHaveText(before);

  await drag(page, cards.nth(2), cards.nth(0), {x: 60, y: 4});
  const saved = page.waitForResponse(r => r.url().endsWith("/board-position"));
  await page.mouse.up();
  const after = [before[2], before[0], before[1]];
  await expect(titles).toHaveText(after);
  expect((await saved).ok()).toBe(true);
  await page.reload();
  await expect(titles).toHaveText(after);
});

test("type a task into a column, then change it from the card (PB-1702)", async ({page, signIn, wid, project, api}) => {
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  // An empty project invites you to type the first task.
  const first = page.getByRole("textbox", {name: "Taak toevoegen aan Backlog"});
  await expect(first).toBeVisible();

  await page.getByRole("button", {name: "Taak toevoegen aan Klaar om te starten"}).click();
  const field = page.getByRole("textbox", {name: "Taak toevoegen aan Klaar om te starten"});
  await field.fill("Offerte sturen !hoog");
  await field.press("Enter");
  const made = column(page, "ready").locator("[data-card-id]", {hasText: "Offerte sturen"});
  await expect(made).toContainText("Hoog");
  // The field is ready for the next one.
  await expect(field).toHaveValue("");
  await expect(field).toBeFocused();
  await field.press("Escape");
  await expect(field).toHaveCount(0);

  await made.hover();
  await made.getByRole("button", {name: /^Acties voor/}).click();
  await page.getByRole("combobox", {name: "Prioriteit"}).selectOption("critical");
  await expect(made).toContainText("Kritiek");
  await page.getByRole("combobox", {name: "Kolom", exact: true}).selectOption("in_progress");
  await expect(column(page, "in_progress").locator("[data-card-id]", {hasText: "Offerte sturen"})).toBeVisible();
  await expect
    .poll(async () => (await api.get<Task[]>(`/projects/${project.id}/tasks`)).map(x => x.status))
    .toEqual(["in_progress"]);
});

test("the keyboard walks over the cards and takes one along (PB-1702)", async ({page, signIn, wid, project, api}) => {
  const a = await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Alfa"});
  const b = await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Bravo", status: "ready"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  await card(page, a.id).getByRole("link").focus();
  await page.keyboard.press("ArrowRight");
  await expect(card(page, b.id).getByRole("link")).toBeFocused();
  await page.keyboard.press("Alt+ArrowRight");
  await expect(column(page, "in_progress").locator(`[data-card-id="${b.id}"]`)).toBeVisible();
  await expect(card(page, b.id).getByRole("link")).toBeFocused();
});

test("one board for all projects, and filters live in the address (PB-1702)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  const other = await api.post<{id: string; name: string}>(`/workspaces/${wid}/projects`, {
    name: "Ander " + project.key,
    key: "O" + project.key.slice(1),
  });
  // Work in progress is short enough to stay in sight, whatever other tests leave in the backlog.
  const mine = await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Hier", status: "in_progress"});
  const theirs = await api.post<Task>(`/projects/${other.id}/tasks`, {title: "Daar", status: "in_progress"});
  await signIn();
  await page.goto(`/w/${wid}/board`);
  const choose = page.getByRole("main").getByRole("combobox", {name: "Project"});
  await expect(choose).toHaveValue("");
  await expect(card(page, mine.id)).toContainText(project.name);
  await expect(card(page, theirs.id)).toContainText(other.name);

  await choose.selectOption(other.id);
  await expect(page).toHaveURL(new RegExp(`project=${other.id}`));
  await expect(card(page, theirs.id)).toBeVisible();
  await expect(card(page, mine.id)).toHaveCount(0);

  // A task opens next to the board and closes back onto the same filters.
  await card(page, theirs.id).getByRole("link").click();
  await expect(page.getByRole("textbox", {name: "Titel"})).toHaveValue("Daar");
  await expect(page).toHaveURL(new RegExp(`/board\\?.*task=${theirs.id}`));
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(new RegExp(`project=${other.id}$`));

  await page.getByRole("button", {name: "Te laat"}).click();
  await expect(card(page, theirs.id)).toHaveCount(0);
  await page.getByRole("button", {name: "Filters wissen"}).click();
  await expect(page).toHaveURL(/\/board$/);

  // A folded column stays folded.
  await column(page, "ready").hover();
  await page.getByRole("button", {name: "Kolom Klaar om te starten inklappen"}).click();
  const folded = page.getByRole("button", {name: "Kolom Klaar om te starten uitklappen"});
  await expect(folded).toHaveAttribute("aria-expanded", "false");
  await page.reload();
  await expect(folded).toBeVisible();
});

test("undo after finishing a task on the board of all projects (PB-2103)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  const task = await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Afronden", status: "verification"});
  const status = async () =>
    (await api.get<Task[]>(`/projects/${project.id}/tasks`)).find(t => t.id === task.id)?.status;
  await signIn();
  await page.goto(`/w/${wid}/board?project=${project.id}`);
  await card(page, task.id).getByRole("link").focus();
  await page.keyboard.press("Alt+ArrowRight");
  const undo = toast(page, `${task.key} verplaatst naar Klaar`);
  await expect(undo).toBeVisible();
  await expect.poll(status).toBe("done");

  await undo.getByRole("button", {name: "Ongedaan maken"}).click();
  await expect(column(page, "verification").locator(`[data-card-id="${task.id}"]`)).toBeVisible();
  await expect.poll(status).toBe("verification");
});

test("a card someone else moved meanwhile goes where they put it, and the board says why (PB-2103)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  const task = await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Betwist"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  await expect(column(page, "backlog").locator(`[data-card-id="${task.id}"]`)).toBeVisible();
  // A colleague is faster; this board does not know yet.
  await api.post(`/projects/${project.id}/tasks/bulk`, {task_ids: [task.id], status: "in_progress"});
  await card(page, task.id).getByRole("link").focus();
  const refused = page.waitForResponse(r => r.url().endsWith("/board-position"));
  await page.keyboard.press("Alt+ArrowRight");
  expect((await refused).status()).toBe(409);
  await expect(page.getByRole("alert")).toHaveText(
    `Deze wijziging botst met de huidige toestand. Vernieuw en probeer opnieuw. (${task.key})`,
  );
  await expect(column(page, "in_progress").locator(`[data-card-id="${task.id}"]`)).toBeVisible();
  await expect(toast(page, task.key)).toHaveCount(0);
});
