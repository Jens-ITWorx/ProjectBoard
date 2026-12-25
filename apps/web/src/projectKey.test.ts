import {describe, expect, it} from "vitest";
import {suggestKey} from "./projectKey";

describe("suggestKey", () => {
  it("matches the server's rule", () => {
    expect(suggestKey("Website vernieuwen")).toBe("WV");
    expect(suggestKey("Website")).toBe("WEB");
    expect(suggestKey("Één app voor België")).toBe("EAVB");
    expect(suggestKey("3D printer")).toBe("DP");
    expect(suggestKey("Website", ["WEB", "WEB2"])).toBe("WEB3");
    expect(suggestKey("!!")).toBe("PRJ");
    expect(suggestKey("X")).toBe("XPR");
    expect(suggestKey("")).toBe("PRJ");
  });
});
