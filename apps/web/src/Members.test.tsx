// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import type {ReactNode} from "react";
import {MemoryRouter, Route, Routes} from "react-router";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {ApiError, type ApiClient} from "./api/client";
import {ApiProvider, createQueryClient, keys} from "./api/react";
import {I18nProvider} from "./i18n";
import {Invite} from "./pages/Invite";
import {Members} from "./pages/Members";
import {ToastProvider} from "./ui";

afterEach(cleanup);
beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false;
  };
});

const member = (subject: string, name: string, role: string) => ({
  subject,
  name,
  role,
  display_name: name,
  kind: "member",
});
const MEMBERS = [member("alice", "Alice Peeters", "owner"), member("bob", "Bob Janssens", "member")];

function setup(node: ReactNode, routes: Record<string, unknown> = {}, path = "/") {
  const all: Record<string, unknown> = {
    "/me": {subject: "alice"},
    "/workspaces/w1/planning-members": MEMBERS,
    "/workspaces/w1/invitations": [],
    ...routes,
  };
  const get = vi.fn(async (p: string) => {
    if (!(p in all)) throw new Error("unexpected GET " + p);
    if (all[p] instanceof Error) throw all[p];
    return all[p];
  });
  const post = vi.fn(async (p: string, body?: unknown) => {
    const answer = all["POST " + p];
    if (answer instanceof Error) throw answer;
    return typeof answer === "function" ? answer(body) : (answer ?? {});
  });
  const put = vi.fn(async () => ({}));
  const del = vi.fn(async () => undefined);
  const client = {get, post, put, del} as unknown as ApiClient;
  const qc = createQueryClient();
  qc.setDefaultOptions({queries: {retry: false}});
  render(
    <MemoryRouter initialEntries={[path]}>
      <I18nProvider initial="nl">
        <ApiProvider client={client} queryClient={qc}>
          <ToastProvider>
            <Routes>
              <Route path="/" element={node} />
              <Route path="/w/:wid" element={<p>workspace geopend</p>} />
            </Routes>
          </ToastProvider>
        </ApiProvider>
      </I18nProvider>
    </MemoryRouter>,
  );
  return {get, post, put, del, qc};
}

