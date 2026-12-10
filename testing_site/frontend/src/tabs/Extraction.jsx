import { useMemo, useState } from "react";
import { Badge, DataTable, Log, PageLink, PagesFor, Stat, fmt, usePdf } from "../ui.jsx";
import { Explain, useDocPicker } from "./common.jsx";

const rowColumns = [
  { key: "sample_id", label: "Sample" },
  { key: "parameter", label: "Parameter" },
  { key: "value", label: "Value", num: true },
  { key: "unit", label: "Unit" },
];

export default function Extraction({ result, shaOf }) {
  const [doc, picker] = useDocPicker(result);
  const [section, setSection] = useState("pages");
  if (!doc) return <p className="muted">No documents.</p>;
  const sha = shaOf[doc.document_id];
  const trace = doc.trace || {};
  const certs = trace.certificates || [];

  return (
    <div>
      {picker}
      <div className="card">
        <h2>Extraction: {doc.filename}</h2>
        <Explain>
          <code>pipeline/smart_parser_two_pass.py · process_generic_report</code> reads the PDF text,
          detects the lab format, splits multi-certificate PDFs, drops non-data pages, runs the
          format's rule-based parser (or Gemini when there is none, or it found nothing), removes junk
          and duplicate rows, and hands back one row per sample × parameter. That table is what the
          live site stores in <code>extracted_parameters</code>.
        </Explain>
        {doc.error && <div className="notice bad">{doc.error}</div>}
        <div className="stats">
          <Stat value={trace.format || "—"} label="detected format" />
          <Stat value={trace.text_engine || "—"} label="text used by parser" />
          <Stat value={`${doc.selected_pages?.length ?? 0}/${doc.pages?.length ?? 0}`} label="pages selected" />
          <Stat value={certs.length} label="certificates" />
          <Stat value={doc.stored_rows?.length ?? 0} label="rows stored" />
        </div>
        <div className="subtabs">
          {[["pages", "Pages"], ["certificates", "Certificates & parser"], ["cleanup", "Removed rows"],
            ["final", "Final extraction"], ["aicheck", "AI check"], ["log", "Parser log"]].map(([k, l]) => (
            <button key={k} className={`btn small ${section === k ? "on" : ""}`} onClick={() => setSection(k)}>{l}</button>
          ))}
        </div>
        {section === "pages" && <Pages doc={doc} sha={sha} />}
        {section === "certificates" && <Certificates doc={doc} sha={sha} />}
        {section === "cleanup" && <Cleanup doc={doc} sha={sha} />}
        {section === "final" && <Final doc={doc} sha={sha} />}
        {section === "aicheck" && <AICheck doc={doc} />}
        {section === "log" && <Log lines={doc.extraction_log} />}
      </div>
    </div>
  );
}

function Pages({ doc, sha }) {
  const { open } = usePdf();
  const trace = doc.trace || {};
  const certOf = {};
  const parserClass = {};
  for (const c of trace.certificates || []) {
    for (const p of c.pages) {
      certOf[p.page_number] = c.certificate;
      parserClass[p.page_number] = p.classification;
    }
  }
  const selected = new Set(doc.selected_pages || []);
  const added = new Set(trace.cover_pages_added || []);
  const rows = (doc.pages || []).map((p) => ({
    ...p,
    selected: selected.has(p.page_number),
    added: added.has(p.page_number),
    certificate: certOf[p.page_number],
    parser_class: parserClass[p.page_number],
  }));
  return (
    <div>
      <Explain>
        Step 1. With no saved page selection the live site processes only pages classified "data"
        (<code>pipeline/page_selection.py · default_selected_pages</code>). Analytico envelopes get their
        cover page back because MV recovery needs it. Inside each certificate the parser input is
        filtered again (<code>filter_non_data_pages</code>), on the parser's own text. Click a row to see the page.
      </Explain>
      <DataTable
        rows={rows}
        rowKey={(r) => r.page_number}
        onRowClick={(r) => open(sha, r.page_number)}
        columns={[
          { key: "page_number", label: "Page", num: true },
          { key: "classification", label: "Class", render: (r) => <Badge tone={r.classification === "data" ? "ok" : ""}>{r.classification}</Badge> },
          { key: "selected", label: "Selected", render: (r) => r.selected ? <Badge tone="ok">yes</Badge> : r.added ? <Badge tone="warn">added (cover)</Badge> : <span className="muted">no</span> },
          { key: "certificate", label: "Certificate", render: (r) => fmt(r.certificate) },
          { key: "parser_class", label: "Kept by page filter", render: (r) => r.parser_class ? (r.parser_class === "data" ? <Badge tone="ok">data</Badge> : <Badge>{r.parser_class}: dropped</Badge>) : <span className="muted">—</span> },
          { key: "text_preview", label: "Text preview", render: (r) => <span className="small muted">{r.text_preview}</span> },
        ]}
      />
    </div>
  );
}

