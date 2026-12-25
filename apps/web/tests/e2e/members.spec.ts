import {BASE_URL} from "./env";
import {expect, test, toast} from "./fixtures";
import {session} from "./oidc.mjs";

test("an owner invites someone by link, who joins as admin and can review", async ({
  page,
  browser,
  signIn,
  wid,
  api,
}) => {
  await signIn();
  await page.goto(`/w/${wid}/settings/members`);
  await page.getByRole("combobox", {name: "Rol", exact: true}).first().selectOption("admin");
  const label = "Nieuwe collega " + Date.now();
  await page.getByRole("textbox", {name: "Voor wie (optioneel)"}).fill(label);
  await page.getByRole("button", {name: "Uitnodigingslink maken"}).click();
  const link = await page.getByRole("textbox", {name: "Uitnodigingslink"}).inputValue();
  expect(link).toMatch(/\/invite#[\w-]{40,}$/);
  await expect(page.getByRole("listitem").filter({hasText: label})).toBeVisible();

  // The newcomer signs in for the first time with the link.
  const newcomer = {sub: "e2e-new-" + Date.now(), name: "Nina Nieuw"};
  const other = await browser.newContext({baseURL: BASE_URL});
  const {key, value} = session(newcomer.sub, newcomer.name);
  await other.addInitScript(
    ([k, v]) => {
      sessionStorage.setItem(k, v);
      localStorage.setItem("pref:lang", "nl");
    },
    [key, value],
  );
  const second = await other.newPage();
  await second.goto(link.replace(/^https?:\/\/[^/]+/, ""));
  await expect(second.getByText(/Je bent uitgenodigd voor .+ als Beheerder\./)).toBeVisible();
  await second.getByRole("button", {name: "Uitnodiging aanvaarden"}).click();
  await expect(second).toHaveURL(new RegExp(`/w/${wid}`));
  await expect(toast(second, "Welkom in")).toBeVisible();
  await other.close();

  // The owner sees the new admin by name; the invitation is used up.
  const members = await api.get<{subject: string; role: string; name: string}[]>(`/workspaces/${wid}/planning-members`);
  expect(members.find(m => m.subject === newcomer.sub)).toMatchObject({role: "admin", name: "Nina Nieuw"});
  await page.reload();
  await expect(page.getByRole("combobox", {name: "Rol van Nina Nieuw"}).first()).toHaveValue("admin");
  await expect(page.getByRole("listitem").filter({hasText: label})).toHaveCount(0);
});
