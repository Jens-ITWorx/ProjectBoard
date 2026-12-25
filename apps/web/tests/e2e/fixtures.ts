// Shared E2E fixtures: a signed-in page (Dutch UI, as people use it) and a small API client for test data.
import {test as base, expect, type APIRequestContext, type Page} from "@playwright/test";
import {mintToken, session} from "./oidc.mjs";
import {BASE_URL, OWNER} from "./env";

type User = {sub: string; name: string};
export type Api = {
  get: <T>(path: string, as?: User) => Promise<T>;
  post: <T>(path: string, body?: unknown, as?: User) => Promise<T>;
};
type Project = {id: string; key: string; name: string};

function client(request: APIRequestContext): Api {
  const call = async <T>(method: string, path: string, body: unknown, as: User): Promise<T> => {
    const res = await request.fetch(BASE_URL + "/api/v1" + path, {
      method,
      data: body,
      // Fixture requests can be minutes apart on CI. Do not reuse a server-expired socket.
      headers: {Authorization: "Bearer " + mintToken(as.sub, as.name).token, Connection: "close"},
    });
    expect(res.ok(), `${method} ${path} -> ${res.status()} ${await res.text()}`).toBeTruthy();
    return (res.status() === 204 ? null : await res.json()) as T;
  };
  return {
    get: (path, as = OWNER) => call("GET", path, undefined, as),
    post: (path, body, as = OWNER) => call("POST", path, body ?? {}, as),
  };
}

export const test = base.extend<{api: Api; wid: string; project: Project; signIn: (user?: User) => Promise<void>}>({
  wid: async ({}, use) => use(process.env.E2E_WID!),
  api: async ({request}, use) => use(client(request)),
  // Every test gets its own project, so tests never see each other's tasks.
  project: async ({api, wid}, use) => {
    const key =
      "E" +
      Math.random()
        .toString(36)
        .slice(2, 7)
        .toUpperCase()
        .replace(/[^A-Z0-9]/g, "X");
    await use(await api.post<Project>(`/workspaces/${wid}/projects`, {name: "E2E " + key, key}));
  },
  signIn: async ({page}, use) =>
    use(async (user = OWNER) => {
      const {key, value} = session(user.sub, user.name);
      await page.addInitScript(
        ([k, v]) => {
          sessionStorage.setItem(k, v);
          localStorage.setItem("pref:lang", "nl");
        },
        [key, value],
      );
    }),
});
export {expect};

/** A toast with this text (screen-reader announcements elsewhere on the page may repeat it). */
export const toast = (page: Page, text: string) => page.locator(".toasts .toast").filter({hasText: text});
