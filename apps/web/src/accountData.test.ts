// @vitest-environment jsdom
import {afterEach, expect, it} from "vitest";
import {forgetAccount, forgetVisit} from "./accountData";

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

it("erases one account's own data and leaves the rest of the browser alone", () => {
  const mine = ["pref:stars:a%3Aone:w1", "today:favorites:w1:a:one", "work-view:w1:a:one", "capacity:w2:a:one"];
  const others = ["pref:stars:one:w1", "today:favorites:w1:one", "work-view:w1:b", "capacity:w1:xa:one"];
  const look = ["pref:lang", "pref:theme", "pref:board-columns"];
  for (const key of [...mine, ...others, ...look]) localStorage.setItem(key, "1");
  forgetAccount("a:one");
  expect(Object.keys(localStorage).sort()).toEqual([...others, ...look].sort());
});

it("forgets scroll positions with the visit", () => {
  sessionStorage.setItem("scroll:abc", "[0,0]");
  sessionStorage.setItem("pb:edit:x", "text");
  forgetVisit();
  expect(Object.keys(sessionStorage)).toEqual(["pb:edit:x"]);
});
