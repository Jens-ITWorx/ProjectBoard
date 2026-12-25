import AxeBuilder from "@axe-core/playwright";
import {expect, test} from "./fixtures";
import {OWNER} from "./env";

test("one Tab and Enter reach the content; a column is a named list; templates lead with content (PB-1416)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  await api.post(`/projects/${project.id}/tasks`, {title: "Op de backlog"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  await expect(page.getByRole("heading", {level: 1})).toBeVisible();

  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", {name: "Naar de inhoud"});
  await expect(skip).toBeFocused();
  await expect(skip).toBeInViewport();
  await page.keyboard.press("Enter");
  await expect(page.locator("main#content")).toBeFocused();

  // Every column has a name with its count, and holds a list of cards.
  const backlog = page.getByRole("region", {name: "Backlog (1)"});
  await expect(backlog.getByRole("listitem")).toHaveCount(1);
  await expect(page.getByRole("region", {name: "Klaar om te starten (0)"})).toBeVisible();

  // Templates: the content (here the empty state or the list) comes before the form.
  await page.goto(`/w/${wid}/settings/templates`);
  const form = page.getByRole("heading", {name: "Nieuw sjabloon"});
  await expect(form).toBeVisible();
  await expect(page.locator("main .list, main .empty-state").first()).toBeVisible();
  const order = await page.evaluate(() => {
    const heading = [...document.querySelectorAll("h2")].find(h => h.textContent === "Nieuw sjabloon")!;
    const content = document.querySelector("main .list, main .empty-state");
    return content ? !!(content.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING) : null;
  });
  expect(order).toBe(true);
});

test("the sign-in page shows what ProjectBoard is for, in both themes (PB-1701)", async ({page}) => {
  await page.addInitScript(() => localStorage.setItem("pref:lang", "nl"));
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({colorScheme});
    await page.goto("/");
    await expect(page.getByRole("heading", {level: 1, name: "Elk project op zijn plaats."})).toBeVisible();
    await expect(page.getByRole("button", {name: "Aanmelden"})).toBeVisible();
    const result = await new AxeBuilder({page}).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(result.violations).toEqual([]);
  }
});

test("the main screens have no accessibility errors in either theme (PB-1701)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  test.setTimeout(120_000);
  const path = `/projects/${project.id}/tasks`;
  const task = await api.post<{id: string}>(path, {title: "Te laat", priority: "critical", due_date: "2001-01-01"});
  await api.post(path, {title: "Vandaag", priority: "high", status: "in_progress", assignee: OWNER.sub});
  const done = await api.post<{id: string}>(path, {title: "Klaar", priority: "low"});
  await api.post(path + "/bulk", {task_ids: [done.id], status: "done"});
  await signIn();
  const own = `/w/${wid}/p/${project.id}`;
  for (const colorScheme of ["light", "dark"] as const) {
    // Measure the settled screens: entry fades (150-200 ms) would otherwise be caught mid-way and fail contrast.
    await page.emulateMedia({colorScheme, reducedMotion: "reduce"});
    for (const url of [
      `/w/${wid}`,
      `/w/${wid}/projects`,
      `/w/${wid}/settings`,
      own,
      `${own}?view=plan`,
      `${own}?view=table`,
      `${own}/t/${task.id}`,
      `${own}/settings/connections`,
      `${own}/settings/quality`,
    ]) {
      await page.goto(url);
      await expect(page.getByRole("heading", {level: 1})).toBeVisible();
      await expect(page.locator(".skeleton")).toHaveCount(0);
      const result = await new AxeBuilder({page}).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      const found = result.violations.map(
        v => `${v.id}: ${v.nodes.slice(0, 4).map(n => n.html + " " + n.failureSummary)}`,
      );
      expect.soft(found, `${colorScheme} ${url}`).toEqual([]);
    }
  }
});
