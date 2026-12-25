import {expect, test} from "./fixtures";

test("a late quick-add response keeps the next task and avoids loading all tasks", async ({
  page,
  signIn,
  wid,
  project,
}) => {
  await signIn();
  const allTasks = /\/tasks\?limit=/;
  const requests: string[] = [];
  page.on("request", r => {
    if (allTasks.test(r.url())) requests.push(r.url());
  });
  let release!: () => void;
  const delayed = new Promise<void>(resolve => {
    release = resolve;
  });
  await page.route("**/projects/*/tasks", async route => {
    if (route.request().method() === "POST") await delayed;
    await route.continue();
  });
  await page.goto(`/w/${wid}/p/${project.id}?view=table`);
  const field = page.getByRole("textbox", {name: "Nieuwe taak"});
  await field.fill("Eerste taak");
  const requested = page.waitForRequest(r => r.method() === "POST" && r.url().endsWith("/tasks"));
  await field.press("Enter");
  await requested;
  try {
    await field.fill("Volgende taak");
  } finally {
    release();
  }
  await expect(page.getByRole("link", {name: "Eerste taak"})).toBeVisible();
  await expect(field).toHaveValue("Volgende taak");
  expect(requests).toEqual([]);
});

test("description survives a failed write and reload, a retry saves only this field", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  const task = await api.post<{id: string}>(`/projects/${project.id}/tasks`, {title: "Controle"});
  const path = `/projects/${project.id}/tasks/${task.id}`;
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}/t/${task.id}`);
  let fail = true;
  await page.route("**" + path, async route => {
    if (fail && route.request().method() === "PUT") {
      await route.fulfill({status: 503, json: {detail: "unavailable"}});
    } else await route.continue();
  });
  const editor = page.getByRole("textbox", {name: "Beschrijving", exact: true});
  await page.getByRole("button", {name: "Beschrijving bewerken"}).click();
  await editor.fill("Behoud mijn tekst.");
  await editor.press("Tab");
  await expect(page.getByText("Niet opgeslagen", {exact: true})).toBeVisible();
  await expect(editor).toHaveValue("Behoud mijn tekst.");
  fail = false;
  await page.reload();
  await expect(editor).toHaveValue("Behoud mijn tekst.");
  const request = page.waitForRequest(r => r.method() === "PUT" && r.url().endsWith(path));
  await editor.focus();
  await editor.press("Tab");
  const write = await request;
  expect(write.postDataJSON()).toEqual({description: "Behoud mijn tekst.", expected: {description: ""}});
  expect((await write.response())?.ok()).toBe(true);
  await expect(editor).toHaveCount(0);
  await expect(page.getByText("Behoud mijn tekst.", {exact: true})).toBeVisible();
  expect((await api.get<{description: string}>(path)).description).toBe("Behoud mijn tekst.");
});
