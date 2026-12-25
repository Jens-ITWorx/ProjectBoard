import {expect, test} from "./fixtures";

test("PB-1803 focus, imported source and narrow task tabs", async ({api, page, signIn, project, wid}) => {
  const header =
    "Roadmap ID: PB-0305\nRoadmap phase: 0.3\nRecorded roadmap status: backlog\nSource: planning/tasks.json at " +
    "c".repeat(40);
  const description = header + "\n\nBelangrijk werk";
  const task = await api.post<{id: string}>(`/projects/${project.id}/tasks`, {title: "Inspectie", description});
  await signIn();
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(`/w/${wid}/p/${project.id}/t/${task.id}`);
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Belangrijk werk")).toBeVisible();
  await expect(drawer.locator("pre")).toBeHidden();
  await drawer.getByText(/Herkomst/).click();
  await expect(drawer.locator("pre")).toContainText("planning/tasks.json");
  const focus = drawer.getByRole("button", {name: "Focusmodus"});
  await focus.click();
  await expect(focus).toHaveAttribute("aria-pressed", "true");
  await expect(drawer).not.toHaveClass(/docked/);
  await focus.click();
  await expect(drawer).toHaveClass(/docked/);
  await page.setViewportSize({width: 320, height: 640});
  const tabs = drawer.getByRole("tablist");
  await expect(tabs.getByRole("tab")).toHaveCount(6);
  await expect.poll(() => tabs.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  await expect.poll(() => tabs.evaluate(el => el.clientHeight)).toBeLessThan(108);
  await drawer.getByRole("button", {name: "Beschrijving bewerken"}).click();
  await expect(drawer.getByRole("textbox", {name: "Beschrijving"})).toHaveValue(description);
});

test("PB-1903 waits for initial readiness and distinguishes imported completion from proof", async ({
  page,
  api,
  project,
  wid,
  signIn,
}) => {
  const task = await api.post<{id: string}>(`/projects/${project.id}/tasks`, {title: "Historiek"});
  const path = `/projects/${project.id}/tasks/${task.id}`;
  await signIn();
  let release!: () => void;
  const gate = new Promise<void>(resolve => {
    release = resolve;
  });
  await page.route("**" + path, async route => {
    const response = await route.fetch();
    await route.fulfill({response, json: {...(await response.json()), status: "done", historical_done: true}});
  });
  await page.route("**" + path + "/details", async route => {
    const response = await route.fetch();
    const data = await response.json();
    await gate;
    await route.fulfill({
      response,
      json: {...data, readiness: {...data.readiness, can_finish: false, unverified_criteria: 2}},
    });
  });
  await page.setViewportSize({width: 375, height: 812});
  await page.goto(`/w/${wid}/p/${project.id}/t/${task.id}`);
  const drawer = page.getByRole("dialog", {name: /Historiek/});
  try {
    await expect(drawer.locator(".skeleton")).toBeVisible();
    await expect(drawer.getByRole("textbox", {name: "Titel"})).toHaveCount(0);
  } finally {
    release();
  }
  await expect(drawer.getByText("Geïmporteerd als klaar")).toBeVisible();
  await drawer.getByRole("button", {name: /2 acceptatiecriteria/}).click();
  await expect(drawer.getByRole("tab", {name: /Verificatie/})).toHaveAttribute("aria-selected", "true");
});
