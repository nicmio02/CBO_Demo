import { createContext, useContext, useMemo, useState } from "react";

// ── PDF pane context: any view can ask to show a page of a document ────────

export const PdfContext = createContext({ open: () => {} });
export const usePdf = () => useContext(PdfContext);

export function PageLink({ sha, page, children }) {
  const { open } = usePdf();
  if (!sha || !page) return children ?? null;
  return (
    <button className="linkish" onClick={() => open(sha, page)} title="Show this page">
      {children ?? `p.${page}`}
    </button>
  );
}

// ── Formatting ─────────────────────────────────────────────────────────────

export function fmt(value, digits = 4) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") {
    if (Number.isInteger(value)) return String(value);
    return String(Number(value.toFixed(digits)));
  }
  if (Array.isArray(value)) return value.map((v) => fmt(v, digits)).join(" / ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export const pct = (value) =>
  value === null || value === undefined ? "—" : `${Math.round(value * 1000) / 10}%`;

export function Badge({ tone, children, title }) {
  return (
    <span className={`badge ${tone || ""}`} title={title}>
      {children}
    </span>
  );
}

export function Stat({ value, label, tone }) {
  return (
    <div className="stat">
      <div className="v" style={tone ? { color: `var(--${tone})` } : undefined}>
        {value}
      </div>
      <div className="l">{label}</div>
    </div>
  );
}

export function Log({ lines }) {
  if (!lines || !lines.length) return <p className="muted small">Nothing logged.</p>;
  return (
    <div className="log">
      {lines.map((line, i) => (
        <div key={i} className={line.split(":")[0]}>
          {line}
        </div>
      ))}
    </div>
  );
}

// ── Table with a filter box ────────────────────────────────────────────────
// columns: [{ key, label, render?(row), num?, width? }]

export function DataTable({ rows, columns, onRowClick, rowKey, selectedKey, filter = true,
                            limit = 500, empty = "No rows.", rowClass }) {
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const filtered = useMemo(() => {
    if (!query.trim()) return rows;
    const q = query.trim().toLowerCase();
    return rows.filter((row) =>
      columns.some((c) => String(row[c.key] ?? "").toLowerCase().includes(q)),
    );
  }, [rows, columns, query]);
  const shown = showAll ? filtered : filtered.slice(0, limit);

  return (
    <div>
      {filter && rows.length > 8 && (
        <div className="row" style={{ marginBottom: 6 }}>
          <input
            placeholder="Filter…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            style={{ width: 260 }}
          />
          <span className="muted small">
            {filtered.length} of {rows.length}
          </span>
        </div>
      )}
      {filtered.length === 0 ? (
        <p className="muted small">{empty}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.key} className={c.num ? "num" : ""} style={c.width ? { width: c.width } : undefined}>
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.map((row, i) => {
                const key = rowKey ? rowKey(row) : i;
                const classes = [
                  onRowClick ? "clickable" : "",
                  selectedKey !== undefined && key === selectedKey ? "selected" : "",
                  rowClass ? rowClass(row) : "",
                ].join(" ");
                return (
                  <tr key={key} className={classes} onClick={onRowClick ? () => onRowClick(row) : undefined}>
                    {columns.map((c) => (
                      <td key={c.key} className={c.num ? "num" : ""}>
                        {c.render ? c.render(row) : fmt(row[c.key])}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {!showAll && filtered.length > limit && (
        <button className="btn small" style={{ marginTop: 6 }} onClick={() => setShowAll(true)}>
          Show all {filtered.length}
        </button>
      )}
    </div>
  );
}

// ── Where in the PDF a value came from ─────────────────────────────────────
// Parsers do not record page numbers, so this searches the text the parser
// read for the parameter label (and the value, when it helps narrow it down).

function norm(text) {
  return String(text ?? "").toLowerCase().replace(/\s+/g, " ").trim();
}

export function findPages(doc, parameter, value) {
  const trace = doc?.trace || {};
  const pages = trace.parser_pages?.length
    ? trace.parser_pages
    : (trace.pymupdf_pages || []).map((text, i) => ({ page_number: i + 1, text }));
  const label = norm(parameter);
  if (!label || label.startsWith("__")) return [];
  const withLabel = pages.filter((p) => norm(p.text).includes(label));
  if (withLabel.length <= 1 || value === null || value === undefined) {
    return withLabel.map((p) => p.page_number);
  }
  const v = norm(value);
  const vComma = v.replace(".", ",");
  const both = withLabel.filter((p) => {
    const t = norm(p.text);
    return t.includes(v) || t.includes(vComma);
  });
  return (both.length ? both : withLabel).map((p) => p.page_number);
}

export function PagesFor({ doc, sha, parameter, value }) {
  const found = findPages(doc, parameter, value);
  if (!found.length) return <span className="muted">—</span>;
  return (
    <span>
      {found.slice(0, 4).map((p, i) => (
        <span key={p}>
          {i > 0 && ", "}
          <PageLink sha={sha} page={p} />
        </span>
      ))}
      {found.length > 4 && <span className="muted"> +{found.length - 4}</span>}
    </span>
  );
}

// ── Status tones ───────────────────────────────────────────────────────────

export function matchTone(row) {
  const s = row.status;
  const src = row.conversion_source;
  if (s === "ok" && src === "alias") return "ok";
  if (s === "ok" && src === "ai") return "info";
  if (s === "ok" || s === "calculated") return "accent";
  if (s === "skipped_known_irrelevant") return "";
  if (s === "no_match" || s === "llm_unavailable" || s === "value_parse_error") return "bad";
  if (String(s).startsWith("low_confidence")) return "warn";
  return "warn";
}

export function matchGroup(row) {
  const s = row.status;
  const src = row.conversion_source || "";
  if (s === "skipped_known_irrelevant") return "skipped";
  if (s === "ok" && src === "alias") return "alias";
  if (s === "ok" && src === "ai") return "ai";
  if (s === "no_match" || s === "llm_unavailable") return "unmatched";
  if (String(s).startsWith("low_confidence")) return "below threshold";
  if (s === "ok" || s === "calculated" || src) return "derived / converted";
  return "other";
}
