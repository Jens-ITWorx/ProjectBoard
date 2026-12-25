import {expect, test} from "./fixtures";
import {OWNER} from "./env";

const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString().slice(0, 10);
type Task = {id: string; key: string};

test("Today shows a task once, with its project and why it is there (PB-1419, PB-1703)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  // Overdue and mine: it belongs in two columns and shows only in the most pressing one.
  const task = await api.post<Task>(`/projects/${project.id}/tasks`, {
    title: "Eén keer tonen",
    assignee: OWNER.sub,
    priority: "critical",
    due_date: daysAgo(4000),
  });
  await api.post(`/projects/${project.id}/tasks/bulk`, {task_ids: [task.id], status: "in_progress"});
  await signIn();
  await page.goto(`/w/${wid}`);
  await expect(page.getByRole("heading", {level: 1, name: "Vandaag"})).toBeVisible();
  const card = page.locator(`[data-card-id="${task.id}"]`);
  await expect(card).toHaveCount(1);
  await expect(page.locator(".today-column.overdue").locator(`[data-card-id="${task.id}"]`)).toBeVisible();
  await expect(card).toContainText(project.name);
  await expect(card.getByText("te laat", {exact: false})).toBeAttached();
  // Every project follows as a card with its board in miniature.
  const projectCard = page.locator(".project-card", {hasText: project.name});
  await expect(projectCard).toContainText("0 van 1 klaar");
  await expect(projectCard.getByRole("img", {name: /In uitvoering/})).toBeVisible();
});

test("cards say only what matters; moving cards is explained on request (PB-1422)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Gewone taak", priority: "normal"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  const plain = page.locator("[data-card-id]", {hasText: "Gewone taak"});
  await expect(plain).toBeVisible();
  await expect(plain.getByText("Normaal")).toHaveCount(0);
  const hint = page.getByText(/Alt \+ pijltjes/);
  await expect(hint).toHaveCount(0);
  await page.getByRole("button", {name: "Hoe verplaats ik een kaart?"}).click();
  await expect(hint).toBeVisible();
});

test("quick-add explains its syntax only while typing (PB-1422)", async ({page, signIn, wid, project}) => {
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}?view=table`);
  const hint = page.getByText(/!hoog of !laag/);
  await expect(hint).toBeHidden();
  await page.getByRole("textbox", {name: "Nieuwe taak"}).focus();
  await expect(hint).toBeVisible();
});

test.describe("phone", () => {
  test.use({viewport: {width: 375, height: 812}, hasTouch: true, isMobile: true});

  test("the table turns into cards; sorting is a field (PB-1422)", async ({page, signIn, wid, project, api}) => {
    await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Alfa"});
    await api.post<Task>(`/projects/${project.id}/tasks`, {title: "Bravo"});
    await signIn();
    await page.goto(`/w/${wid}/p/${project.id}?view=table`);
    await expect(page.getByRole("link", {name: "Alfa"})).toBeVisible();
    await expect(page.getByRole("button", {name: /^Titel/})).toBeHidden();
    await page.getByRole("button", {name: /^Filters/}).click();
    await page.getByRole("combobox", {name: "Sorteren"}).selectOption({label: "Titel aflopend"});
    await expect(page).toHaveURL(/sort=title/);
    await expect(page.locator(".task-table .row-link").first()).toHaveText("Bravo");
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
  });
});
