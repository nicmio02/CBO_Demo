import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";
import { Badge, PdfContext, fmt } from "./ui.jsx";
import Overview from "./tabs/Overview.jsx";
import Extraction from "./tabs/Extraction.jsx";
import Matching from "./tabs/Matching.jsx";
import Merge from "./tabs/Merge.jsx";
import Scoring from "./tabs/Scoring.jsx";
import Timeline from "./tabs/Timeline.jsx";
import GroundTruth from "./tabs/GroundTruth.jsx";
import Accuracy from "./tabs/Accuracy.jsx";
import Rules from "./tabs/Rules.jsx";
import { go, parseHash } from "./router.js";

export default function App() {
  const [route, setRoute] = useState(parseHash());
  const [info, setInfo] = useState(null);
  const [sessionName, setSessionName] = useState("");

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    api.info().then(setInfo).catch(() => setInfo(null));
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const pageTitle = route.page === "rules" ? "Scoring rules"
    : route.page === "session" ? (sessionName || "Session") : "Sessions";
  useEffect(() => { document.title = `${pageTitle} · Testing_CBO_Testing`; }, [pageTitle]);

  const version = info?.code_version;
  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">Testing_CBO_Testing</a>
        <nav>
          <a href="#/" className={route.page !== "rules" ? "active" : ""}>Sessions</a>
          <a href="#/rules" className={route.page === "rules" ? "active" : ""}>Scoring rules</a>
        </nav>
        <span className="spacer" />
        {version && (
          <span className="meta" title={(version.uncommitted_changes || []).join("\n")}>
            {version.branch}@{version.commit}
            {version.uncommitted_changes?.length ? ` + ${version.uncommitted_changes.length} uncommitted` : ""}
            {" · "}min confidence {info.min_confidence}
            {" · "}Gemini {info.llm_key_available ? "available" : "not set"}
          </span>
        )}
      </header>
      {route.page === "sessions" && <SessionList />}
      {route.page === "rules" && (
        <main>
          <Rules />
        </main>
      )}
      {route.page === "session" && <SessionView route={route} info={info} onTitle={setSessionName} />}
    </div>
  );
}

// ── Session list ───────────────────────────────────────────────────────────

