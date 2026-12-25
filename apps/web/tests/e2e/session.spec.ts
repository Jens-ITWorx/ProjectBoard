// Signing in and staying signed in (PB-2103). The test provider only publishes keys, so these tests play its other
// parts themselves: the sign-in page and the token request.
import type {BrowserContext, Page} from "@playwright/test";
import {OWNER} from "./env";
import {expect, test} from "./fixtures";
import {ISSUER, mintToken, session} from "./oidc.mjs";

/** The provider without a session of its own: it signs nobody in silently, and `person` is what happens on its page. */
async function provider(context: BrowserContext, person: "signs in" | "refuses" | "closes the window") {
  const cors = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"};
  await context.route(ISSUER + "/**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/openid-configuration"))
      return route.fulfill({
        headers: cors,
        json: {
          issuer: ISSUER,
          authorization_endpoint: ISSUER + "/authorize",
          token_endpoint: ISSUER + "/token",
          jwks_uri: ISSUER + "/jwks.json",
        },
      });
    if (url.pathname === "/token") {
      const {token} = mintToken(OWNER.sub, OWNER.name);
      return route.fulfill({
        headers: cors,
        json: {access_token: token, id_token: token, token_type: "Bearer", expires_in: 3600, scope: "openid profile"},
      });
    }
    if (url.pathname !== "/authorize") return route.fulfill({status: 404});
    const silent = url.searchParams.get("prompt") === "none";
    if (!silent && person === "closes the window")
      return route.fulfill({contentType: "text/html", body: "<script>window.close()</script>"});
    const back = new URL(url.searchParams.get("redirect_uri")!);
    back.searchParams.set("state", url.searchParams.get("state")!);
    if (silent) back.searchParams.set("error", "login_required");
    else if (person === "refuses") back.searchParams.set("error", "access_denied");
    else back.searchParams.set("code", "e2e");
    return route.fulfill({
      contentType: "text/html",
      body: `<script>location.replace(${JSON.stringify(back.href)})</script>`,
    });
  });
}

/** The access token runs out while the page is open. */
async function expire(page: Page) {
  const {key, value} = session(OWNER.sub, OWNER.name);
  const ended = JSON.stringify({...JSON.parse(value), expires_at: Math.floor(Date.now() / 1000) - 60});
  await page.evaluate(([k, v]) => sessionStorage.setItem(k, v), [key, ended]);
}

test("an expired session keeps what you typed, and signing in again goes on from there", async ({
  page,
  context,
  signIn,
  wid,
  project,
  api,
}) => {
  await provider(context, "signs in");
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}?view=table`);
  const field = page.getByRole("textbox", {name: "Nieuwe taak"});
  await field.fill("Niet verliezen");
  await expire(page);
  await field.press("Enter");

  const banner = page.getByRole("alert").filter({hasText: "Je sessie is verlopen."});
  await expect(banner).toBeVisible();
  await expect(field).toHaveValue("Niet verliezen");
  expect(await api.get<unknown[]>(`/projects/${project.id}/tasks`)).toEqual([]);

  const opened = context.waitForEvent("page");
  await banner.getByRole("button", {name: "Opnieuw aanmelden"}).click();
  const window = await opened;
  await expect(banner).toHaveCount(0);
  await expect.poll(() => window.isClosed()).toBe(true);
  await expect(field).toHaveValue("Niet verliezen");
  await field.press("Enter");
  await expect(page.getByRole("link", {name: "Niet verliezen"})).toBeVisible();
});

test("without a sign-in window the page stays and offers to sign in there", async ({
  page,
  context,
  signIn,
  wid,
  project,
}) => {
  await provider(context, "closes the window");
  await signIn();
  await page.goto(`/w/${wid}/p/${project.id}?view=table`);
  const field = page.getByRole("textbox", {name: "Nieuwe taak"});
  await field.fill("Niet verliezen");
  await expire(page);
  await field.press("Enter");
  const banner = page.getByRole("alert").filter({hasText: "Je sessie is verlopen."});
  await expect(banner.getByRole("button", {name: "In dit venster aanmelden"})).toHaveCount(0);
  await banner.getByRole("button", {name: "Opnieuw aanmelden"}).click();
  await expect(banner.getByRole("button", {name: "In dit venster aanmelden"})).toBeVisible();
  await expect(field).toHaveValue("Niet verliezen");
});

test("a refused sign-in says so once and keeps the page you wanted", async ({page, context, wid}) => {
  await provider(context, "refuses");
  await page.addInitScript(() => localStorage.setItem("pref:lang", "nl"));
  await page.goto(`/w/${wid}/board`);
  const signIn = page.getByRole("button", {name: "Aanmelden", exact: true});
  await signIn.click();
  const refused = page.getByText("Het aanmelden is geannuleerd of geweigerd.");
  await expect(refused).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/w/${wid}/board$`));
  // Nothing of the sign-in stays behind, and a reload does not repeat the message.
  expect(await page.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith("oidc.")))).toEqual([]);
  await page.reload();
  await expect(signIn).toBeEnabled();
  await expect(refused).toHaveCount(0);
});

test("an outdated sign-in link asks to sign in again and leaves a clean address", async ({page}) => {
  await page.addInitScript(() => localStorage.setItem("pref:lang", "nl"));
  await page.goto("/?code=old&state=gone");
  await expect(page.getByText("Deze aanmelding is niet meer geldig. Meld je opnieuw aan.")).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
});
