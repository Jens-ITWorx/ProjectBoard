import {expect, test, toast} from "./fixtures";

test.use({viewport: {width: 1440, height: 900}});

test("drop an undated task on a day to plan it (PB-1703)", async ({page, signIn, wid, project, api}) => {
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {title: "Nog te plannen"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}?view=plan`);
  const tray = page.locator('[data-zone="undated"]');
  const item = page.locator(`[data-card-id="${task.id}"]`);
  await expect(tray.locator(`[data-card-id="${task.id}"]`)).toBeVisible();

  const tomorrow = new Date(Date.now() + 864e5).toLocaleDateString("en-CA", {timeZone: "Europe/Brussels"});
  const start = (await item.boundingBox())!;
  await page.mouse.move(start.x + 30, start.y + 14);
  await page.mouse.down();
  await page.mouse.move(start.x + 50, start.y + 4, {steps: 4});
  // The days open up once you lift a card.
  const day = (await page.locator(`[data-zone="${tomorrow}"]`).boundingBox())!;
  await page.mouse.move(day.x + day.width / 2, day.y + day.height / 2, {steps: 12});
  await page.mouse.up();

  await expect(toast(page, `${task.key} gepland op`)).toBeVisible();
  await expect(tray.locator(`[data-card-id="${task.id}"]`)).toHaveCount(0);
  await expect
    .poll(async () => (await api.get<{due_date: string}>(`/projects/${project.id}/tasks/${task.id}/plan`)).due_date)
    .toBe(tomorrow);

  // A milestone is a flag on the same line.
  await page.getByRole("button", {name: "Mijlpaal", exact: true}).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").first().fill("Livegang");
  await dialog.locator('input[type="date"]').fill(tomorrow);
  await dialog.locator('button[type="submit"]').click();
  await expect(page.getByRole("button", {name: /^Mijlpaal Livegang/})).toBeVisible();
});
