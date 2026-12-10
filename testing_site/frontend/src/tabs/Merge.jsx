import { useState } from "react";
import { Badge, DataTable, Log, fmt } from "../ui.jsx";
import { Explain } from "./common.jsx";
import { DiagnosticTable, FinalValues } from "./Matching.jsx";

function rowsOf(result, documentId, sampleId) {
  const doc = result.documents.find((d) => d.document_id === documentId);
  return (doc?.stored_rows || []).filter((r) => r.sample_id === sampleId && !r.parameter.startsWith("__"));
}

function Pairing({ p, result, nameOf }) {
  const [open, setOpen] = useState(false);
  const wboRows = rowsOf(result, p.wbo.document_id, p.wbo.sample_id);
  const suppRows = rowsOf(result, p.supplement.document_id, p.supplement.sample_id);
  const wboParams = new Set(wboRows.map((r) => r.parameter.toLowerCase()));
  const rebuiltParams = new Set(p.rebuilt_rows.map((r) => r.parameter.toLowerCase()));
  const overlapParams = new Set(p.overlaps.map((o) => o.param.toLowerCase()));
  const gapFilled = suppRows.filter((r) => !wboParams.has(r.parameter.toLowerCase()) && rebuiltParams.has(r.parameter.toLowerCase()));
  const dropped = suppRows.filter((r) => !rebuiltParams.has(r.parameter.toLowerCase()) && !overlapParams.has(r.parameter.toLowerCase()));

  return (
    <div className="card" style={{ background: "var(--surface-2)" }}>
      <div className="row">
        <strong>{p.display_name}</strong>
        <Badge tone="accent">Case {p.case}</Badge>
        <span className="small muted">
          key: point <code>{fmt(p.match_key.point)}</code>{p.match_key.layer ? <> layer <code>{p.match_key.layer}</code></> : null}
          {" · "}grain size from {p.grain_size_source} · id <code>{p.sample_id}</code>
        </span>
      </div>
      <p className="small">
        WBO <strong>{p.wbo.sample_id}</strong> ({nameOf[p.wbo.document_id]}, {p.wbo.source_format}) +
        supplement <strong>{p.supplement.sample_id}</strong> ({nameOf[p.supplement.document_id]}, {p.supplement.source_format})
        {" → "}{wboRows.length} WBO rows + {gapFilled.length} filled from the supplement, {p.overlaps.length} overlaps (WBO kept), {dropped.length} supplement rows dropped
        {" → "}{p.match?.matched_count ?? 0} canonical values
      </p>
      {p.row_count_mismatch && <div className="notice bad">Approval rebuilt {p.rebuilt_rows.length} rows; the proposal implied a different count. The propose and approve rules have diverged.</div>}
      {p.match?.error && <div className="notice bad">Matching failed: {p.match.error}</div>}
      <button className="btn small" onClick={() => setOpen(!open)}>{open ? "Hide details" : "Show details"}</button>
      {open && (
        <div>
          <h3>Overlaps: both reports have the parameter; WBO wins (rule 1.1)</h3>
          <DataTable rows={p.overlaps} empty="None." columns={[
            { key: "param", label: "Parameter" },
            { key: "wbo_value", label: "WBO value", render: (o) => `${o.wbo_value} ${o.wbo_unit}` },
            { key: "supplement_value", label: "Supplement value", render: (o) => `${o.supplement_value} ${o.supplement_unit}` },
            { key: "agree", label: "", render: (o) => String(o.wbo_value) === String(o.supplement_value) ? <Badge tone="ok">same</Badge> : <Badge tone="warn">differs</Badge> },
          ]} />
          <h3>Filled from the supplement (rule 1.2)</h3>
          <DataTable rows={gapFilled} empty="None." columns={[
            { key: "parameter", label: "Parameter" }, { key: "value", label: "Value", num: true }, { key: "unit", label: "Unit" },
          ]} />
          <h3>Supplement rows dropped</h3>
          <Explain>Grain size from the supplement is dropped whenever the WBO reports any grain size (rule 1.3), so two methods never compete for one canonical.</Explain>
          <DataTable rows={dropped} empty="None." columns={[
            { key: "parameter", label: "Parameter" }, { key: "value", label: "Value", num: true }, { key: "unit", label: "Unit" },
          ]} />
          {p.match && (
            <>
              <h3>Matching the merged rows</h3>
              <Explain>Approval re-runs the matcher on the rebuilt rows, without the document-level Gemini cache (<code>merger_service._score_and_persist_sample</code>).</Explain>
              <DiagnosticTable rows={p.match.diagnostic} />
              <details><summary>Matcher log</summary><Log lines={p.match.log} /></details>
              <h3>Stored values</h3>
              <FinalValues values={p.match.values} />
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default function Merge({ result }) {
  const merge = result.merge;
  const nameOf = Object.fromEntries(result.documents.map((d) => [d.document_id, d.filename]));

  return (
    <div>
      <div className="card">
        <h2>Merge</h2>
        <Explain>
          <code>pipeline/sample_merger.py</code> pairs each environmental (WBO) sample with its
          agronomic supplement (BemestingsWijzer) before scoring. Every sample gets a role from its{" "}
          <code>source_format</code>, and a match key is built per case:
          A · AQUON with AQUON (monsterpuntcode) · B · Analytico with a standalone BW (BW-number + layer in the sample id) ·
          C · Omegam with its embedded BW (MV number in the reference) · D · Analytico with an Analytico-envelope BW (MV + layer).
          Samples with equal keys are merged: WBO values win, the supplement fills gaps. The live site
          runs this when someone presses "pair reports" and approves every pairing straight away.
        </Explain>
        {result.documents.length < 2 && <div className="notice info">Only one PDF in this session. Add the matching WBO or BemestingsWijzer to see a pairing.</div>}
        <h3>Samples and roles</h3>
        <DataTable rows={merge.document_samples} columns={[
          { key: "document_id", label: "PDF", render: (r) => nameOf[r.document_id] },
          { key: "sample_id", label: "Sample" },
          { key: "source_format", label: "Format" },
          { key: "role", label: "Role", render: (r) => <Badge tone={r.role === "wbo" ? "accent" : r.role === "supplement" ? "info" : "warn"}>{r.role}</Badge> },
          { key: "row_count", label: "Rows", num: true },
          { key: "meta", label: "Merge-key fields", render: (r) => Object.entries(r.meta || {}).map(([k, v]) => <div key={k} className="small"><code>{k.replace("__meta_", "")}</code> {fmt(v)}</div>) },
        ]} />
      </div>

      <div className="card">
        <h2>Pairings ({merge.pairings.length})</h2>
        {merge.pairings.length === 0 && <p className="muted">No pairs were found.</p>}
        {merge.pairings.map((p) => <Pairing key={p.sample_id} p={p} result={result} nameOf={nameOf} />)}
      </div>

      <div className="card">
        <h2>Not paired</h2>
        <h3>WBO samples without a supplement ({merge.wbo_only.length}): scored on their own</h3>
        <DataTable rows={merge.wbo_only} empty="None." columns={[
          { key: "sample_id", label: "Sample" }, { key: "document_id", label: "PDF", render: (r) => nameOf[r.document_id] },
          { key: "source_format", label: "Format" },
        ]} />
        <h3>Supplements without a WBO ({merge.orphan_supplements.length})</h3>
        <Explain>
          An AQUON supplement stays unscored. A BemestingsWijzer is rescored on its own, with its
          50 µm NIRS grain size renamed to the nearest WBO fraction (<code>map_bw_grain_size_for_orphan</code>).
          The rescore replaces its upload-time values.
        </Explain>
        <DataTable rows={merge.orphan_supplements} empty="None." columns={[
          { key: "sample_id", label: "Sample" }, { key: "document_id", label: "PDF", render: (r) => nameOf[r.document_id] },
          { key: "source_format", label: "Format" },
          { key: "grain_size_mapped", label: "Rescored", render: (r) => r.grain_size_mapped ? <Badge tone="info">yes · {r.rescore?.matched_count ?? 0} values</Badge> : <Badge>no, unscored</Badge> },
        ]} />
        <h3>Failed MV recoveries ({merge.failed_recoveries.length})</h3>
        <Explain>An envelope sample whose MV number couldn't be recovered is held back for review, never scored on its own, to avoid a false orphan.</Explain>
        <DataTable rows={merge.failed_recoveries} empty="None." columns={[
          { key: "sample_id", label: "Sample" }, { key: "document_id", label: "PDF", render: (r) => nameOf[r.document_id] },
        ]} />
      </div>
    </div>
  );
}
