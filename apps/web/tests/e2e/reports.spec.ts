import {expect, test} from "./fixtures";
import {OWNER} from "./env";

test("Today leads to the task and to the board behind a column (PB-1603, PB-1703)", async ({
  api,
  page,
  signIn,
  wid,
  project,
}) => {
  const title = "Resume " + project.key;
  const task = await api.post<{id: string}>(`/projects/${project.id}/tasks`, {
    title,
    assignee: OWNER.sub,
    priority: "critical",
    due_date: "2001-01-01",
    status: "ready",
  });
  await signIn();
  const base = `/w/${wid}`;
  await page.goto(base);
  const late = page.locator(".today-column.overdue");
  await late.getByRole("link", {name: "Te laat", exact: true}).click();
  await expect(page).toHaveURL(`${base}/board?only=overdue`);
  await expect(page.getByRole("button", {name: "Te laat"})).toHaveAttribute("aria-pressed", "true");
  await page.goBack();
  await page
    .getByRole("link", {name: new RegExp(title)})
    .first()
    .click();
  await expect(page).toHaveURL(`${base}/p/${project.id}/t/${task.id}`);
  await expect(page.getByRole("tab", {name: "Details"})).toBeVisible();
});

test("no required checks is not a perfect score and blocked items lead to evidence (PB-1603)", async ({
  api,
  page,
  signIn,
  wid,
  project,
}) => {
  const path = `/projects/${project.id}/tasks`;
  const task = await api.post<{id: string}>(path, {title: "Proof"});
  await signIn();
  const base = `/w/${wid}/p/${project.id}/settings/quality`;
  await page.goto(base);
  await expect(page.getByRole("button", {name: /Verplichte criteria voldaan/})).toContainText("Geen ingesteld");
  await api.post(`${path}/${task.id}/criteria`, {description: "Check tests"});
  await page.reload();
  await expect(page.getByRole("button", {name: /Verplichte criteria voldaan/})).toContainText("0/1");
  await page.getByRole("button", {name: /Houdt release tegen/}).click();
  await page.getByRole("link", {name: /Bewijs ontbreekt/}).click();
  await expect(page).toHaveURL(`${base}/t/${task.id}`);
});
