// Thin client for testing_site/server/main.py. Same origin: Vite proxies /api in dev.

async function request(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail || detail;
    } catch {
      /* not JSON */
    }
    throw new Error(`${response.status}: ${detail}`);
  }
  return response.status === 204 ? null : response.json();
}

const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  info: () => request("/api/info"),
  rules: () => request("/api/rules"),
  canonicals: () => request("/api/canonicals"),
  sessions: () => request("/api/sessions"),
  createSession: (name) => request("/api/sessions", json("POST", { name })),
  session: (id) => request(`/api/sessions/${id}`),
  deleteSession: (id) => request(`/api/sessions/${id}`, { method: "DELETE" }),
  upload: (id, files) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return request(`/api/sessions/${id}/documents`, { method: "POST", body: form });
  },
  removeDocument: (id, sha) => request(`/api/sessions/${id}/documents/${sha}`, { method: "DELETE" }),
  startRun: (id, useLlm) => request(`/api/sessions/${id}/runs`, json("POST", { use_llm: useLlm })),
  runStatus: (id, runId) => request(`/api/sessions/${id}/runs/${runId}/status`),
  run: (id, runId) => request(`/api/sessions/${id}/runs/${runId}`),
  accuracy: (id, runId) => request(`/api/sessions/${id}/runs/${runId}/accuracy`),
  groundTruth: (sha, filename) =>
    request(`/api/ground-truth/${sha}?filename=${encodeURIComponent(filename || "")}`),
  saveGroundTruth: (sha, body) => request(`/api/ground-truth/${sha}`, json("PUT", body)),
  reportUrl: (id, runId, detail) => `/api/sessions/${id}/runs/${runId}/report.md?detail=${detail}`,
  pdfUrl: (sha, page) => `/api/pdf/${sha}${page ? `#page=${page}` : ""}`,
};
