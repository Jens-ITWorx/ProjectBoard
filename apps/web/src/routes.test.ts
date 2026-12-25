import {translate} from "./i18n/core";
import {en} from "./i18n/en";
import {describe, expect, it} from "vitest";
import {lastUsed, legacyPath, mainNav, navItems, paths, projectColors, signInReturn} from "./routes";

function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: k => data.get(k) ?? null,
    key: i => [...data.keys()][i] ?? null,
    removeItem: k => {
      data.delete(k);
    },
    setItem: (k, v) => {
      data.set(k, v);
    },
  };
}

describe("navigation", () => {
  it("has three main places; background work has no page of its own (PB-1701)", () => {
    expect(mainNav.map(i => translate(en, i.label))).toEqual(["Today", "Board", "Projects"]);
    expect(mainNav.map(i => i.to("w1", ""))).toEqual(["/w/w1", "/w/w1/board", "/w/w1/projects"]);
    expect(navItems.filter(i => i.scope === "project").every(i => i.to("w1", "p1").startsWith("/w/w1/p/p1"))).toBe(
      true,
    );
  });

  it("builds project and task links", () => {
    expect(paths.project("w", "p")).toBe("/w/w/p/p");
    expect(paths.project("w", "p", "plan")).toBe("/w/w/p/p?view=plan");
    expect(paths.task("w", "p", "t")).toBe("/w/w/p/p/t/t");
    expect(paths.verifyTask("w", "p", "t")).toBe("/w/w/p/p/settings/quality/t/t");
  });

  it("sends old addresses to what took their place", () => {
    expect(legacyPath("w", "mine")).toBe("/w/w/board?who=me");
    expect(legacyPath("w", "focus")).toBe("/w/w");
    expect(legacyPath("w", "templates")).toBe("/w/w/settings/templates");
    expect(legacyPath("w", "roadmap", "p")).toBe("/w/w/p/p?view=plan");
    expect(legacyPath("w", "agents", "p")).toBe("/w/w/p/p/settings/connections");
    expect(legacyPath("w", "verification", "p", "t")).toBe(paths.verifyTask("w", "p", "t"));
  });
});

describe("projectColors", () => {
  const many = Array.from({length: 11}, (_, i) => ({id: "p" + i, key: "KEY" + i}));
  it("gives each of the first eight projects its own colour, whatever the order of the list", () => {
    const colors = projectColors(many.slice(0, 8));
    expect(new Set(colors.values()).size).toBe(8);
    expect(projectColors([...many.slice(0, 8)].reverse())).toEqual(colors);
  });
  it("reuses colours after that", () => expect(projectColors(many).size).toBe(11));
});

describe("lastUsed", () => {
  it("remembers workspace and project per workspace, and clears only its own keys", () => {
    const s = memoryStorage();
    s.setItem("other", "keep");
    lastUsed.setWorkspace("w1", s);
    lastUsed.setProject("w1", "p1", s);
    lastUsed.setProject("w2", "p9", s);
    expect(lastUsed.workspace(s)).toBe("w1");
    expect(lastUsed.project("w1", s)).toBe("p1");
    expect(lastUsed.project("w2", s)).toBe("p9");
    lastUsed.clear(s);
    expect(lastUsed.workspace(s)).toBeNull();
    expect(lastUsed.project("w1", s)).toBeNull();
    expect(s.getItem("other")).toBe("keep");
  });
});

describe("returning after OIDC sign-in", () => {
  it("preserves the exact workspace, project, task, view and fragment", () => {
    const target = paths.task("workspace-b", "project-b", "task-b") + "?view=table#comments";
    expect(signInReturn(target)).toBe(target);
    expect(signInReturn("/w/workspace-b/")).toBe("/w/workspace-b/");
    expect(signInReturn("/invite?token=fixture-only")).toBe("/invite?token=fixture-only");
  });

  it("falls back to the app root for invalid and non-app return state", () => {
    expect(signInReturn(null)).toBe("/");
    expect(signInReturn("/unknown")).toBe("/");
    expect(signInReturn("/?code=already-consumed")).toBe("/");
    expect(signInReturn("//example.invalid/w/fixture")).toBe("/");
    expect(signInReturn("/w/example/../")).toBe("/");
  });
});
