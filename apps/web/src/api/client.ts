import {readableError} from "./errors";

/** Error from the ProjectBoard API. `message` is safe to show; `detail` is the raw backend detail. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: unknown,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export type AuthSource = {
  /** Current access token, or null when there is no usable session. */
  getToken(): Promise<string | null>;
  /** Try to obtain a fresh token without user interaction; null when that is not possible. */
  refresh(): Promise<string | null>;
  /** Called when the session cannot be recovered without the user signing in again. */
  onExpired(): void;
};

type Options = {method?: string; body?: unknown; signal?: AbortSignal};
type Fetch = (input: string, init: RequestInit) => Promise<Response>;

const PAGE_SIZE = 100;

/** Run `fn` at most once at a time: concurrent callers share the in-flight promise. */
export function onceAtATime<T>(fn: () => Promise<T>): () => Promise<T> {
  let pending: Promise<T> | null = null;
  return () => {
    pending ??= fn().finally(() => {
      pending = null;
    });
    return pending;
  };
}

function isAbort(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError";
}

async function readDetail(response: Response): Promise<unknown> {
  const text = await response.text().catch(() => "");
  try {
    const parsed = JSON.parse(text);
    return parsed && typeof parsed === "object" && "detail" in parsed ? parsed.detail : null;
  } catch {
    return null;
  }
}

export function createApiClient(auth: AuthSource, fetchImpl: Fetch = (input, init) => fetch(input, init)) {
  async function send(path: string, token: string, {method = "GET", body, signal}: Options) {
    const headers: Record<string, string> = {Authorization: "Bearer " + token};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    try {
      return await fetchImpl("/api/v1" + path, {
        method,
        signal,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (error) {
      if (isAbort(error) || signal?.aborted) throw error;
      throw new ApiError(0, null, readableError(0, null));
    }
  }

  function expired(): never {
    auth.onExpired();
    throw new ApiError(401, null, readableError(401, null));
  }

  async function request<T>(path: string, options: Options = {}): Promise<T> {
    const current = await auth.getToken();
    // The token can run out while nobody looks (a sleeping laptop): renew it quietly before calling the session over.
    const token = current ?? (await auth.refresh());
    if (!token) expired();
    let response = await send(path, token, options);
    if (response.status === 401) {
      const fresh = current ? await auth.refresh() : null;
      if (!fresh) expired();
      response = await send(path, fresh, options);
      if (response.status === 401) expired();
    }
    if (!response.ok) {
      const detail = await readDetail(response);
      throw new ApiError(response.status, detail, readableError(response.status, detail));
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  /** Fetch every page of a limit/offset list endpoint. */
  async function pages<T>(path: string, signal?: AbortSignal): Promise<T[]> {
    const separator = path.includes("?") ? "&" : "?";
    const rows: T[] = [];
    for (let offset = 0; ; offset += PAGE_SIZE) {
      const page = await request<T[]>(`${path}${separator}limit=${PAGE_SIZE}&offset=${offset}`, {signal});
      rows.push(...page);
      if (page.length < PAGE_SIZE) return rows;
    }
  }

  return {
    request,
    pages,
    get: <T>(path: string, signal?: AbortSignal) => request<T>(path, {signal}),
    post: <T = unknown>(path: string, body?: unknown) => request<T>(path, {method: "POST", body}),
    put: <T = unknown>(path: string, body?: unknown) => request<T>(path, {method: "PUT", body}),
    del: <T = unknown>(path: string) => request<T>(path, {method: "DELETE"}),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
