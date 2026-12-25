import {OWNER, REVIEWER} from "./env";
import {expect, test} from "./fixtures";

test("two members discuss a task in the drawer (PB-1415)", async ({page, signIn, wid, project, api}) => {
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {title: "Offerte bespreken"});
  await api.post("/me/profile", {}, REVIEWER);
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}/t/${task.id}`);
  const drawer = page.getByRole("dialog");
  await drawer.getByRole("tab", {name: "Opmerkingen"}).click();
  await expect(drawer.getByText("Nog geen opmerkingen.")).toBeVisible();

  const field = drawer.getByRole("textbox", {name: "Opmerking"});
  await field.fill("Kun jij **vrijdag** bellen?");
  await field.press("Control+Enter");
  const thread = drawer.locator(".comments");
  await expect(thread.getByText(OWNER.name)).toBeVisible();
  await expect(thread.locator("strong", {hasText: "vrijdag"})).toBeVisible();
  await expect(field).toHaveValue("");

  // The other member answers; the owner sees the reply with the name, and it is in the task's activity.
  await api.post(`/projects/${project.id}/tasks/${task.id}/comments`, {body: "Ja, doe ik."}, REVIEWER);
  await page.reload();
  await drawer.getByRole("tab", {name: /Opmerkingen/}).click();
  await expect(thread.locator(".comment")).toHaveCount(2);
  await expect(thread.locator(".comment").nth(1)).toContainText(REVIEWER.name);
  await expect(thread.locator(".comment").nth(1)).toContainText("Ja, doe ik.");
  // Only your own comment can be deleted.
  await expect(thread.locator(".comment").nth(1).getByRole("button", {name: "Opmerking verwijderen"})).toHaveCount(0);
  await drawer.getByRole("tab", {name: "Activiteit"}).click();
  await expect(drawer.getByText(`${REVIEWER.name} heeft een opmerking geplaatst`)).toBeVisible();
});
