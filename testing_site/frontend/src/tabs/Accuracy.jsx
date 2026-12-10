import { useEffect, useState } from "react";
import { api } from "../api.js";
import { go } from "../router.js";
import { Badge, DataTable, Stat, fmt, pct } from "../ui.jsx";
import { Explain } from "./common.jsx";

const STATUS_TONE = { correct: "ok", wrong_value: "bad", wrong_unit: "warn", extra: "bad", missed: "bad", unreviewed: "" };

function versionLabel(v) {
  if (!v) return "unknown code";
  return `${v.branch}@${v.commit}${v.uncommitted_changes?.length ? ` + ${v.uncommitted_changes.length} uncommitted` : ""}`;
}

function Changes({ title, changes, fmtValue = fmt }) {
  if (!changes) return null;
  return (
    <div>
      <h3>{title}: {changes.total === 0 ? <Badge tone="ok">no change</Badge> : <Badge tone="warn">{changes.total} changed</Badge>}</h3>
      {changes.total > 0 && (
        <DataTable
          rows={[
            ...changes.changed.map((c) => ({ ...c, kind: "changed" })),
            ...changes.added.map((c) => ({ ...c, kind: "added" })),
            ...changes.removed.map((c) => ({ ...c, kind: "removed" })),
          ]}
          columns={[
            { key: "kind", label: "", render: (r) => <Badge tone={r.kind === "changed" ? "warn" : r.kind === "added" ? "info" : "bad"}>{r.kind}</Badge> },
            { key: "key", label: "What" },
            { key: "before", label: "Before", render: (r) => fmtValue(r.before) },
            { key: "after", label: "After", render: (r) => fmtValue(r.after) },
          ]}
        />
      )}
    </div>
  );
}

