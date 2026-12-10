import { Badge, Stat, fmt } from "../ui.jsx";
import { Explain } from "./common.jsx";

function docSteps(doc) {
  const t = doc.trace || {};
  const certs = t.certificates || [];
  const junk = certs.reduce((n, c) => n + (c.junk_removed?.length || 0), 0);
  const flagged = certs.some((c) => String(c.route || "").endsWith("_flagged"));
  const matched = (doc.samples || []).reduce((n, s) => n + s.matched_count, 0);
  const failedCerts = certs.filter((c) => c.parser_error || c.llm_error).length;
  const check = doc.ai_check || {};
  const counts = check.result?.counts;
  return [
    { t: "Pages", d: `${doc.pages?.length ?? "?"} pages, ${doc.selected_pages?.length ?? "?"} selected as data` },
    { t: "Format", d: t.format || "not detected", tone: t.format === "unknown" || t.format === "invalid" ? "bad" : t.format_warning ? "warn" : "" },
    { t: "Certificates", d: `${certs.length} · ${flagged ? "unreadable certificate flagged" : "rule-based parser"}${failedCerts ? ` · ${failedCerts} failed` : ""}`, tone: failedCerts ? "bad" : flagged ? "warn" : "" },
    { t: "Extracted", d: `${doc.stored_rows?.length ?? 0} rows · ${junk} junk and ${t.dedup_removed?.length || 0} duplicate rows removed`, tone: doc.stored_rows?.length ? "" : "bad" },
    { t: "Matched", d: `${doc.samples?.length || 0} samples · ${matched} canonical values`, tone: matched ? "" : "warn" },
    { t: "AI check", d: check.error ? `error: ${check.error}`
        : counts ? `${counts.agree} agree · ${counts.value_differs} differ · ${counts.parser_missing} missed by parser`
        : check.reasons?.length ? `backend would check: ${check.reasons.join(", ")}` : "not needed",
      tone: check.error ? "bad" : counts && (counts.value_differs || counts.parser_missing) ? "warn" : "" },
  ];
}

export default function Overview({ result, summary }) {
  const merge = result.merge;
  const collisions = result.samples.filter((s) => s.kind === "document" && s.documents.length > 1);
  const settings = result.settings;
  const version = result.code_version || {};

  return (
    <div>
      <div className="card">
        <h2>This run</h2>
        <div className="stats">
          <Stat value={result.documents.length} label="PDFs" />
          <Stat value={result.documents.reduce((n, d) => n + (d.stored_rows?.length || 0), 0)} label="extracted rows" />
          <Stat value={merge.pairings.length} label="merged pairs" />
          <Stat value={result.samples.length} label="scored samples" />
          <Stat value={`${Math.round(result.duration_ms / 100) / 10}s`} label="run time" />
        </div>
        <p className="small muted">
          Code {version.branch}@{version.commit}
          {version.uncommitted_changes?.length ? ` with ${version.uncommitted_changes.length} uncommitted changes (${version.uncommitted_changes.join(", ")})` : ", no uncommitted changes"}
          {" · "}Gemini {settings.llm_active ? <Badge tone="info">on</Badge> : <Badge>off</Badge>}
          {" · "}min confidence {settings.min_confidence} · rules {settings.rules_db} · started {summary?.started}
        </p>
      </div>

      {result.documents.map((doc) => (
        <div className="card" key={doc.document_id}>
          <h2>{doc.filename}</h2>
          {doc.error && <div className="notice bad">Extraction failed: {doc.error}</div>}
          {doc.trace?.format_warning && <div className="notice">{doc.trace.format_warning}</div>}
          {(doc.trace?.validation_warnings || []).map((w, i) => <div className="notice" key={i}>{w.replace(/^[⚠️\s]+/u, "")}</div>)}
          {doc.trace?.text_engine_error && <div className="notice">pdftotext unavailable, fell back to PyMuPDF text: {doc.trace.text_engine_error}</div>}
          <div className="flow">
            {docSteps(doc).map((s) => (
              <div key={s.t} className={`step ${s.tone || ""}`}>
                <div className="t">{s.t}</div>
                <div className="d">{s.d}</div>
              </div>
            ))}
          </div>
        </div>
      ))}

      <div className="card">
        <h2>Across the session</h2>
        <div className="flow">
          <div className="step"><div className="t">Merge</div><div className="d">
            {merge.pairings.length} paired · {merge.wbo_only.length} WBO-only · {merge.orphan_supplements.length} orphan supplements · {merge.failed_recoveries.length} failed recoveries
          </div></div>
          <div className="step"><div className="t">Scoring</div><div className="d">
            {result.samples.length} samples scored against the targets in {settings.rules_db}
          </div></div>
        </div>
        {merge.pairings.some((p) => p.row_count_mismatch) && (
          <div className="notice bad">A merged sample rebuilt a different number of rows than the proposal implied: the propose and approve paths have diverged.</div>
        )}
        {collisions.length > 0 && (
          <div className="notice">
            {collisions.length} sample id{collisions.length > 1 ? "s appear" : " appears"} in more than one PDF ({collisions.map((s) => s.sample_id).join(", ")}).
            The live site stores scores per sample id, so these documents' values are combined into one sample, the most recent write winning per parameter. See Scoring for which document each value came from.
          </div>
        )}
      </div>

      <div className="card">
        <h2>What this run does not reproduce</h2>
        <ul className="small muted">
          <li>Anything that only exists in database queries: the analysis data view's <code>DISTINCT ON</code>, and a merge proposal overwriting a renamed sample's display name.</li>
          <li>Documents processed at different times: here every PDF is processed in upload order in one go, then merged. On the live site a merge only happens when someone presses "pair reports".</li>
          <li>Gemini is not deterministic. With it on, two runs of the same PDF can differ.</li>
          <li>Other samples in the same live account: a sample id that already exists there would combine with these values.</li>
        </ul>
      </div>
    </div>
  );
}
