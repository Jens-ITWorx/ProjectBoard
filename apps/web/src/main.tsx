import {Component, lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode} from "react";
import {clearTaskDrafts} from "./pages/useTask";
import {createRoot} from "react-dom/client";
import type {User, UserManager} from "oidc-client-ts";
import {BrowserRouter, Navigate, Route, Routes, useLocation, useParams} from "react-router";
import "@fontsource-variable/instrument-sans/wdth.css";
import "./style.css";
import "./app.css";
import {createApiClient} from "./api/client";
import {ApiProvider, createQueryClient} from "./api/react";
import {I18nProvider, initialLanguage, loadCatalog, useI18n} from "./i18n";
import {Button, ToastProvider, Skeleton} from "./ui";
import {applyPreferences} from "./ui/preferences";
import {lastUsed, legacyPath, signInReturn} from "./routes";
import {authSource, callbackKind, createManager, dropOldState, startSession, type Message} from "./session";
import {forgetAccount, forgetVisit} from "./accountData";
import {SessionBanner} from "./SessionBanner";
import {SignIn} from "./SignIn";
import {WorkspaceLayout} from "./shell/Layout";
import {EmptyState} from "./shell/Page";
import {Home} from "./pages/Home";
import {Invite} from "./pages/Invite";
const Overview = lazy(async () => ({default: (await import("./pages/Overview")).Overview}));
const Work = lazy(() => import("./pages/Work"));
import "./polish.css";
const Projects = lazy(async () => ({default: (await import("./pages/Projects")).Projects}));
const BoardPage = lazy(async () => ({default: (await import("./pages/BoardPage")).BoardPage}));
const Settings = lazy(async () => ({default: (await import("./pages/Settings")).Settings}));
const projectPage = () => import("./pages/ProjectPage");
const ProjectGuard = lazy(async () => ({default: (await projectPage()).ProjectGuard}));
const ProjectPage = lazy(async () => ({default: (await projectPage()).ProjectPage}));
const ProjectSettings = lazy(async () => ({default: (await import("./pages/ProjectSettings")).ProjectSettings}));

/** An address from before PB-1701: open what took its place. A task that was open (?task=) opens on the board. */
function Moved({from}: {from: string}) {
  const {wid = "", pid, tid} = useParams();
  const task = new URLSearchParams(useLocation().search).get("task");
  const target = legacyPath(wid, task && !pid ? "inbox" : from, pid, tid);
  return <Navigate to={target + (task && !pid ? "?task=" + encodeURIComponent(task) : "")} replace />;
}

const OLD_PAGES = ["inbox", "focus", "mine", "portfolio", "templates"];
const OLD_PROJECT_PAGES = [
  "roadmap",
  "verification",
  "verification/t/:tid",
  "repositories",
  "agents",
  "integrations",
  "activity",
];

class RouteBoundary extends Component<{children: ReactNode; message: string; reload: string}> {
  state = {failed: false};
  static getDerivedStateFromError() {
    return {failed: true};
  }
  render() {
    if (this.state.failed)
      return (
        <main className="app">
          <p role="alert">{this.props.message}</p>
          <Button onClick={() => location.reload()}>{this.props.reload}</Button>
        </main>
      );
    return this.props.children;
  }
}

const authority = import.meta.env.VITE_OIDC_ISSUER;
const clientId = import.meta.env.VITE_OIDC_CLIENT_ID;
const manager = authority && clientId ? createManager({authority, clientId}) : null;

function here() {
  return location.pathname + location.search + location.hash;
}

function signIn(m: UserManager) {
  // Return to the current location (deep link) after the provider redirects back.
  return m.signinRedirect({state: signInReturn(here())});
}

function displayName(user: User) {
  const p = user.profile;
  return String(p.preferred_username ?? p.name ?? p.email ?? p.sub);
}

type SignOut = {onSignOut: () => void; onForget: () => void};
function AppRoutes({user, account, onSignOut, onForget}: {user: string; account: string} & SignOut) {
  const {t} = useI18n();
  const notFound = <EmptyState title={t("app.notFound")} action={{to: "/", label: t("app.goHome")}} />;
  return (
    <RouteBoundary message={t("app.pageFailed")} reload={t("app.reload")}>
      <Suspense fallback={<Skeleton lines={4} />}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/invite" element={<Invite />} />
          <Route path="/w/:wid" element={<WorkspaceLayout account={account} user={user} onSignOut={onSignOut} />}>
            <Route index element={<Overview />} />
            <Route path="work" element={<Work />} />
            <Route path="board" element={<BoardPage />} />
            <Route path="projects" element={<Projects />} />
            <Route path="settings/:tab?" element={<Settings user={user} onSignOut={onSignOut} onForget={onForget} />} />
            {OLD_PAGES.map(old => (
              <Route key={old} path={old} element={<Moved from={old} />} />
            ))}
            <Route path="p/:pid" element={<ProjectGuard />}>
              <Route index element={<ProjectPage />} />
              <Route path="t/:tid" element={<ProjectPage />} />
              <Route path="settings/:tab?" element={<ProjectSettings />} />
              <Route path="settings/:tab/t/:tid" element={<ProjectSettings />} />
              {OLD_PROJECT_PAGES.map(old => (
                <Route key={old} path={old} element={<Moved from={old.split("/")[0]} />} />
              ))}
            </Route>
            <Route path="*" element={notFound} />
          </Route>
          <Route path="*" element={notFound} />
        </Routes>
      </Suspense>
    </RouteBoundary>
  );
}

