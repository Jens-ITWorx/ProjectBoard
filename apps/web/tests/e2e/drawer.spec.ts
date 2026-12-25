import {OWNER} from "./env";
import {expect, test, toast} from "./fixtures";

test("every field in the drawer saves on change, and the badges do not overstate readiness (PB-1412)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  const task = await api.post<{id: string; key: string}>(`/projects/${project.id}/tasks`, {
    title: "Offerte opvolgen",
    assignee: null,
  });
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}/t/${task.id}`);
  const drawer = page.getByRole("dialog");
  const saved = async () =>
    (await api.get<{id: string; title: string; description: string}[]>(`/projects/${project.id}/tasks`)).find(
      t => t.id === task.id,
    )!;

  // An untouched backlog task without criteria is not "ready to finish", and no criteria is not "criteria met".
  await expect(drawer.getByText("Klaar om af te ronden")).toHaveCount(0);

  // The title is a field: change it and leave it to save; Undo in the toast puts it back.
  const title = drawer.getByRole("textbox", {name: "Titel"});
  await title.fill("Offerte opvolgen bij klant");
  await title.press("Enter");
  await expect(toast(page, "Titel opgeslagen")).toBeVisible();
  await expect.poll(async () => (await saved()).title).toBe("Offerte opvolgen bij klant");
  await toast(page, "Titel opgeslagen").getByRole("button", {name: "Ongedaan maken"}).click();
  await expect.poll(async () => (await saved()).title).toBe("Offerte opvolgen");
  await expect(title).toHaveValue("Offerte opvolgen");

  // The description saves when you leave it; there is no separate Opslaan step.
  await drawer.getByRole("button", {name: "Beschrijving bewerken"}).click();
  await drawer.getByRole("textbox", {name: "Beschrijving"}).fill("Bellen voor vrijdag.");
  await drawer.getByRole("combobox", {name: "Prioriteit"}).focus();
  await expect(toast(page, "Beschrijving opgeslagen")).toBeVisible();
  await expect(drawer.getByText("Bellen voor vrijdag.")).toBeVisible();

  // Assignment saves as soon as it is picked.
  await drawer.getByRole("combobox", {name: "Toegewezen aan"}).selectOption({label: OWNER.name});
  await expect(toast(page, `Toegewezen aan ${OWNER.name}`)).toBeVisible();
  await expect(drawer.getByRole("button", {name: /opslaan/i})).toHaveCount(0);

  await drawer.getByRole("tab", {name: "Verificatie"}).click();
  await expect(drawer.getByText("Verplichte criteria voldaan")).toHaveCount(0);
});