function SessionList() {
  const [sessions, setSessions] = useState(null);
  const [name, setName] = useState("");
  const [error, setError] = useState(null);

  const load = () => api.sessions().then(setSessions).catch((e) => setError(e.message));
  useEffect(() => {
    load();
  }, []);

  const create = async () => {
    try {
      const session = await api.createSession(name);
      go({ page: "session", sessionId: session.id });
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <main>
      <div className="card">
        <h2>What this site is for</h2>
        <p className="explain">
          Upload one or more lab-report PDFs into a session and run them through the main site's
          backend logic: page selection, extraction, parameter matching and unit/basis conversion,
          merging WBO with supplement reports, and CBC scoring. Every intermediate result is kept so
          you can see why a score came out the way it did. The code is imported from{" "}
          <code>pipeline/</code>, so any change to the main site shows up here on the next run. Nothing
          is written to the main site's database.
        </p>
        <p className="explain">
          Put related reports (a WBO and its BemestingsWijzer) in one session so the merge step has
          something to pair.
        </p>
        <div className="row">
          <input placeholder="Session name" value={name} onChange={(e) => setName(e.target.value)}
                 onKeyDown={(e) => e.key === "Enter" && create()} style={{ width: 300 }} />
          <button className="btn primary" onClick={create}>New session</button>
        </div>
      </div>
      {error && <div className="notice bad">{error}</div>}
      <div className="card">
        <h2>Sessions</h2>
        {!sessions ? (
          <p className="muted">Loading…</p>
        ) : sessions.length === 0 ? (
          <p className="muted">No sessions yet.</p>
        ) : (
          <table>
            <thead>
              <tr><th>Name</th><th>PDFs</th><th>Runs</th><th>Last run</th><th>Created</th></tr>
            </thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id} className="clickable" onClick={() => go({ page: "session", sessionId: s.id })}>
                  <td>{s.name}</td>
                  <td>{s.documents.map((d) => d.filename).join(", ") || "—"}</td>
                  <td>{s.run_count}</td>
                  <td>{s.last_run ? <RunStatusBadge summary={s.last_run} /> : "—"}</td>
                  <td className="muted">{s.created.replace("T", " ").slice(0, 16)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </main>
  );
}

function RunStatusBadge({ summary }) {
  const tone = { completed: "ok", failed: "bad", running: "warn" }[summary.status];
  return <Badge tone={tone}>{summary.status}</Badge>;
}

// ── Session view ───────────────────────────────────────────────────────────

const TABS = [
  ["overview", "Overview"],
  ["extraction", "1 · Extraction"],
  ["matching", "2 · Matching"],
  ["merge", "3 · Merge"],
  ["scoring", "4 · Scoring"],
  ["timeline", "Timeline"],
  ["truth", "Ground truth"],
  ["accuracy", "Accuracy"],
];

function SessionView({ route, info, onTitle }) {
  const { sessionId, runId, tab } = route;
  const [session, setSession] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [useLlm, setUseLlm] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [pdf, setPdf] = useState(null); // { sha, page, n }

  useEffect(() => {
    onTitle(session?.name || "");
    return () => onTitle("");
  }, [session?.name, onTitle]);

  const load = useCallback(() => api.session(sessionId).then(setSession).catch((e) => setError(e.message)), [sessionId]);
  useEffect(() => {
    load();
  }, [load]);

  // Default to the newest run
  useEffect(() => {
    if (session && !runId && session.runs.length) {
      go({ page: "session", sessionId, runId: session.runs[0].run_id, tab: "overview" });
    }
  }, [session, runId, sessionId]);

  const summary = session?.runs.find((r) => r.run_id === runId);
  const running = session?.runs.some((r) => r.status === "running");

  // Poll while a run is going
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(load, 1500);
    return () => clearInterval(timer);
  }, [running, load]);

  useEffect(() => {
    setResult(null);
    if (!runId || !summary || summary.status !== "completed") return;
    api.run(sessionId, runId).then(setResult).catch((e) => setError(e.message));
  }, [sessionId, runId, summary?.status]);

  const upload = async (files) => {
    const pdfs = [...files].filter((f) => f.name.toLowerCase().endsWith(".pdf"));
    if (!pdfs.length) return;
    try {
      setError(null);
      setSession({ ...(await api.upload(sessionId, pdfs)), runs: session.runs });
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  const startRun = async () => {
    try {
      setError(null);
      const started = await api.startRun(sessionId, useLlm);
      await load();
      go({ page: "session", sessionId, runId: started.run_id, tab: "overview" });
    } catch (e) {
      setError(e.message);
    }
  };

  const shaOf = useMemo(() => {
    const map = {};
    for (const d of summary?.documents || session?.documents || []) map[d.document_id] = d.sha256;
    return map;
  }, [summary, session]);

  const pdfApi = useMemo(() => ({
    open: (sha, page) => setPdf((prev) => ({ sha, page, n: (prev?.n || 0) + 1 })),
  }), []);

  if (!session) return <main>{error ? <div className="notice bad">{error}</div> : <p className="muted">Loading…</p>}</main>;

  const ctx = { session, summary, result, shaOf, sessionId, runId, info };
  const content = (
    <div>
      <div className="card">
        <h2>{session.name}</h2>
        <div
          className={`dropzone ${dragOver ? "over" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => { e.preventDefault(); setDragOver(false); upload(e.dataTransfer.files); }}
        >
          Drop PDFs here or{" "}
          <label className="linkish" style={{ cursor: "pointer" }}>
            choose files
            <input type="file" accept="application/pdf" multiple hidden onChange={(e) => upload(e.target.files)} />
          </label>
        </div>
        {session.documents.length > 0 && (
          <table style={{ marginTop: 10 }}>
            <thead><tr><th>PDF</th><th>Size</th><th>Ground truth</th><th /></tr></thead>
            <tbody>
              {session.documents.map((d) => (
                <tr key={d.sha256}>
                  <td>
                    <button className="linkish" onClick={() => pdfApi.open(d.sha256, 1)}>{d.filename}</button>
                    <div className="muted small mono">{d.document_id}</div>
                  </td>
                  <td className="muted">{Math.round(d.size / 1024)} KB</td>
                  <td>{d.has_ground_truth ? <Badge tone="ok">reviewed</Badge> : <Badge>none</Badge>}</td>
                  <td>
                    <button className="btn small danger" onClick={async () => {
                      await api.removeDocument(sessionId, d.sha256);
                      load();
                    }}>Remove</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn primary" disabled={running || !session.documents.length} onClick={startRun}>
            {running ? "Running…" : "Run pipeline"}
          </button>
          <label className="row small" title={info?.llm_key_available ? "" : "No GEMINI_KEY in backend/.env, testing_site/.env or the environment"}>
            <input type="checkbox" checked={useLlm} disabled={!info?.llm_key_available}
                   onChange={(e) => setUseLlm(e.target.checked)} />
            Run the AI cross-check (Gemini reads each PDF; advice only)
          </label>
          <span className="muted small">
            {useLlm ? "One Gemini call per document. Values stay deterministic; the check only flags." : "Deterministic: alias table and rule-based parsers only."}
          </span>
          <span className="grow" />
          {session.runs.length > 0 && (
            <label className="row small">
              Run:
              <select value={runId || ""} onChange={(e) => go({ page: "session", sessionId, runId: e.target.value, tab })}>
                {session.runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id.slice(0, 15).replace("T", " ")} · {r.status}{r.use_llm ? " · LLM" : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          {summary?.status === "completed" && (
            <>
              <span className="small muted">Download:</span>
              <a className="btn small" href={api.reportUrl(sessionId, runId, "summary")} download
                 title="Findings, what each stage decided, scores and accuracy">Summary report (.md)</a>
              <a className="btn small" href={api.reportUrl(sessionId, runId, "full")} download
                 title="Everything in the summary plus every page, row, matcher decision, log and scoring criterion">Full report (.md)</a>
            </>
          )}
          <span className="grow" />
          <button className="btn danger small" onClick={async () => {
            if (window.confirm(`Delete session "${session.name}" and its runs?`)) {
              await api.deleteSession(sessionId);
              go({ page: "sessions" });
            }
          }}>Delete session</button>
        </div>
        {summary?.status === "running" && <p className="notice info" style={{ marginTop: 10 }}>Running: {summary.progress}</p>}
        {summary?.status === "failed" && <p className="notice bad" style={{ marginTop: 10 }}>Run failed: {summary.error}</p>}
        {error && <p className="notice bad" style={{ marginTop: 10 }}>{error}</p>}
      </div>

      {runId && (
        <>
          <div className="tabs">
            {TABS.map(([key, label]) => (
              <button key={key} className={tab === key ? "active" : ""}
                      onClick={() => go({ page: "session", sessionId, runId, tab: key })}>
                {label}
              </button>
            ))}
          </div>
          <div className="tabpanel">
            {!result ? (
              <p className="muted">{summary?.status === "completed" ? "Loading run…" : "No result for this run yet."}</p>
            ) : (
              <TabContent tab={tab} ctx={ctx} />
            )}
          </div>
        </>
      )}
    </div>
  );

  return (
    <PdfContext.Provider value={pdfApi}>
      <main className={pdf ? "with-pdf" : ""}>
        {content}
        {pdf && (
          <aside className="pdf-pane">
            <div className="row pdf-head">
              <span className="grow small">
                {session.documents.find((d) => d.sha256 === pdf.sha)?.filename} · page {fmt(pdf.page)}
              </span>
              <a className="btn small" href={api.pdfUrl(pdf.sha, pdf.page)} target="_blank" rel="noreferrer">Open in new tab</a>
              <button className="btn small" onClick={() => setPdf(null)}>Close</button>
            </div>
            <iframe key={`${pdf.sha}-${pdf.page}-${pdf.n}`} src={api.pdfUrl(pdf.sha, pdf.page)} title="PDF" />
          </aside>
        )}
      </main>
    </PdfContext.Provider>
  );
}

function TabContent({ tab, ctx }) {
  switch (tab) {
    case "extraction": return <Extraction {...ctx} />;
    case "matching": return <Matching {...ctx} />;
    case "merge": return <Merge {...ctx} />;
    case "scoring": return <Scoring {...ctx} />;
    case "timeline": return <Timeline {...ctx} />;
    case "truth": return <GroundTruth {...ctx} />;
    case "accuracy": return <Accuracy {...ctx} />;
    default: return <Overview {...ctx} />;
  }
}
