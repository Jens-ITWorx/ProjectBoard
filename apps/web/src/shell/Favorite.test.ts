import {it, expect} from "vitest";
import {readFavorites} from "./Favorite";

it("ignores malformed and incomplete browser preferences", () => {
  const id = "abcd1234-dead-4000-8000-0123456789ab";
  const project = {kind: "project", id},
    task = {kind: "task", id, pid: id};
  expect(readFavorites("xxxx")).toEqual([]);
  expect(readFavorites(JSON.stringify([project, {kind: "task", id}, {kind: "project", id: "../other"}, task]))).toEqual(
    [project, task],
  );
});
