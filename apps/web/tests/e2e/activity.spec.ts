import {expect, test} from "./fixtures";
import {OWNER, REVIEWER} from "./env";

test("own work is not unread; someone else's change is one readable item (PB-1407)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  await api.post(`/projects/${project.id}/tasks`, {title: "Eigen werk"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}?panel=activity`);
  // Other tests share this workspace, so only this project's own count is checked.
  const status = page.getByRole("status").filter({hasText: "ongelezen"});
  await expect(status).toHaveText("0 ongelezen wijzigingen");
  await expect(page.getByText("Eva Eigenaar heeft de taak aangemaakt")).toBeVisible();
  await expect(page.getByRole("button", {name: "Als gelezen markeren", exact: true})).toHaveCount(0);

  // Another member creates a task for Eva: the task and its plan are one entry.
  await api.post("/me/profile", {}, REVIEWER);
  await api.post(`/projects/${project.id}/tasks`, {title: "Van Rik", assignee: OWNER.sub}, REVIEWER);
  await page.reload();
  await expect(status).toHaveText("1 ongelezen wijziging");
  await expect(page.getByRole("button", {name: "Meldingen, er is iets nieuws"})).toBeVisible();
  const entry = page.locator(".activity-entry.unread");
  await expect(entry).toHaveCount(1);
  await expect(entry).toContainText("Rik Reviewer heeft de taak aangemaakt");
  await expect(entry).toContainText("Van Rik");
  await entry.getByRole("button", {name: "Als gelezen markeren", exact: true}).click();
  await expect(status).toHaveText("0 ongelezen wijzigingen");
  await expect(page.locator(".activity-entry.unread")).toHaveCount(0);
});