function GroundTruthResult({ g }) {
  const ex = g.extraction;
  const notCorrect = ex.rows.filter((r) => r.status !== "correct" && r.status !== "unreviewed");
  const d = g.downstream;
  return (
    <div>
      <h3>Extraction vs ground truth</h3>
      <p className="small muted">Reviewed by {g.reviewed_by || "—"}, saved {g.updated?.replace("T", " ").slice(0, 16)}.</p>
      <div className="stats">
        <Stat value={pct(ex.precision)} label="precision (extracted rows that are right)" tone={ex.precision === 1 ? "ok" : "warn"} />
        <Stat value={pct(ex.recall)} label="recall (expected values found right)" tone={ex.recall === 1 ? "ok" : "warn"} />
        <Stat value={pct(ex.reviewed_fraction)} label="of extracted rows reviewed" />
        {Object.entries(ex.counts).map(([k, v]) => <Stat key={k} value={v} label={k.replace("_", " ")} tone={v && k !== "correct" && k !== "unreviewed" ? "bad" : undefined} />)}
      </div>
      {notCorrect.length > 0 && (
        <DataTable rows={notCorrect} columns={[
          { key: "status", label: "Result", render: (r) => <Badge tone={STATUS_TONE[r.status]}>{r.status.replace("_", " ")}</Badge> },
          { key: "sample_id", label: "Sample" },
          { key: "parameter", label: "Parameter" },
          { key: "actual_value", label: "Extracted", render: (r) => r.actual_value === null || r.actual_value === undefined ? "—" : `${r.actual_value} ${r.actual_unit || ""}` },
          { key: "expected_value", label: "Expected", render: (r) => r.status === "extra" ? "should not exist" : `${fmt(r.expected_value)} ${r.expected_unit || ""}` },
        ]} />
      )}

      <h3>Matching vs expected matches</h3>
      {g.matching.rows.length === 0 ? <p className="muted small">No expected matches set.</p> : (
        <>
          <p className="small">{g.matching.counts.correct} correct · {g.matching.counts.wrong} wrong · {g.matching.counts.unmatched} unmatched · {g.matching.counts.not_extracted} not extracted · accuracy {pct(g.matching.accuracy)}</p>
          <DataTable rows={g.matching.rows.filter((r) => r.status !== "correct")} empty="Every expected match is right." columns={[
            { key: "status", label: "Result", render: (r) => <Badge tone={r.status === "correct" ? "ok" : "bad"}>{r.status}</Badge> },
            { key: "parameter", label: "Lab label" },
            { key: "expected", label: "Expected", render: (r) => r.expected || "should not score" },
            { key: "actual", label: "Matched to", render: (r) => r.actual.map((a) => a || "not scored").join(", ") || "—" },
          ]} />
        </>
      )}

      {d && (
        <>
          <h3>What the extraction errors cost</h3>
          <Explain>
            The ground-truth extraction run through the same matching and scoring (same Gemini name
            cache, no new LLM calls), compared with this run's per-document results. Differences
            here are caused by extraction errors alone. Merging is not included.
          </Explain>
          <div className="stats">
            <Stat value={d.values_affected} label="canonical values differ" tone={d.values_affected ? "bad" : "ok"} />
            <Stat value={d.scores_affected} label="target scores differ" tone={d.scores_affected ? "bad" : "ok"} />
            <Stat value={pct(d.max_score_change)} label="largest score change" />
          </div>
          {d.samples.filter((s) => s.value_changes.length || s.score_changes.length || !s.in_actual || !s.in_truth).map((s) => (
            <div key={s.sample_id} style={{ marginBottom: 10 }}>
              <strong>{s.sample_id}</strong>
              {!s.in_actual && <Badge tone="bad">missing from this run</Badge>}
              {!s.in_truth && <Badge tone="bad">not in ground truth</Badge>}
              <div className="row" style={{ alignItems: "flex-start" }}>
                <div className="grow">
                  <DataTable rows={s.value_changes} filter={false} empty="Values match." columns={[
                    { key: "parameter", label: "Canonical" }, { key: "actual", label: "This run", num: true }, { key: "truth", label: "From ground truth", num: true },
                  ]} />
                </div>
                <div className="grow">
                  <DataTable rows={s.score_changes} filter={false} empty="Scores match." columns={[
                    { key: "target", label: "Target" },
                    { key: "actual", label: "This run", num: true, render: (r) => pct(r.actual) },
                    { key: "truth", label: "From ground truth", num: true, render: (r) => pct(r.truth) },
                  ]} />
                </div>
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  );
}

export default function Accuracy({ sessionId, runId, result }) {
  const [acc, setAcc] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    setAcc(null);
    api.accuracy(sessionId, runId).then(setAcc).catch((e) => setError(e.message));
  }, [sessionId, runId]);

  if (error) return <div className="notice bad">{error}</div>;
  if (!acc) return <p className="muted">Grading… (a ground-truth rerun of matching and scoring can take a few seconds)</p>;

  return (
    <div>
      <div className="card">
        <h2>Accuracy</h2>
        <Explain>
          Two checks. <strong>Ground truth</strong> says whether the pipeline is right, as far as a
          person has checked. <strong>Previous run</strong> says whether anything changed since the last
          time this PDF was run, and on which code version, so a code change's effect is visible even
          where nobody has checked the values.
        </Explain>
      </div>
      {acc.documents.map((doc) => (
        <div className="card" key={doc.document_id}>
          <h2>{doc.filename}</h2>
          {doc.ground_truth ? <GroundTruthResult g={doc.ground_truth} /> : (
            <div className="notice info">
              No ground truth for this PDF yet.{" "}
              <button className="linkish" onClick={() => go({ page: "session", sessionId, runId, tab: "truth" })}>Review it on the Ground truth tab.</button>
            </div>
          )}
          <h3>Compared with the previous run of this PDF</h3>
          {!doc.previous_run ? <p className="muted small">This is the first completed run of this file.</p> : (
            <div>
              <p className="small">
                Run {doc.previous_run.run_id} ({versionLabel(doc.previous_run.code_version)}
                {doc.previous_run.settings?.llm_active ? ", Gemini on" : ", Gemini off"}) →
                this run ({versionLabel(acc.code_version)}{result.settings.llm_active ? ", Gemini on" : ", Gemini off"})
                {doc.previous_run.session_id !== sessionId && <span className="muted"> · previous run was in another session</span>}
              </p>
              {Object.keys(doc.previous_run.diff.facts).length > 0 && (
                <div className="notice">
                  {Object.entries(doc.previous_run.diff.facts).map(([k, v]) => <div key={k}>{k}: {fmt(v.before)} → {fmt(v.after)}</div>)}
                </div>
              )}
              <Changes title="Extracted rows" changes={doc.previous_run.diff.extraction} />
              <Changes title="Canonical values" changes={doc.previous_run.diff.canonical_values} />
              <Changes title="Scores for this PDF's own samples" changes={doc.previous_run.diff.document_scores} fmtValue={pct} />
            </div>
          )}
        </div>
      ))}
      <div className="card">
        <h2>The session compared with its previous run</h2>
        {!acc.session_previous_run ? <p className="muted small">This is the session's first completed run.</p> : (
          <div>
            <p className="small">Run {acc.session_previous_run.run_id} ({versionLabel(acc.session_previous_run.code_version)}) → this run ({versionLabel(acc.code_version)})</p>
            <Changes title="Merge pairings" changes={acc.session_previous_run.diff.pairings} />
            <Changes title="Final values" changes={acc.session_previous_run.diff.final_values} />
            <Changes title="Final scores" changes={acc.session_previous_run.diff.final_scores} fmtValue={pct} />
          </div>
        )}
      </div>
    </div>
  );
}
