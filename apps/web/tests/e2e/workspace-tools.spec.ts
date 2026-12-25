import {expect, test} from "./fixtures";

test("global capture keeps a draft and reopens the starred task with its repeat rule", async ({
  page,
  signIn,
  wid,
  project,
}) => {
  await signIn();
  const base = `/w/${wid}/p/${project.id}`;
  await page.goto(base);
  const capture = page.locator(".side .capture-button");
  await capture.click();
  const dialog = page.getByRole("dialog");
  const input = dialog.getByRole("textbox");
  const where = dialog.getByRole("combobox", {name: "Project"});
  await expect(where).toHaveValue(project.id);
  const title = "Wekelijkse controle " + project.key;
  await input.fill(title);
  await page.keyboard.press("Escape");
  await expect(input).not.toBeFocused();
  await expect(input).toHaveValue(title);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  // Hold the project list back while the workspace header becomes interactive.
  let release!: () => void;
  const pending = new Promise<void>(resolve => {
    release = resolve;
  });
  await page.route(`**/workspaces/${wid}/projects**`, async route => {
    await pending;
    await route.continue();
  });
  try {
    await page.reload();
    await expect(capture).toBeVisible();
    await expect(capture).toBeDisabled();
  } finally {
    release();
  }
  await capture.click();
  await expect(where).toHaveValue(project.id);
  await expect(input).toHaveValue(title);
  const added = page.waitForResponse(r => r.request().method() === "POST" && r.url().endsWith("/tasks"));
  await dialog.locator('button[type="submit"]').click();
  const {id} = await (await added).json();
  await page.goto(base + "/t/" + id);
  const repeat = page.getByLabel("Herhalen na afronden");
  await repeat.selectOption("weekly");
  await expect(repeat).toHaveValue("weekly");
  const favorite = page.locator(".task-save-bar .favorite");
  await favorite.click();
  await expect(favorite).toHaveAttribute("aria-pressed", "true");
  await page.goto(`/w/${wid}`);
  await page.getByRole("button", {name: "Favorieten", exact: true}).first().click();
  await dialog.getByRole("link").filter({hasText: title}).click();
  await expect(page).toHaveURL(base + "/t/" + id);
  await expect(repeat).toHaveValue("weekly");
});
