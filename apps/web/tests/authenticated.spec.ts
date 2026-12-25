import {readFile} from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import {expect, test, type Page} from "@playwright/test";

// Signs in through a real authorization code flow (tests/oidc_fixture.py) and walks through the main paths once;
// scripts/test-browser-authenticated.sh starts the issuer, the API and the web preview. Details are in tests/e2e.
const appUrl = "http://127.0.0.1:4174";

async function expectAccessible(page: Page) {
  const result = await new AxeBuilder({page}).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations).toEqual([]);
}

test("OIDC sign-in and persisted project, task and checklist", async ({page}) => {
  test.setTimeout(90_000);
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(appUrl);
  await page.getByRole("button", {name: "Sign in", exact: true}).click();
  await page.waitForURL(/\/w\/[0-9a-f-]+/);
  const workspace = new URL(page.url()).pathname.match(/^\/w\/[^/]+/)![0];

  await page.goto(`${appUrl}${workspace}/projects`);
  await page.getByRole("textbox", {name: "Project name"}).fill("Release rehearsal");
  await page.getByRole("textbox", {name: "Key"}).fill("E2E");
  await page.getByRole("button", {name: "Create project"}).click();
  await expect(page.getByRole("heading", {level: 1, name: "Release rehearsal"})).toBeVisible();
  const project = new URL(page.url()).pathname;

  await page.getByRole("textbox", {name: "Add a task to Backlog"}).fill("Check recovery");
  await page.keyboard.press("Enter");
  await page
    .getByRole("link", {name: /Check recovery/})
    .first()
    .click();
  const drawer = page.getByRole("dialog").or(page.getByRole("complementary")).filter({hasText: "E2E-0001"});
  await drawer.getByRole("tab", {name: /Checklist/}).click();
  await drawer.getByRole("textbox", {name: "New checklist item"}).fill("Restore the database");
  await drawer.getByRole("button", {name: "Add item"}).click();
  await drawer.getByRole("checkbox", {name: "Restore the database"}).click();
  await expect(drawer.getByRole("checkbox", {name: "Restore the database"})).toBeChecked();
  await page.reload();
  await drawer.getByRole("tab", {name: /Checklist/}).click();
  await expect(drawer.getByRole("checkbox", {name: "Restore the database"})).toBeChecked();

  // Import (previewed first) and both downloads.
  await page.goto(`${appUrl}${project}/settings/transfer`);
  const settings = page.getByRole("main");
  await settings.getByRole("textbox", {name: "Import content"}).fill("- [ ] Import a task");
  await settings.getByRole("button", {name: "Preview import"}).click();
  await expect(settings.getByRole("region", {name: "Import preview"}).getByRole("status")).toContainText("1 new");
  await settings.getByRole("button", {name: "Import tasks", exact: true}).click();
  await expect(page.getByText("1 task imported")).toBeVisible();
  const tasksFile = page.waitForEvent("download");
  await settings.getByRole("button", {name: "Download tasks"}).click();
  const snapshot = await tasksFile;
  expect(snapshot.suggestedFilename()).toBe("projectboard-E2E-tasks.json");
  const document = await readFile(await snapshot.path(), "utf8");
  expect(document).toBe(JSON.stringify(JSON.parse(document)));
  const projectFile = page.waitForEvent("download");
  await settings.getByRole("button", {name: "Download complete project"}).click();
  const archive = await projectFile;
  expect(archive.suggestedFilename()).toBe("projectboard-E2E.json");
  const exported = JSON.parse(await readFile(await archive.path(), "utf8"));
  expect(exported).toMatchObject({format: "projectboard-project", schema_version: 1, project: {key: "E2E"}});
  expect(exported.tasks.map((x: {title: string}) => x.title).sort()).toEqual(["Check recovery", "Import a task"]);
  expect(exported.checklist).toEqual([expect.objectContaining({title: "Restore the database", done: true})]);
  await expectAccessible(page);
  await page.goto(appUrl + project);
  await expect(page.getByRole("link", {name: /Import a task/}).first()).toBeVisible();

  await page.goto(`${appUrl}${project}?view=plan`);
  await page.getByText("What waits on what", {exact: true}).click();
  await expect(page.getByText("No task in this project waits on another one.")).toBeVisible();
  await expectAccessible(page);

  // Templates belong to the workspace, repeating one belongs to a project.
  await page.goto(`${appUrl}${workspace}/settings/templates`);
  await page.getByRole("textbox", {name: "Template name"}).fill("Weekly review");
  await page.getByRole("textbox", {name: "Task titles, one per line"}).fill("Review backups");
  await page.getByRole("button", {name: "Create template"}).click();
  await expect(page.getByText("Weekly review").first()).toBeVisible();
  await page.goto(`${appUrl}${project}/settings/repeat`);
  await page.getByText("Repeat a template", {exact: true}).click();
  await page.getByLabel("First time").fill("2030-01-01");
  await page.getByRole("button", {name: "Schedule", exact: true}).click();
  await expect(page.getByText(/every 7 days · next on 1 Jan 2030/)).toBeVisible();
  await expectAccessible(page);

  // A new agent gets only the current project unless the owner says otherwise.
  await page.goto(`${appUrl}${project}/settings/connections`);
  await page.getByRole("button", {name: "Agents", exact: true}).click();
  await page.getByText("Register an agent", {exact: true}).click();
  await page.getByRole("textbox", {name: "OIDC subject"}).fill("fixture-project-agent");
  await expect(page.getByRole("checkbox", {name: "Entire workspace"})).not.toBeChecked();
  await expect(page.getByRole("checkbox", {name: "E2E · Release rehearsal"})).toBeChecked();
  await page.getByRole("button", {name: "Save agent"}).click();
  await expect(page.getByText("fixture-project-agent").first()).toBeVisible();
  await expect(page.getByText("1 project", {exact: true})).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", {name: "Integrations", exact: true}).click();
  const modelForge = page.getByRole("listitem").filter({hasText: "ModelForge"});
  await modelForge.getByRole("button", {name: "Enable", exact: true}).click();
  await expect(modelForge.getByText("Configuration required")).toBeVisible();
  await expect(modelForge.getByRole("button", {name: "Synchronize", exact: true})).toHaveCount(0);

  await page.goto(`${appUrl}${workspace}/board`);
  await expect(page.getByText("Import a task")).toBeVisible();
  await expectAccessible(page);
  for (const path of ["/board", "/projects"]) {
    await page.setViewportSize({width: 390, height: 844});
    await page.goto(appUrl + workspace + path);
    await expect(page.getByRole("heading", {level: 1})).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }

  // Signing out forgets the session in this tab.
  await page.setViewportSize({width: 1440, height: 900});
  await page.goto(`${appUrl}${workspace}/settings/account`);
  await page.getByRole("main").getByRole("button", {name: "Sign out"}).click();
  await expect
    .poll(() =>
      page.evaluate(() => Object.keys(sessionStorage).filter(k => k.startsWith("oidc.user")).length).catch(() => -1),
    )
    .toBe(0);
});
