import {describe, expect, it} from "vitest";
import {readableError} from "./errors";
import {en} from "../i18n/en";
import {nl} from "../i18n/nl";

describe("readableError", () => {
  it("never shows a server failure's own detail", () => {
    expect(readableError(500, "boom")).toBe(en.errors.server);
    expect(readableError(503, "Traceback: KeyError")).toBe(en.errors.server);
  });
  it.each([
    [409, "This agent has worked on tasks; disable it instead", "agentWorked"],
    [422, "A reason is required", "reasonRequired"],
    [409, "Only the current execution of an open task can be withdrawn", "executionNotCurrent"],
    [422, "Explicit Hermes project grants required", "explicitGrants"],
    [422, "Explicit executor project grants required", "explicitGrants"],
    [409, "Execution-backed task cannot be reclassified as analysis", "executionBacked"],
    [409, "Wait for the pending executor before reclassifying this task", "executorPending"],
  ] as const)("explains %i %s", (status, detail, key) => {
    expect(readableError(status, detail)).toBe(en.errors[key]);
    expect(readableError(status, detail, nl)).toBe(nl.errors[key]);
  });
  it("still translates known details and passes on readable 4xx details", () => {
    expect(readableError(409, "Task already claimed")).toBe(en.errors.alreadyClaimed);
    expect(readableError(422, "Title is required")).toBe("Title is required");
  });
});
