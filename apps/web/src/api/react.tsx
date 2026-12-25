import {createContext, useContext, useEffect, useState, type ReactNode} from "react";
import {QueryClient, QueryClientProvider, useMutation, useQueryClient, type QueryKey} from "@tanstack/react-query";
import {ApiError, type ApiClient} from "./client";
import {readableError} from "./errors";
import {activeMessages} from "../i18n/core";

/**
 * Query keys are scoped so mutations can invalidate precisely:
 * ["workspaces"], ["workspace", wid, ...], ["project", pid, ...], ["project", pid, "task", tid, ...].
 */
export const keys = {
  workspaces: ["workspaces"] as const,
  workspace: (wid: string, ...rest: unknown[]) => ["workspace", wid, ...rest] as const,
  project: (pid: string, ...rest: unknown[]) => ["project", pid, ...rest] as const,
  task: (pid: string, tid: string, ...rest: unknown[]) => ["project", pid, "task", tid, ...rest] as const,
};

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        // Retry only transient failures; 4xx answers will not change by retrying.
        retry: (count, error) =>
          count < 2 && (!(error instanceof ApiError) || error.status === 0 || error.status >= 500),
      },
      // Offline, a change fails at once with a network error instead of waiting invisibly; the offline banner explains.
      mutations: {networkMode: "always"},
    },
  });
}

const ApiContext = createContext<ApiClient | null>(null);

export function ApiProvider({
  client,
  queryClient,
  children,
}: {
  client: ApiClient;
  queryClient: QueryClient;
  children: ReactNode;
}) {
  return (
    <ApiContext.Provider value={client}>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </ApiContext.Provider>
  );
}

export function useApi(): ApiClient {
  const client = useContext(ApiContext);
  if (!client) throw new Error("useApi must be used inside ApiProvider");
  return client;
}

/**
 * Readable text for the first error present, in the current language, for display in role="alert".
 * Expired sessions (401) are left out: the app shows one sign-in banner for those.
 */
export function errorText(...errors: unknown[]): string {
  const error = errors.find(e => e && !(e instanceof ApiError && e.status === 401));
  if (!error) return "";
  if (error instanceof ApiError) return readableError(error.status, error.detail, activeMessages());
  return error instanceof Error ? error.message : String(error);
}

/**
 * Run a write action, then invalidate the given query scopes.
 * `busy` and `error` replace the per-component run()/setBusy/setError helpers.
 */
export function useAction() {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: async ({fn, invalidate}: {fn: () => Promise<unknown>; invalidate: QueryKey[]}) => {
      const result = await fn();
      await Promise.all(invalidate.map(queryKey => queryClient.invalidateQueries({queryKey})));
      return result;
    },
  });
  return {
    run: (fn: () => Promise<unknown>, ...invalidate: QueryKey[]) =>
      mutation.mutateAsync({fn, invalidate}).then(
        () => true,
        () => false,
      ),
    busy: mutation.isPending,
    error: mutation.error,
    reset: mutation.reset,
  };
}

export function useDebounced<T>(value: T, delay: number): T {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return current;
}
