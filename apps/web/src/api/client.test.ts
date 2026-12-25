import {describe, expect, it, vi} from "vitest";
import {ApiError, createApiClient, onceAtATime, type AuthSource} from "./client";
// Static imports: loading the React module graph inside a test could exceed the 5 s test timeout on a busy machine.
import {errorText} from "./react";
import {setActiveLanguage} from "../i18n/core";

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {status, headers: {"Content-Type": "application/json"}});
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  return promise.then(
    () => {
      throw new Error("expected failure");
    },
    (e: ApiError) => e,
  );
}

function auth(overrides: Partial<AuthSource> = {}): AuthSource {
  return {
    getToken: vi.fn(async () => "token-1"),
    refresh: vi.fn(async () => null),
    onExpired: vi.fn(),
    ...overrides,
  };
}

describe("api client", () => {
  it("sends the bearer token and parses JSON", async () => {
    const fetchImpl = vi.fn(async () => json(200, [{id: "a"}]));
    const api = createApiClient(auth(), fetchImpl);
    await expect(api.get("/workspaces")).resolves.toEqual([{id: "a"}]);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/workspaces");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-1");
  });

  it("sends JSON bodies and returns undefined for 204", async () => {
    const fetchImpl = vi.fn(async () => new Response(null, {status: 204}));
    const api = createApiClient(auth(), fetchImpl);
    await expect(api.post("/x", {title: "t"})).resolves.toBeUndefined();
    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(init.body).toBe('{"title":"t"}');
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("maps known API details to readable messages and keeps the raw detail", async () => {
    const api = createApiClient(auth(), async () => json(409, {detail: "Prerequisites not completed"}));
    const error = await failure(api.put("/t", {}));
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(409);
    expect(error.detail).toBe("Prerequisites not completed");
    expect(error.message).toBe("This task has prerequisites that are not done yet.");
  });

  it("keeps unknown details readable instead of showing JSON", async () => {
    const api = createApiClient(auth(), async () => json(409, {detail: "Something new"}));
    const error = await failure(api.get("/t"));
    expect(error.message).toBe("Something new");
    expect(error.message).not.toContain("{");
  });

  it("summarises validation errors", async () => {
    const api = createApiClient(auth(), async () =>
      json(422, {detail: [{loc: ["body", "key"], msg: "String should match pattern"}]}),
    );
    const error = await failure(api.post("/p", {}));
    expect(error.message).toBe("Check the input: key — String should match pattern.");
  });

  it("explains server errors with non-JSON bodies", async () => {
    const api = createApiClient(auth(), async () => new Response("<html>Bad gateway</html>", {status: 502}));
    const error = await failure(api.get("/t"));
    expect(error.status).toBe(502);
    expect(error.message).toBe("The server had a problem. Try again in a moment.");
  });

  it("reports network failures", async () => {
    const api = createApiClient(auth(), async () => {
      throw new TypeError("Failed to fetch");
    });
    const error = await failure(api.get("/t"));
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.message).toBe("Can't reach ProjectBoard. Check your connection.");
  });

  it("passes aborts through unchanged", async () => {
    const abort = new DOMException("aborted", "AbortError");
    const api = createApiClient(auth(), async () => {
      throw abort;
    });
    await expect(api.get("/t")).rejects.toBe(abort);
  });

  it("refreshes the token once on 401 and retries", async () => {
    const source = auth({refresh: vi.fn(async () => "token-2")});
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(json(401, {detail: "Invalid token"}))
      .mockResolvedValueOnce(json(200, {ok: true}));
    const api = createApiClient(source, fetchImpl);
    await expect(api.get("/me")).resolves.toEqual({ok: true});
    expect(source.refresh).toHaveBeenCalledTimes(1);
    const [, retry] = fetchImpl.mock.calls[1] as unknown as [string, RequestInit];
    expect((retry.headers as Record<string, string>).Authorization).toBe("Bearer token-2");
    expect(source.onExpired).not.toHaveBeenCalled();
  });

  it("signals an expired session when refresh fails", async () => {
    const source = auth();
    const api = createApiClient(source, async () => json(401, {detail: "Invalid token"}));
    const error = await failure(api.get("/me"));
    expect(error.status).toBe(401);
    expect(error.message).toBe("Your session has expired. Sign in again.");
    expect(source.onExpired).toHaveBeenCalledTimes(1);
  });

  it("signals an expired session when there is no token and none can be had quietly", async () => {
    const fetchImpl = vi.fn();
    const source = auth({getToken: vi.fn(async () => null)});
    const api = createApiClient(source, fetchImpl);
    await expect(api.get("/me")).rejects.toMatchObject({status: 401});
    expect(source.refresh).toHaveBeenCalledTimes(1);
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(source.onExpired).toHaveBeenCalled();
  });

  it("renews an expired token before the request, without bothering anyone (PB-2103)", async () => {
    const source = auth({getToken: vi.fn(async () => null), refresh: vi.fn(async () => "token-2")});
    const fetchImpl = vi.fn().mockResolvedValue(json(200, {ok: true}));
    const api = createApiClient(source, fetchImpl);
    await expect(api.post("/t", {title: "Kept"})).resolves.toEqual({ok: true});
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    const [, sent] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect((sent.headers as Record<string, string>).Authorization).toBe("Bearer token-2");
    expect(source.onExpired).not.toHaveBeenCalled();
  });

  it("does not renew twice when the server refuses a token that was just renewed", async () => {
    const source = auth({getToken: vi.fn(async () => null), refresh: vi.fn(async () => "token-2")});
    const api = createApiClient(source, async () => json(401, {detail: "Invalid token"}));
    await expect(api.get("/me")).rejects.toMatchObject({status: 401});
    expect(source.refresh).toHaveBeenCalledTimes(1);
    expect(source.onExpired).toHaveBeenCalledTimes(1);
  });

  it("collects all pages of a list endpoint", async () => {
    const full = Array.from({length: 100}, (_, i) => i);
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(json(200, full))
      .mockResolvedValueOnce(json(200, [100, 101]));
    const api = createApiClient(auth(), fetchImpl);
    await expect(api.pages<number>("/projects/p/tasks?status=ready")).resolves.toHaveLength(102);
    expect(fetchImpl.mock.calls.map(c => c[0])).toEqual([
      "/api/v1/projects/p/tasks?status=ready&limit=100&offset=0",
      "/api/v1/projects/p/tasks?status=ready&limit=100&offset=100",
    ]);
  });
});

