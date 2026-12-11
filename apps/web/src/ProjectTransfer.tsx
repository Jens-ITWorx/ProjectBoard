import { useState } from "react";

type Format = "markdown" | "roadmap" | "snapshot";
type Preview = { new: number; duplicates: number; tasks: { source_id: string; title: string }[] };
type Result = { created: number; duplicates: number };

export function ProjectTransfer({ projectId, token, canExportProject, onImported }: {
  projectId: string;
  token: string;
  canExportProject: boolean;
  onImported: () => Promise<void>;
}) {
  const [format, setFormat] = useState<Format>("markdown");
  const [document, setDocument] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const base = `/api/v1/projects/${projectId}`;

  async function fetchResponse(path: string, method: "GET" | "POST"): Promise<Response> {
    const response = await fetch(base + path, {
      method,
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
      body: method === "POST" ? JSON.stringify({ format, document }) : undefined,
    });
    if (!response.ok) {
      const problem = await response.json().catch(() => null);
      throw new Error(typeof problem?.detail === "string" ? problem.detail : "Request failed (" + response.status + ")");
    }
    return response;
  }

  async function request<T>(path: string, method: "GET" | "POST"): Promise<T> {
    return (await fetchResponse(path, method)).json();
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await action();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }

  function download(file: Blob, filename: string) {
    const url = URL.createObjectURL(file);
    const link = window.document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <details>
    <summary>Import and export tasks</summary>
    <fieldset disabled={busy} aria-busy={busy}>
      <form onSubmit={event => {
        event.preventDefault();
        setPreview(null);
        void run(async () => setPreview(await request<Preview>("/imports/preview", "POST")));
      }}>
        <label>Import format
          <select value={format} onChange={event => {
            setFormat(event.target.value as Format);
            setPreview(null);
          }}>
            <option value="markdown">Markdown checklist</option>
            <option value="roadmap">ProjectBoard roadmap JSON</option>
            <option value="snapshot">Task snapshot JSON</option>
          </select>
        </label>
        <label>Import content
          <textarea value={document} onChange={event => {
            setDocument(event.target.value);
            setPreview(null);
          }} rows={5} required maxLength={1000000} />
        </label>
        <button type="submit">Preview import</button>
      </form>
      {preview && <section aria-label="Import preview">
        <p role="status">{preview.new} new, {preview.duplicates} already present or repeated</p>
        <ul>{preview.tasks.map(task => <li key={task.source_id}>{task.title}</li>)}</ul>
        <button disabled={preview.new === 0} onClick={() => void run(async () => {
          const result = await request<Result>("/imports", "POST");
          setPreview(null);
          setDocument("");
          setStatus(`Imported ${result.created} tasks. Skipped ${result.duplicates} duplicates.`);
          await onImported();
        })}>Import tasks</button>
      </section>}
      <button onClick={() => void run(async () => {
        const snapshot = await request("/snapshot", "GET");
        download(new Blob([JSON.stringify(snapshot, null, 2)], { type: "application/json" }), "projectboard-tasks.json");
      })}>Download task snapshot</button>
      {canExportProject && <button onClick={() => void run(async () => {
        const response = await fetchResponse("/export", "GET");
        download(await response.blob(), "projectboard-project.json");
      })}>Download complete project</button>}
    </fieldset>
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
  </details>;
}