function App() {
  const [state, setState] = useState<"loading" | "signedOut" | "signedIn">("loading");
  const {t} = useI18n();
  // A catalog key, or a raw error text from the identity provider.
  const [message, setMessage] = useState<Message | null>({key: manager ? "splash.wait" : "app.oidcMissing"});
  const [user, setUser] = useState("");
  const [account, setAccount] = useState("");
  const [expired, setExpired] = useState(false);
  const queryClient = useMemo(() => createQueryClient(), []);
  const client = useMemo(() => (manager ? createApiClient(authSource(manager, () => setExpired(true))) : null), []);
  // For the listener below, which outlives the render that added it.
  const shown = useRef({account, expired});
  useEffect(() => {
    shown.current = {account, expired};
  });

  useEffect(() => {
    if (!manager) return;
    const show = (u: User) => {
      const before = shown.current;
      if (before.account && before.account !== u.profile.sub) {
        // Someone else signed in from the banner: nothing of the previous person may stay on screen.
        clearTaskDrafts();
        queryClient.clear();
      } else if (before.expired) void queryClient.invalidateQueries();
      setExpired(false);
      setUser(displayName(u));
      setAccount(u.profile.sub);
    };
    manager.events.addUserLoaded(show);
    startSession(manager, location.href)
      .then(start => {
        if (start.returnTo !== null) history.replaceState(null, "", start.returnTo);
        if (start.user) show(start.user);
        setState(start.user ? "signedIn" : "signedOut");
        setMessage(start.message);
      })
      .catch(e => setMessage({text: String(e instanceof Error ? e.message : e)}));
    return () => manager.events.removeUserLoaded(show);
  }, [queryClient]);

  function signOut() {
    clearTaskDrafts();
    queryClient.clear();
    lastUsed.clear();
    forgetVisit();
    if (!manager) return;
    // End the session at the identity provider; fall back to forgetting it locally.
    manager.signoutRedirect().catch(() => manager.removeUser().then(() => location.assign("/")));
  }
  function forget() {
    forgetAccount(account);
    signOut();
  }

  if (state === "signedIn" && client) {
    return (
      <>
        {expired && manager && (
          <SessionBanner onWindow={() => manager.signinPopup()} onRedirect={() => void signIn(manager)} />
        )}
        <BrowserRouter>
          <ApiProvider client={client} queryClient={queryClient}>
            <ToastProvider>
              <AppRoutes key={account} account={account} user={user} onSignOut={signOut} onForget={forget} />
            </ToastProvider>
          </ApiProvider>
        </BrowserRouter>
      </>
    );
  }
  const failed = !!message && "text" in message;
  return (
    <SignIn
      busy={!!manager && state === "loading" && !failed}
      message={message && ("key" in message ? t(message.key) : t("splash.failed", {reason: message.text}))}
      onSignIn={
        manager && (state === "signedOut" || failed)
          ? () => void signIn(manager).catch(e => setMessage({text: String(e)}))
          : undefined
      }
    />
  );
}

async function start() {
  if (manager) {
    const view = {framed: window.parent !== window, opener: window.opener as unknown};
    const kind = callbackKind(location.href, view, sessionStorage);
    // These windows only pass the provider's answer on to the page that opened them.
    if (kind === "silent") return void manager.signinSilentCallback().catch(() => {});
    // Without its opener (closed meanwhile) this window becomes the app itself.
    if (
      kind === "popup" &&
      (await manager.signinPopupCallback().then(
        () => true,
        () => false,
      ))
    )
      return;
    dropOldState(localStorage);
  }
  applyPreferences();
  const render = () =>
    createRoot(document.getElementById("root")!).render(
      <I18nProvider>
        <App />
      </I18nProvider>,
    );
  // Only the language on screen loads at startup; render once it is there, so no key shows instead of its text.
  loadCatalog(initialLanguage())
    .catch(() => loadCatalog("en"))
    .then(render, render);
  if ("serviceWorker" in navigator && import.meta.env.PROD) navigator.serviceWorker.register("/sw.js").catch(() => {});
}

void start();
