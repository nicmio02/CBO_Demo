import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { DataTable, fmt } from "../ui.jsx";
import { Explain } from "./common.jsx";

export default function Rules() {
  const [rules, setRules] = useState(null);
  const [target, setTarget] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.rules().then(setRules).catch((e) => setError(e.message)); }, []);

  const eig = useMemo(() => Object.fromEntries((rules?.EIGENSCHAP || []).map((e) => [e.EigID, e.Name])), [rules]);
  const targets = useMemo(() => (rules?.TARGET || []).map((t) => {
    const crit = rules.HEEFT.filter((h) => h.TargetID === t.TargetID && h.Weight !== 0);
    return { ...t, criteria: crit.length, weight: crit.reduce((n, h) => n + h.Weight, 0) };
  }), [rules]);

  if (error) return <div className="notice bad">{error}</div>;
  if (!rules) return <p className="muted">Loading…</p>;
  const selected = targets.find((t) => t.TargetID === target);
  const criteria = selected
    ? rules.HEEFT.filter((h) => h.TargetID === selected.TargetID && h.Weight !== 0).map((h) => ({ ...h, name: eig[h.EigID] || h.EigID }))
    : [];

  return (
    <div>
      <div className="card">
        <h2>Scoring rules</h2>
        <Explain>
          Read live from the rules database <code>run_cbc</code> uses (TARGET, EIGENSCHAP, HEEFT).
          A Min of 0 means no lower limit and a Max of 999999 means no upper limit. Criteria with
          weight 0 are ignored.
        </Explain>
        <DataTable rows={targets} rowKey={(t) => t.TargetID} selectedKey={target} onRowClick={(t) => setTarget(t.TargetID)} columns={[
          { key: "Name", label: "Target" },
          { key: "OldName", label: "Was", render: (t) => (t.OldName && t.OldName !== t.Name ? t.OldName : "—") },
          { key: "Status", label: "Status", render: (t) => t.Status ?? "—" },
          { key: "criteria", label: "Criteria", num: true },
          { key: "weight", label: "Total weight", num: true },
        ]} />
      </div>
      {selected && (
        <div className="card">
          <h2>{selected.Name}</h2>
          <DataTable rows={criteria} columns={[
            { key: "name", label: "Parameter" },
            { key: "Weight", label: "Weight", num: true },
            { key: "Min", label: "Min", num: true, render: (h) => (h.Min > 0 ? fmt(h.Min) : "—") },
            { key: "Max", label: "Max", num: true, render: (h) => (h.Max < 999999 ? fmt(h.Max) : "—") },
            { key: "NormText", label: "Norm (source)", render: (h) => (h.NormText ? `${h.NormText} ${h.NormUnit || ""}` : "—") },
            { key: "Source", label: "From", render: (h) => h.Source ?? "—" },
            { key: "Note", label: "Note", render: (h) => h.Note || "—" },
          ]} />
        </div>
      )}
    </div>
  );
}
