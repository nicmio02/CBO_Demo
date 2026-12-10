import { Badge, DataTable, fmt } from "../ui.jsx";
import { Explain, useDocPicker } from "./common.jsx";

export default function Timeline({ result }) {
  const [doc, picker] = useDocPicker(result);
  if (!doc) return <p className="muted">No documents.</p>;
  const sampleRows = (doc.samples || []).map((s) => ({
    stage: "sample_matching", event_type: "route", label: s.route,
    duration_ms: s.duration_ms, metadata: { sample_id: s.sample_id, input_rows: s.input_rows.length, matched_count: s.matched_count },
  }));
  const rows = [...(doc.events || []), ...sampleRows];
  return (
    <div>
      {picker}
      <div className="card">
        <h2>Timeline: {doc.filename}</h2>
        <Explain>
          The same telemetry the extractor sends to the live site's processing monitor
          (<code>processing_run_events</code>), plus one row per matched sample.
          Extraction took {fmt(doc.extraction_ms)} ms.
        </Explain>
        <DataTable rows={rows} columns={[
          { key: "stage", label: "Stage", render: (r) => <code>{r.stage}</code> },
          { key: "event_type", label: "Type", render: (r) => <Badge tone={r.event_type === "error" ? "bad" : r.event_type === "degraded" ? "warn" : ""}>{r.event_type}</Badge> },
          { key: "label", label: "Event" },
          { key: "duration_ms", label: "ms", num: true },
          { key: "metadata", label: "Details", render: (r) => (
            <span className="small mono">{Object.entries(r.metadata || {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</span>
          ) },
        ]} />
      </div>
    </div>
  );
}