describe("members (PB-1402)", () => {
  it("lets an owner change a role and remove someone, but not touch themselves as last owner", async () => {
    const {put, del} = setup(<Members wid="w1" myRole="owner" />);
    const role = await screen.findByRole("combobox", {name: "Rol van Bob Janssens"});
    expect(screen.queryByRole("combobox", {name: "Rol van Alice Peeters"})).toBeNull();
    fireEvent.change(role, {target: {value: "admin"}});
    await waitFor(() => expect(put).toHaveBeenCalledWith("/workspaces/w1/members/bob", {role: "admin"}));
    fireEvent.click(screen.getByRole("button", {name: "Bob Janssens verwijderen"}));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", {name: "Verwijderen"}));
    await waitFor(() => expect(del).toHaveBeenCalledWith("/workspaces/w1/members/bob"));
  });

  it("does not offer the owner role to admins, nor controls for owners", async () => {
    setup(<Members wid="w1" myRole="admin" />, {
      "/me": {subject: "bob"},
      "/workspaces/w1/planning-members": [
        MEMBERS[0],
        member("bob", "Bob Janssens", "admin"),
        member("carol", "Carol", "viewer"),
      ],
    });
    const role = await screen.findByRole("combobox", {name: "Rol van Carol"});
    expect(within(role).queryByRole("option", {name: "Eigenaar"})).toBeNull();
    expect(screen.queryByRole("combobox", {name: "Rol van Alice Peeters"})).toBeNull();
    expect(screen.queryByRole("button", {name: "Alice Peeters verwijderen"})).toBeNull();
  });

  it("is read-only for members and explains the roles", async () => {
    setup(<Members wid="w1" myRole="member" />);
    await screen.findByText("Bob Janssens");
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", {name: "Uitnodigingslink maken"})).toBeNull();
    expect(screen.getByText("Alleen eigenaars en beheerders kunnen leden wijzigen.")).toBeTruthy();
    expect(screen.getByText("Wat mag elke rol?")).toBeTruthy();
  });

  it("does not offer role changes or invitations until the current identity is confirmed", async () => {
    let resolve!: (value: {subject: string}) => void;
    const profile = new Promise<{subject: string}>(done => {
      resolve = done;
    });
    const roster = [...MEMBERS, member("carol", "Carol", "owner")];
    const {put, post} = setup(<Members wid="w1" myRole="owner" />, {
      "/me": profile,
      "/workspaces/w1/planning-members": roster,
    });
    await screen.findByText("Bob Janssens");
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", {name: "Uitnodigingslink maken"})).toBeNull();
    await act(async () => resolve({subject: "alice"}));
    expect(await screen.findByRole("combobox", {name: "Rol van Bob Janssens"})).toBeTruthy();
    expect(screen.queryByRole("combobox", {name: "Rol van Alice Peeters"})).toBeNull();
    expect(put).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
  });

  it("limits controls after a server-confirmed role downgrade even when the shell still says owner", async () => {
    setup(<Members wid="w1" myRole="owner" />, {
      "/workspaces/w1/planning-members": [
        member("alice", "Alice Peeters", "admin"),
        member("bob", "Bob Janssens", "owner"),
        member("carol", "Carol", "viewer"),
      ],
    });
    const role = await screen.findByRole("combobox", {name: "Rol van Carol"});
    expect(within(role).queryByRole("option", {name: "Eigenaar"})).toBeNull();
    expect(screen.queryByRole("combobox", {name: "Rol van Bob Janssens"})).toBeNull();
  });

  it("retains a read-only roster after transient failure, then withdraws it after access denial", async () => {
    const {qc, get} = setup(<Members wid="w1" myRole="owner" />);
    await screen.findByRole("combobox", {name: "Rol van Bob Janssens"});
    const original = get.getMockImplementation()!;
    get.mockImplementation(async p => {
      if (p === "/workspaces/w1/planning-members") throw new ApiError(503, null, "Unavailable");
      return original(p);
    });
    await act(async () => {
      await qc.invalidateQueries({queryKey: keys.workspace("w1", "members")});
    });
    await screen.findByText("Je ziet de laatst geladen ledenlijst. Ledenbeheer is tijdelijk niet beschikbaar.");
    expect(screen.getByText("Bob Janssens")).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", {name: "Uitnodigingslink maken"})).toBeNull();
    get.mockImplementation(async p => {
      if (p === "/workspaces/w1/planning-members") throw new ApiError(403, null, "Denied");
      return original(p);
    });
    fireEvent.click(screen.getByRole("button", {name: "Opnieuw proberen"}));
    await waitFor(() => expect(screen.queryByText("Bob Janssens")).toBeNull());
    get.mockImplementation(original);
    fireEvent.click(screen.getByRole("button", {name: "Opnieuw proberen"}));
    expect(await screen.findByRole("combobox", {name: "Rol van Bob Janssens"})).toBeTruthy();
  });
  it("offers a profile retry without enabling management on a failed identity check", async () => {
    const {get} = setup(<Members wid="w1" myRole="owner" />, {"/me": new ApiError(503, null, "Unavailable")});
    await screen.findByText("Bob Janssens");
    const retry = await screen.findByRole("button", {name: "Opnieuw proberen"});
    expect(screen.queryByRole("button", {name: "Uitnodigingslink maken"})).toBeNull();
    expect(get).not.toHaveBeenCalledWith("/workspaces/w1/invitations", expect.anything());
    const original = get.getMockImplementation()!;
    get.mockImplementation(async p => (p === "/me" ? {subject: "alice"} : original(p)));
    fireEvent.click(retry);
    expect(await screen.findByRole("button", {name: "Uitnodigingslink maken"})).toBeTruthy();
  });

  it("does not offer human-only management to an agent identity", async () => {
    setup(<Members wid="w1" myRole="owner" />, {
      "/workspaces/w1/planning-members": [{...MEMBERS[0], kind: "agent"}, MEMBERS[1]],
    });
    await screen.findByText("Bob Janssens");
    expect(screen.queryByRole("button", {name: "Uitnodigingslink maken"})).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("makes an invitation link once and shows it with its expiry", async () => {
    const created = {
      id: "i1",
      role: "admin",
      label: "Bob",
      created_by: "alice",
      created_at: "2026-12-11T10:00:00Z",
      expires_at: "2026-12-18T10:00:00Z",
      expired: false,
      token: "tok_" + "a".repeat(40),
    };
    const {post} = setup(<Members wid="w1" myRole="owner" />, {"POST /workspaces/w1/invitations": created});
    await screen.findByText("Bob Janssens");
    fireEvent.change(screen.getAllByRole("combobox", {name: "Rol"})[0], {target: {value: "admin"}});
    fireEvent.change(screen.getByRole("textbox", {name: "Voor wie (optioneel)"}), {target: {value: "Bob"}});
    fireEvent.click(screen.getByRole("button", {name: "Uitnodigingslink maken"}));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/workspaces/w1/invitations", {role: "admin", label: "Bob"}));
    const link = (await screen.findByRole("textbox", {name: "Uitnodigingslink"})) as HTMLInputElement;
    expect(link.value).toBe(`${location.origin}/invite#${created.token}`);
    expect(screen.getByText(/Werkt één keer, tot 18 dec/)).toBeTruthy();
  });
});

describe("invite page (PB-1402)", () => {
  const token = "t".repeat(43);

  it("shows workspace and role, accepts and opens the workspace", async () => {
    location.hash = "#" + token;
    const {post} = setup(<Invite />, {
      "POST /invitations/preview": {
        workspace: "Team",
        role: "admin",
        label: "Bob",
        expires_at: "2026-12-18T10:00:00Z",
        member: false,
      },
      "POST /invitations/accept": {workspace_id: "w9", role: "admin"},
    });
    expect(await screen.findByText("Je bent uitgenodigd voor Team als Beheerder.")).toBeTruthy();
    expect(post).toHaveBeenCalledWith("/invitations/preview", {token});
    fireEvent.click(screen.getByRole("button", {name: "Uitnodiging aanvaarden"}));
    expect(await screen.findByText("workspace geopend")).toBeTruthy();
    expect(post).toHaveBeenCalledWith("/invitations/accept", {token});
  });

  it("says plainly when a link is no longer valid", async () => {
    location.hash = "#" + token;
    setup(<Invite />, {
      "POST /invitations/preview": new ApiError(404, "This invitation is no longer valid", "Not found"),
    });
    expect(await screen.findByText(/Deze uitnodiging is niet meer geldig/)).toBeTruthy();
    expect(screen.queryByRole("button", {name: "Uitnodiging aanvaarden"})).toBeNull();
  });

  it("explains a link without a token", async () => {
    location.hash = "";
    setup(<Invite />);
    expect(await screen.findByText(/Deze link bevat geen uitnodiging/)).toBeTruthy();
  });
});
