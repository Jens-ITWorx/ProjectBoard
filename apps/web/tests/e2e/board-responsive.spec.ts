import {expect, test} from "./fixtures";

test("the selected tab matches the visible column after every desktop to mobile change (PB-1801)", async ({
  page,
  signIn,
  wid,
  project,
}) => {
  await page.emulateMedia({reducedMotion: "reduce"});
  await page.addInitScript(() => {
    const scroll = Element.prototype.scrollTo;
    Element.prototype.scrollTo = function (...args: [number, number] | [ScrollToOptions?]) {
      if (this.matches(".board,.column-tabs") && typeof args[0] === "object" && args[0].behavior === "smooth")
        this.setAttribute("data-unwanted-motion", "true");
      Reflect.apply(scroll, this, args);
    };
  });
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  const field = page.getByRole("textbox", {name: "Taak toevoegen aan Backlog"});
  await expect(field).toBeVisible();
  for (const width of [375, 390]) {
    await page.setViewportSize({width, height: 812});
    const tab = page.locator(".column-tabs [aria-current]");
    await expect(tab).toHaveAttribute("data-tab", "backlog");
    await expect(field).toBeInViewport({ratio: 0.95});
    await page.locator('[data-tab="inbox"]').click();
    await expect(tab).toHaveAttribute("data-tab", "inbox");
    await expect(page.locator('.column[data-status="inbox"]')).toBeInViewport({ratio: 0.95});
    await expect(page.locator("[data-unwanted-motion]")).toHaveCount(0);
    await page.setViewportSize({width: 1280, height: 800});
    await expect(page.locator(".column-tabs")).toHaveCount(0);
  }
  await field.press("Escape");
  await expect(field).toHaveCount(0);
});

test("collapse empty columns and clear a search with no results (PB-1801)", async ({
  page,
  signIn,
  wid,
  project,
  api,
}) => {
  await api.post(`/projects/${project.id}/tasks`, {title: "Terugvinden"});
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}`);
  const card = page.getByRole("link", {name: /Terugvinden/});
  await expect(card).toBeVisible();
  const toggle = page.getByRole("button", {name: "Lege kolommen inklappen"});
  await toggle.click();
  await expect(page.locator(".column:not(.folded)")).toHaveCount(1);
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await expect(card).toBeVisible();
  await page.getByRole("searchbox", {name: "Zoek op het bord"}).fill("unmatched");
  await expect(page.getByText("Niets voor deze filters")).toHaveCount(1);
  await page.getByRole("button", {name: "Filters wissen"}).click();
  await expect(card).toBeVisible();
});

test.describe("phone with a fixed navigation bar (PB-1901)", () => {
  test.use({viewport: {width: 375, height: 812}, hasTouch: true, isMobile: true});

  test("scroll to Show more and open the final card above navigation", async ({page, signIn, wid, project, api}) => {
    const path = `/projects/${project.id}/tasks`;
    const ids: string[] = [];
    for (let i = 0; i < 13; i++) ids.push((await api.post<{id: string}>(path, {title: "Afgewerkte taak " + i})).id);
    await api.post(path + "/bulk", {task_ids: ids, status: "done"});
    await signIn();
    await page.goto(`/w/${wid}/p/${project.id}`);
    const column = page.locator('[data-status="done"] .column-body');
    const cards = column.locator("article");
    const nav = page.locator(".bottom-nav");
    await expect(column).toBeInViewport({ratio: 0.95});
    const scrollToEnd = async () => {
      await column.hover();
      await page.mouse.wheel(0, 4000);
      await expect.poll(() => column.evaluate(el => el.scrollHeight - el.scrollTop - el.clientHeight)).toBeLessThan(2);
      expect((await column.boundingBox())!.y + (await column.boundingBox())!.height).toBeLessThanOrEqual(
        (await nav.boundingBox())!.y,
      );
    };
    await expect(cards).toHaveCount(12);
    await scrollToEnd();
    await column.getByRole("button", {name: "Toon nog 1"}).tap();
    await expect(cards).toHaveCount(13);
    await scrollToEnd();
    const last = cards.last();
    const id = await last.getAttribute("data-card-id");
    await last.getByRole("link").tap();
    await expect(page).toHaveURL(new RegExp(id!));
    await expect(page.getByRole("dialog")).toBeVisible();
  });

  test("the empty timeline stays readable and Today recentres after scrolling", async ({
    page,
    signIn,
    wid,
    project,
    api,
  }) => {
    const title = "De volledige titel moet leesbaar blijven wanneer deze taak nog geen deadline heeft gekregen";
    await api.post(`/projects/${project.id}/tasks`, {title});
    await signIn();
    await page.goto(`/w/${wid}/p/${project.id}?view=plan`);
    const timeline = page.locator(".timeline-scroll");
    const empty = page.locator(".timeline-empty");
    const marker = page.locator(".timeline-now");
    const today = page.locator(".timeline-bar").getByRole("button", {name: "Vandaag"});
    await expect(empty).toBeInViewport({ratio: 0.99});
    await timeline.hover();
    await page.mouse.wheel(480, 0);
    await expect(marker).not.toBeInViewport();
    await expect(empty).toBeInViewport({ratio: 0.99});
    await today.tap();
    await expect
      .poll(() => marker.evaluate(el => Math.abs(el.getBoundingClientRect().x - innerWidth / 2)))
      .toBeLessThan(2);
    const link = page.locator(".tray .chip-card a").filter({hasText: title});
    expect(await link.evaluate(el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight)).toBe(
      true,
    );
  });
});
