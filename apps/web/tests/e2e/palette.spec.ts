import {expect, test} from "./fixtures";

test("command palette works with the keyboard only", async ({page, signIn, wid, project, api}) => {
  // The search covers the whole workspace; a title unique to this project keeps the match unambiguous.
  const title = `Wachtwoord vergeten ${project.key}`;
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {title});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  await expect(page.getByRole("heading", {level: 1, name: project.name})).toBeVisible();

  await page.keyboard.press("Control+k");
  const input = page.getByRole("combobox", {name: "Zoek of typ een opdracht"});
  await expect(input).toBeFocused();
  await page.keyboard.type(title.toLowerCase());
  const option = page.getByRole("option", {name: `${task.key} · ${title}`});
  await expect(option).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(new RegExp(`/t/${task.id}$`));
  await expect(page.getByRole("dialog", {name: new RegExp(title)})).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(new RegExp(`/p/${project.id}$`));

  // An empty palette offers the actions and what was opened recently.
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("group", {name: "Recent"}).getByRole("option").first()).toContainText(task.key);
  await page.keyboard.press("ArrowDown"); // from "New task" to the task opened last
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/t/${task.id}$`));
  await expect(page.getByRole("dialog", {name: new RegExp(title)})).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(new RegExp(`/p/${project.id}$`));

  // What you type can become a task right away.
  await page.keyboard.press("Control+k");
  await page.keyboard.type("Kaarsen kopen");
  await page.getByRole("option", {name: /Nieuwe taak: .*Kaarsen kopen/}).click();
  await expect(page.getByRole("dialog").getByRole("textbox", {name: "Nieuwe taak"})).toHaveValue("Kaarsen kopen");
});

test("finds a task by its key (PB-1406)", async ({page, signIn, wid, project, api}) => {
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {title: "Sleutel zoeken"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  await expect(page.getByRole("heading", {level: 1, name: project.name})).toBeVisible();
  for (const typed of [task.key.toLowerCase().replace("-000", "-"), "1"]) {
    await page.keyboard.press("Control+k");
    await page.keyboard.type(typed);
    const option = page.getByRole("group", {name: "Ga naar taak"}).getByRole("option").first();
    await expect(option).toContainText(task.key);
    await expect(option).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/t/${task.id}$`));
    await page.keyboard.press("Escape");
  }
});

test("shows the offline banner while the browser is offline", async ({page, context, signIn, wid}) => {
  await signIn();
  await page.goto(`/w/${wid}`);
  await expect(page.getByRole("navigation", {name: /./}).first()).toBeVisible();
  await context.setOffline(true);
  await expect(page.getByText("Je bent offline.")).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText("Je bent offline.")).toBeHidden();
});
