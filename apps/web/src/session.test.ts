// @vitest-environment jsdom
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import type {User} from "oidc-client-ts";
import {authSource, callbackKind, createManager, dropOldState, startSession} from "./session";

const HOME = "https://board.example/";
const user = (patch: Partial<User> = {}) =>
  ({access_token: "token", expired: false, profile: {sub: "me"}, state: undefined, ...patch}) as User;

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => void vi.unstubAllGlobals());

describe("startSession", () => {
  const manager = (patch: object = {}) => ({
    signinRedirectCallback: vi.fn(async () => user({state: "/w/one/board?q=x"})),
    getUser: vi.fn(async () => null as User | null),
    signinSilent: vi.fn(async () => null as User | null),
    ...patch,
  });

  it("completes a sign-in and returns to the page it started from", async () => {
    const start = await startSession(manager(), HOME + "?code=1&state=s");
    expect(start).toMatchObject({message: null, returnTo: "/w/one/board?q=x"});
    expect(start.user).not.toBeNull();
  });

  it("explains a refusal of the provider and clears it from the address, keeping the page to return to", async () => {
    const refused = Object.assign(new Error("denied"), {error: "access_denied", state: "/w/one/board"});
    const m = manager({signinRedirectCallback: vi.fn().mockRejectedValue(refused)});
    expect(await startSession(m, HOME + "?error=access_denied&state=s")).toEqual({
      user: null,
      message: {key: "splash.denied"},
      returnTo: "/w/one/board",
    });
  });

  it("does not repeat a failed callback at every reload", async () => {
    const m = manager({
      signinRedirectCallback: vi.fn().mockRejectedValue(new Error("No matching state found in storage")),
    });
    expect(await startSession(m, HOME + "?code=old&state=gone")).toEqual({
      user: null,
      message: {key: "splash.outdated"},
      returnTo: "/",
    });
    m.signinRedirectCallback.mockRejectedValue(new Error("Clock skew"));
    expect((await startSession(m, HOME + "?code=1&state=s")).message).toEqual({text: "Clock skew"});
  });

  it("keeps a session that is already there when an old answer fails", async () => {
    const m = manager({
      signinRedirectCallback: vi.fn().mockRejectedValue(new Error("No matching state found in storage")),
      getUser: vi.fn(async () => user()),
    });
    expect(await startSession(m, HOME + "?code=old&state=gone")).toMatchObject({message: null, returnTo: "/"});
  });

  it("renews an expired session, and leaves other addresses alone", async () => {
    const m = manager({getUser: vi.fn(async () => user({expired: true})), signinSilent: vi.fn(async () => user())});
    const start = await startSession(m, HOME + "w/one/board?error=mine");
    expect(m.signinRedirectCallback).not.toHaveBeenCalled();
    expect(start).toMatchObject({message: null, returnTo: null});
    expect(start.user).not.toBeNull();
  });
});

describe("callbackKind", () => {
  const state = {getItem: (key: string) => (key === "oidc.mine" ? "{}" : null)};
  const own = {framed: false, opener: null};
  it("tells the hidden frame, the sign-in window and an ordinary return apart", () => {
    expect(callbackKind(HOME + "?code=1&state=x", {framed: true, opener: null}, state)).toBe("silent");
    expect(callbackKind(HOME + "?code=1&state=x", {framed: false, opener: {}}, state)).toBe("popup");
    expect(callbackKind(HOME + "?error=access_denied&state=x", {framed: false, opener: {}}, state)).toBe("popup");
    // The app itself can be opened by another page: then the state is in this very window.
    expect(callbackKind(HOME + "?code=1&state=mine", {framed: false, opener: {}}, state)).toBe("redirect");
    expect(callbackKind(HOME + "?code=1&state=x", own, state)).toBe("redirect");
  });
  it("only looks at the address the provider returns to", () => {
    expect(callbackKind(HOME, own, state)).toBeNull();
    expect(callbackKind(HOME + "w/one?code=1", {framed: true, opener: {}}, state)).toBeNull();
  });
});

describe("authSource", () => {
  it("does not make every request wait for a refresh that just failed", async () => {
    let now = 0;
    const signinSilent = vi.fn<() => Promise<User | null>>().mockRejectedValue(new Error("login_required"));
    const source = authSource({getUser: async () => user({expired: true}), signinSilent}, vi.fn(), () => now);
    expect(await source.getToken()).toBeNull();
    expect(await source.refresh()).toBeNull();
    now = 10_000;
    expect(await source.refresh()).toBeNull();
    expect(signinSilent).toHaveBeenCalledTimes(1);
    now = 31_000;
    signinSilent.mockResolvedValue(user({access_token: "fresh"}));
    expect(await source.refresh()).toBe("fresh");
  });
});

describe("sign-in state", () => {
  it("stays in this tab: nothing of it goes to localStorage", async () => {
    const manager = createManager({authority: "https://id.example", clientId: "board"});
    await manager.settings.stateStore.set("s1", "{}");
    expect(sessionStorage.getItem("oidc.s1")).toBe("{}");
    expect(localStorage.length).toBe(0);
    expect(manager.settings.popup_redirect_uri).toBe(location.origin + "/");
  });
  it("clears what earlier versions left in localStorage, and nothing else", () => {
    localStorage.setItem("oidc.a", "{}");
    localStorage.setItem("oidc.b", "{}");
    localStorage.setItem("pref:lang", "nl");
    dropOldState(localStorage);
    expect(Object.keys(localStorage)).toEqual(["pref:lang"]);
  });
});