describe("onceAtATime", () => {
  it("shares one in-flight call between concurrent callers", async () => {
    let resolve!: (v: string) => void;
    const fn = vi.fn(
      () =>
        new Promise<string>(r => {
          resolve = r;
        }),
    );
    const shared = onceAtATime(fn);
    const a = shared(),
      b = shared();
    resolve("x");
    await expect(Promise.all([a, b])).resolves.toEqual(["x", "x"]);
    expect(fn).toHaveBeenCalledTimes(1);
    shared();
    expect(fn).toHaveBeenCalledTimes(2);
  });
});

describe("errorText", () => {
  it("returns the first readable error and leaves expired sessions to the banner", () => {
    expect(errorText(null, new ApiError(401, null, "expired"), new ApiError(409, "Task closed", "Conflict"))).toBe(
      "This task is already closed.",
    );
    expect(errorText(new ApiError(409, "Unmapped detail", "x"))).toBe("Unmapped detail");
    expect(errorText(undefined, null)).toBe("");
    expect(errorText(new Error("plain"))).toBe("plain");
  });
  it("follows the active language", () => {
    setActiveLanguage("nl");
    try {
      expect(errorText(new ApiError(409, "Task closed", "x"))).toBe("Deze taak is al afgesloten.");
      expect(errorText(new ApiError(0, null, "x"))).toBe("ProjectBoard is niet bereikbaar. Controleer je verbinding.");
      expect(errorText(new ApiError(409, {detail: "Task has an unresolved blocker", task: "WEB-0006"}, "x"))).toBe(
        "Deze taak is geblokkeerd. Los eerst de blokkade op. (WEB-0006)",
      );
      expect(errorText(new ApiError(422, [{loc: ["body", "key"], msg: "too short"}], "x"))).toBe(
        "Controleer de invoer: key — too short.",
      );
    } finally {
      setActiveLanguage("en");
    }
  });
});
