import {describe, expect, it} from "vitest";
import type {Project, Stats} from "./api/queries";
import {FEW, projectMark, splitProjects} from "./projectOrder";

const project = (id: string, status = "active") => ({id, key: "G" + id, name: "Project " + id, status}) as Project;
const stats = (id: string, total: number) => ({id, total}) as Stats;

describe("project order", () => {
  it("uses the key for the mark, or the name when the key says nothing", () => {
    expect(projectMark({key: "SHOP", name: "Webshop"})).toBe("SH");
    expect(projectMark({key: "G65", name: "AgentTestLab"})).toBe("AG");
    expect(projectMark({key: "G35", name: "itworx-knowledge-hub"})).toBe("IK");
  });
  it("shows everything while there are few projects", () => {
    const few = ["2", "1", "3"].map(id => project(id));
    const {main, rest} = splitProjects(few, {favorites: new Set(["3"]), lang: "nl"});
    expect(main.map(p => p.id)).toEqual(["3", "1", "2"]);
    expect(rest).toEqual([]);
  });
  it("brings overdue and blocked projects forward only when requested", () => {
    const projects = ["1", "2", "3", "4", "5"].map(id => project(id));
    const options = {
      stats: [
        {...stats("2", 9), overdue: 0, blocked: 4},
        {...stats("3", 3), overdue: 2, blocked: 0},
        {...stats("4", 3), overdue: 2, blocked: 1},
      ],
      favorites: new Set(["5"]),
      lang: "nl",
    };
    expect(splitProjects(projects, options).main.map(p => p.id)).toEqual(["5", "1", "2", "3", "4"]);
    const byAttention = {...options, prioritizeAttention: true};
    expect(splitProjects(projects, byAttention).main.map(p => p.id)).toEqual(["5", "4", "3", "2", "1"]);
    expect(splitProjects(projects, {...byAttention, stats: undefined}).main.map(p => p.id)).toEqual([
      "5",
      "1",
      "2",
      "3",
      "4",
    ]);
  });

  it("keeps favourites, projects with tasks and the current one apart from empty projects", () => {
    const many = Array.from({length: FEW + 5}, (_, i) => project(String(i + 1)));
    many.push(project("99", "archived"));
    const {main, rest} = splitProjects(many, {
      stats: [stats("4", 2), stats("5", 0), stats("99", 8)],
      favorites: new Set(["12"]),
      lang: "nl",
      keep: "7",
    });
    expect(main.map(p => p.id)).toEqual(["12", "4", "7"]);
    expect(rest).toHaveLength(FEW + 2);
  });
});