function Certificates({ doc, sha }) {
  const certs = doc.trace?.certificates || [];
  if (!certs.length) return <p className="muted">No certificates reached the parser.</p>;
  return (
    <div>
      <Explain>
        Steps 3–4. Each certificate goes to the parser for the detected format. If that returns
        nothing, fails, or the format is unknown, the certificate yields no rows and is flagged
        (route <code>*_flagged</code>); no AI fills the gap. Gemini rows below only appear in runs
        made before the AI became a checker.
      </Explain>
      {certs.map((c) => {
        const llmRows = c.llm_rows || [];
        const detRows = c.deterministic_rows || [];
        return (
          <div key={c.certificate} className="card" style={{ background: "var(--surface-2)" }}>
            <div className="row">
              <strong>Certificate {c.certificate}</strong>
              <Badge tone={/llm|_flagged/.test(String(c.route)) ? "warn" : "ok"}>{c.route || "no route"}</Badge>
              <span className="muted small">
                pages {c.pages.map((p) => p.page_number).join(", ")}
                {c.page_filter_fell_back ? " · page filter kept everything (no data pages found)" : ""}
              </span>
            </div>
            {c.parser_error && <div className="notice bad" style={{ marginTop: 8 }}>Parser error: {c.parser_error}</div>}
            {c.llm_error && <div className="notice bad" style={{ marginTop: 8 }}>LLM {c.llm_error.error_type} error: {c.llm_error.error}</div>}
            <p className="small">
              Rule-based parser ({c.format}): {c.deterministic_attempted ? `${detRows.length} rows` : "not attempted"}
              {c.llm_meta && <> · Gemini: {llmRows.length} rows, model {c.llm_meta.model_used}, {c.llm_meta.attempts} attempt(s){c.llm_meta.truncated ? ", prompt truncated" : ""}{c.llm_meta.flagged_row_count ? `, ${c.llm_meta.flagged_row_count} flagged` : ""}</>}
              {" · "}{c.junk_removed?.length || 0} junk rows removed
            </p>
            {llmRows.length > 0 && (
              <details open>
                <summary>Gemini rows</summary>
                <DataTable rows={llmRows} columns={[...rowColumns,
                  { key: "extraction_confidence", label: "Confidence", num: true },
                  { key: "param_recognized", label: "Param known", render: (r) => fmt(r.param_recognized) },
                  { key: "unit_recognized", label: "Unit known", render: (r) => fmt(r.unit_recognized) },
                  { key: "pages", label: "Found on", render: (r) => <PagesFor doc={doc} sha={sha} parameter={r.parameter} value={r.value} /> },
                ]} />
              </details>
            )}
            {detRows.length > 0 && (
              <details>
                <summary>Rule-based parser rows ({detRows.length})</summary>
                <DataTable rows={detRows} columns={[...rowColumns,
                  { key: "pages", label: "Found on", render: (r) => <PagesFor doc={doc} sha={sha} parameter={r.parameter} value={r.value} /> },
                ]} />
              </details>
            )}
          </div>
        );
      })}
    </div>
  );
}

