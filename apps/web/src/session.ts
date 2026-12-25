// Signing in and staying signed in, apart from the screen in main.tsx so it can be tested.
import {UserManager, WebStorageStateStore, type User} from "oidc-client-ts";
import {onceAtATime, type AuthSource} from "./api/client";
import type {MessageKey} from "./i18n/core";
import {signInReturn} from "./routes";

type Provider = {authority: string; clientId: string};
type Read = Pick<Storage, "getItem">;
/** Where oidc-client-ts keeps the state of a sign-in that is under way. */
const STATE_PREFIX = "oidc.";
/** After a failed silent refresh, later requests do not each wait for another attempt. */
const REFRESH_PAUSE = 30_000;

export function createManager({authority, clientId}: Provider): UserManager {
  const home = location.origin + "/";
  // Session and sign-in state live in this tab only: the state holds the address to return to, invitations included.
  const store = () => new WebStorageStateStore({store: sessionStorage});
  return new UserManager({
    authority,
    client_id: clientId,
    redirect_uri: home,
    post_logout_redirect_uri: home,
    // Silent renew loads the app in a hidden iframe and signing in again opens it in a small window; main.tsx
    // completes both there without rendering.
    silent_redirect_uri: home,
    popup_redirect_uri: home,
    automaticSilentRenew: true,
    response_type: "code",
    scope: "openid profile",
    userStore: store(),
    stateStore: store(),
  });
}

/** Sign-ins that were broken off used to leave their state in localStorage. */
export function dropOldState(store: Pick<Storage, "length" | "key" | "removeItem">) {
  const old = Array.from({length: store.length}, (_, i) => store.key(i)).filter(key => key?.startsWith(STATE_PREFIX));
  for (const key of old) store.removeItem(key!);
}

/** The provider's answer, on the only address it returns to. */
function answer(href: string): URLSearchParams | null {
  const {pathname, searchParams} = new URL(href);
  return pathname === "/" && (searchParams.has("code") || searchParams.has("error")) ? searchParams : null;
}

/**
 * Which kind of window this is, when the provider has just sent it back. A sign-in window opened by the app holds no
 * state of its own: the page that opened it does.
 */
export function callbackKind(
  href: string,
  view: {framed: boolean; opener: unknown},
  state: Read,
): "silent" | "popup" | "redirect" | null {
  const params = answer(href);
  if (!params) return null;
  if (view.framed) return "silent";
  return view.opener && params.has("state") && !state.getItem(STATE_PREFIX + params.get("state"))
    ? "popup"
    : "redirect";
}

export type Message = {key: MessageKey} | {text: string};
export type Start = {user: User | null; message: Message | null; returnTo: string | null};

/**
 * Reads the session at startup. After a callback `returnTo` replaces the address in every case: with the provider's
 * answer left in it, each reload would repeat the error.
 */
export async function startSession(
  manager: Pick<UserManager, "signinRedirectCallback" | "getUser" | "signinSilent">,
  href: string,
): Promise<Start> {
  let message: Message | null = null;
  let returnTo: string | null = null;
  if (answer(href)) {
    try {
      const user = await manager.signinRedirectCallback(href);
      return {user, message: null, returnTo: signInReturn(user.state)};
    } catch (error) {
      const failed = error as {error?: unknown; state?: unknown; message?: unknown} | null;
      returnTo = signInReturn(failed?.state);
      message =
        failed?.error === "access_denied"
          ? {key: "splash.denied"}
          : /^No (matching )?state/.test(String(failed?.message))
            ? {key: "splash.outdated"}
            : {text: String(failed?.message ?? error)};
    }
  }
  // A failed answer says nothing about a session that is already here (an old link, or going back in history).
  let user = await manager.getUser();
  if (user?.expired) user = await manager.signinSilent().catch(() => null);
  return user && !user.expired ? {user, message: null, returnTo} : {user: null, message, returnTo};
}

export function authSource(
  manager: Pick<UserManager, "getUser" | "signinSilent">,
  onExpired: () => void,
  now: () => number = Date.now,
): AuthSource {
  let failedAt = -Infinity;
  return {
    getToken: async () => {
      const user = await manager.getUser();
      return user && !user.expired ? user.access_token : null;
    },
    refresh: onceAtATime(async () => {
      if (now() - failedAt < REFRESH_PAUSE) return null;
      const token = await manager.signinSilent().then(
        user => user?.access_token ?? null,
        () => null,
      );
      if (!token) failedAt = now();
      return token;
    }),
    onExpired,
  };
}
