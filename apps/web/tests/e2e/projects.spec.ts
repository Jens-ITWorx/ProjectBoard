import {expect, test} from "./fixtures";

test("a project needs only a name; the key is suggested and checked inline (PB-1414)", async ({
  page,
  signIn,
  wid,
  project,
}) => {
  await signIn();
  await page.goto(`/w/${wid}/projects`);
  await page.getByRole("button", {name: "Nieuw project"}).click();
  const name = page.getByRole("textbox", {name: "Projectnaam"});
  const key = page.getByRole("textbox", {name: "Sleutel"});

  // A key that is already in use is reported next to the field, before saving.
  await name.fill("Dubbel");
  await key.fill(project.key);
  await expect(page.getByText(`${project.key} is al in gebruik in deze workspace.`)).toBeVisible();
  await expect(page.getByRole("button", {name: "Project maken"})).toBeDisabled();
  await key.fill("1X");
  await expect(page.getByText("Gebruik 2 tot 12 hoofdletters of cijfers")).toBeVisible();

  // Only a name: the key follows it and the hint says what it is for.
  await page.reload();
  await page.getByRole("button", {name: "Nieuw project"}).click();
  const unique = `Zomer ${project.key} actie`;
  await name.fill(unique);
  // Initials of the words; a number is added only when an earlier run already took them.
  await expect(key).toHaveValue(new RegExp(`^Z${project.key[0]}A\\d*$`));
  const suggested = await key.inputValue();
  await expect(page.getByText(`bv. ${suggested}-0001`)).toBeVisible();
  await page.getByRole("button", {name: "Project maken"}).click();
  await expect(page.getByRole("heading", {level: 1, name: unique})).toBeVisible();
});
