import {OWNER, REVIEWER} from "./env";
import {expect, test, toast} from "./fixtures";

type Verification = {criteria: {id: string; evidence: {id: string}[]}[]};

test("a task is completed only after its evidence is approved by someone else", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {title: "Betaalpagina"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}/t/${task.id}`);
  const drawer = page.getByRole("dialog");

  // Add a required criterion and submit evidence for it.
  await drawer.getByRole("tab", {name: "Verificatie"}).click();
  await drawer.getByRole("textbox", {name: "Acceptatiecriterium"}).fill("Werkt op mobiel");
  await drawer.getByRole("button", {name: "Criterium toevoegen"}).click();
  await drawer.getByRole("button", {name: "Bewijs toevoegen"}).click();
  await drawer.getByRole("textbox", {name: "Verwijzing naar bewijs"}).fill("Getest op Pixel 8, screenshot in ticket");
  await drawer.getByRole("button", {name: "Bewijs indienen"}).click();
  await expect(drawer.getByText("Getest op Pixel 8, screenshot in ticket")).toBeVisible();
  // PB-1403: another reviewer exists, so the submitter is not offered a review of their own evidence.
  await expect(drawer.getByText(/Wacht op beoordeling door/)).toBeVisible();
  await expect(drawer.getByRole("button", {name: "Goedkeuren"})).toHaveCount(0);

  // Not done yet: the drawer refuses the status the server would refuse.
  await drawer.getByRole("tab", {name: "Details"}).click();
  const status = drawer.getByRole("combobox", {name: "Status"});
  await expect(status.locator("option[value=done]")).toBeDisabled();

  // An independent reviewer approves the evidence.
  const verification = await api.get<Verification>(`/projects/${project.id}/tasks/${task.id}/verification`);
  const evidence = verification.criteria[0].evidence[0].id;
  await api.post(
    `/projects/${project.id}/tasks/${task.id}/evidence/${evidence}/reviews`,
    {decision: "approved", note: "Gecontroleerd op een tweede toestel"},
    REVIEWER,
  );
  // The reviewer signed in once, which stores the name from their token.
  await api.post("/me/profile", {}, REVIEWER);

  await page.reload();
  await expect(status.locator("option[value=done]")).toBeEnabled();
  await status.selectOption("done");
  await expect(toast(page, `${task.key} staat nu op Klaar`)).toBeVisible();
  await drawer.getByRole("tab", {name: "Verificatie"}).click();
  await expect(drawer.getByText("Voldaan").first()).toBeVisible();
  // PB-1401: people are shown by name, not by their OIDC subject.
  await expect(drawer.getByText(`Ingediend door ${OWNER.name}`)).toBeVisible();
  await drawer.getByText("1 beoordeling").click();
  await expect(drawer.getByText(REVIEWER.name)).toBeVisible();
  await expect(drawer.getByText(OWNER.sub)).toHaveCount(0);
  await expect(drawer.getByText(REVIEWER.sub)).toHaveCount(0);
  const tasks = await api.get<{id: string; status: string}[]>(`/projects/${project.id}/tasks`);
  expect(tasks.find(t => t.id === task.id)?.status).toBe("done");

  // PB-0504. Reopening must invalidate the previous approval without a page reload.
  await drawer.getByRole("tab", {name: "Details"}).click();
  await status.selectOption("in_progress");
  await expect(status).toHaveValue("in_progress");
  await expect(status.locator("option[value=done]")).toBeDisabled();
  const reopened = await api.get<Verification>(`/projects/${project.id}/tasks/${task.id}/verification`);
  expect(reopened.criteria[0].id).not.toBe(verification.criteria[0].id);
  expect(reopened.criteria[0].evidence).toEqual([]);
});
