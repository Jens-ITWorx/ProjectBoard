import {expect, test} from "./fixtures";

type Task = {id: string; title: string};

test("lists lead with open work; views sit in a menu (PB-1413)", async ({page, signIn, wid, project, api}) => {
  const make = (title: string) => api.post<Task>(`/projects/${project.id}/tasks`, {title});
  const open = await make("Nog te doen");
  const dropped = await make("Laten vallen");
  await api.post(`/projects/${project.id}/tasks/bulk`, {task_ids: [dropped.id], status: "cancelled"});
  await signIn();

  // The task list hides cancelled work behind a visible toggle, and rows without a deadline say nothing about it.
  await page.goto(`/w/${wid}/p/${project.id}?view=table`);
  await expect(page.getByRole("link", {name: open.title})).toBeVisible();
  await expect(page.getByRole("link", {name: dropped.title})).toHaveCount(0);
  await expect(page.getByText("Geen deadline")).toHaveCount(0);
  // The URL controls this filter. Wait for navigation to commit before checking the rendered state.
  const showClosed = page.getByRole("checkbox", {name: "Toon afgewerkt en geannuleerd (1)"});
  await expect(showClosed).not.toBeChecked();
  await showClosed.click();
  await expect(page).toHaveURL(/[?&]closed=1(?:&|$)/);
  await expect(showClosed).toBeChecked();
  await expect(page.getByRole("link", {name: dropped.title})).toBeVisible();

  await showClosed.click();
  await expect(page).not.toHaveURL(/[?&]closed=1(?:&|$)/);
  await expect(showClosed).not.toBeChecked();
  await expect(page.getByRole("link", {name: dropped.title})).toHaveCount(0);
  await expect(page.getByRole("link", {name: open.title})).toBeVisible();

  // On the board of all projects, saving a view is in the Weergaven menu.
  await page.goto(`/w/${wid}/board?project=${project.id}&only=overdue`);
  await expect(page.getByRole("textbox", {name: "Naam van de weergave"})).toHaveCount(0);
  await page.getByRole("button", {name: "Weergaven", exact: true}).click();
  await page.getByRole("textbox", {name: "Naam van de weergave"}).fill("Te laat " + project.key);
  await page.getByRole("button", {name: "Weergave opslaan"}).click();
  const view = page.getByRole("button", {name: "Te laat " + project.key, exact: true});
  await expect(view.first()).toBeVisible();
  await page.goto(`/w/${wid}/board`);
  await page.getByRole("button", {name: "Weergaven", exact: true}).click();
  await view.click();
  await expect(page).toHaveURL(new RegExp(`project=${project.id}`));
  await expect(page).toHaveURL(/only=overdue/);
});