function AICheck({ doc }) {
  const check = doc.ai_check || {};
  const result = check.result;
  return (
    <div>
      <Explain>
        Advice only (<code>pipeline/ai_crosscheck.py</code>): Gemini reads the PDF on its own and its
        reading is compared with the parser's. Nothing here changes a value. The live site runs this
        after an upload for the reasons below, and on a few random documents each day.
      </Explain>
      <p className="small">
        Reasons the backend would check this document: {check.reasons?.length ? check.reasons.join(", ") : "none"}
        {" · "}layout fingerprint <code>{check.fingerprint || "—"}</code>
      </p>
      {check.error && <div className="notice bad">{check.error}</div>}
      {!result && !check.error && <p className="muted">Not run: tick "Run the AI cross-check" before running the pipeline.</p>}
      {result && (
        <>
          <div className="stats">
            {Object.entries(result.counts || {}).map(([k, v]) => <Stat key={k} value={v} label={k.replaceAll("_", " ")} />)}
            <Stat value={result.agreement_rate == null ? "—" : `${Math.round(result.agreement_rate * 100)}%`} label="agreement" />
            <Stat value={result.model || "—"} label="model" />
          </div>
          <DataTable rows={result.examples || []} empty="No differences." columns={[
            { key: "kind", label: "Kind" }, { key: "sample_id", label: "Sample" },
            { key: "parameter", label: "Parameter" }, { key: "canonical", label: "Canonical" },
            { key: "parser_value", label: "Parser" }, { key: "ai_value", label: "Gemini" },
            { key: "unit", label: "Unit" }, { key: "page", label: "Page", num: true },
          ]} />
        </>
      )}
    </div>
  );
}

function Cleanup({ doc, sha }) {
  const trace = doc.trace || {};
  const junk = (trace.certificates || []).flatMap((c) => (c.junk_removed || []).map((r) => ({ ...r, certificate: c.certificate })));
  return (
    <div>
      <Explain>
        Rows the extractor threw away. <strong>Junk</strong>: chromatogram peaks, field data and
        counts (<code>_filter_junk_rows</code>). <strong>Duplicates</strong>: a second row for the same
        sample and parameter; the first one wins and the unit is not compared
        (<code>_deduplicate_extractions</code>). Check the duplicates: if the two values differ, the
        one kept depends on page order.
      </Explain>
      <h3>Duplicates removed ({trace.dedup_removed?.length || 0})</h3>
      <DataTable rows={trace.dedup_removed || []} empty="None." columns={[...rowColumns,
        { key: "kept", label: "Kept instead", render: (r) => {
          const kept = (doc.stored_rows || []).find((k) => k.sample_id === r.sample_id && k.parameter === r.parameter);
          if (!kept) return "—";
          const same = String(kept.value) === String(r.value) && String(kept.unit || "") === String(r.unit || "");
          return same ? <span className="muted">same value</span> : <Badge tone="warn">{kept.value} {kept.unit}</Badge>;
        } },
        { key: "pages", label: "Found on", render: (r) => <PagesFor doc={doc} sha={sha} parameter={r.parameter} value={r.value} /> },
      ]} />
      <h3>Junk removed ({junk.length})</h3>
      <DataTable rows={junk} empty="None." columns={[{ key: "certificate", label: "Cert", num: true }, ...rowColumns]} />
      {trace.qualifiers?.length > 0 && (
        <>
          <h3>Qualifiers dropped ({trace.qualifiers.length})</h3>
          <Explain>The parser noted these qualifiers; the column is removed before storing.</Explain>
          <DataTable rows={trace.qualifiers} columns={[
            { key: "sample_id", label: "Sample" }, { key: "parameter", label: "Parameter" }, { key: "qualifier", label: "Qualifier" },
          ]} />
        </>
      )}
    </div>
  );
}

function Final({ doc, sha }) {
  const [sample, setSample] = useState("");
  const rows = doc.stored_rows || [];
  const samples = useMemo(() => [...new Set(rows.map((r) => r.sample_id))], [rows]);
  const shown = sample ? rows.filter((r) => r.sample_id === sample) : rows;
  return (
    <div>
      <Explain>
        Step 5. The extraction exactly as the live site stores it: values as text, the{" "}
        <code>source_format</code> tag the merge uses to decide each sample's role, and{" "}
        <code>__meta_*</code> rows that carry merge keys. "Found on" searches the parser's page text
        for the label; parsers don't record page numbers.
      </Explain>
      <div className="row" style={{ marginBottom: 8 }}>
        <select value={sample} onChange={(e) => setSample(e.target.value)}>
          <option value="">All {samples.length} samples</option>
          {samples.map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      <DataTable rows={shown} columns={[...rowColumns,
        { key: "source_format", label: "Source format" },
        { key: "pages", label: "Found on", render: (r) => <PagesFor doc={doc} sha={sha} parameter={r.parameter} value={r.value} /> },
      ]} rowClass={(r) => (r.parameter.startsWith("__") ? "muted" : "")} />
    </div>
  );
}
