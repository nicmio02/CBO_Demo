"""A run's results as one Markdown report.

Two levels of detail:
  summary  what each stage decided, every warning and finding, scores, accuracy
  full     the same plus every row: pages, extracted rows, every matcher
           decision and log, merged rows, every scoring criterion
"""
from __future__ import annotations

import re

_SKIP = "skipped_known_irrelevant"


# ── Markdown helpers ────────────────────────────────────────────────────────

def cell(value) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        value = round(value, 4)
        value = int(value) if value == int(value) else value
    if isinstance(value, (list, tuple)):
        return " / ".join(cell(v) for v in value)
    return re.sub(r"\s+", " ", str(value)).replace("|", "\\|").strip()


def pct(value) -> str:
    return "—" if value is None else f"{round(value * 100, 1)}%"


def table(headers: list[str], rows: list[list]) -> str:
    if not rows:
        return "_None._\n"
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(out) + "\n"


def codeblock(lines: list[str]) -> str:
    if not lines:
        return "_Nothing logged._\n"
    body = "\n".join(lines).replace("```", "ʼʼʼ")
    return f"```text\n{body}\n```\n"


def match_group(row: dict) -> str:
    """Same grouping as the Matching tab (frontend ui.jsx matchGroup)."""
    status = str(row.get("status") or "")
    source = row.get("conversion_source") or ""
    if status == _SKIP:
        return "skipped"
    if status == "ok" and source == "alias":
        return "alias"
    if status == "ok" and source == "ai":
        return "ai"
    if status in ("no_match", "llm_unavailable"):
        return "unmatched"
    if status.startswith("low_confidence"):
        return "below threshold"
    if status in ("ok", "calculated") or source:
        return "derived / converted"
    return "other"


def _version(v: dict | None) -> str:
    if not v:
        return "unknown"
    extra = f" + {len(v['uncommitted_changes'])} uncommitted" if v.get("uncommitted_changes") else ""
    return f"`{v.get('branch')}@{v.get('commit')}`{extra}"


# ── Findings: what someone checking the run should look at first ───────────

def findings(result: dict) -> list[str]:
    out = []
    for doc in result["documents"]:
        name = doc["filename"]
        trace = doc.get("trace") or {}
        if doc.get("error"):
            out.append(f"**{name}**: extraction failed: {doc['error']}")
        if trace.get("format") in ("unknown", "invalid"):
            out.append(f"**{name}**: format detected as `{trace.get('format')}`.")
        if trace.get("format_warning"):
            out.append(f"**{name}**: {trace['format_warning']}")
        for w in trace.get("validation_warnings") or []:
            out.append(f"**{name}**: {w.lstrip('⚠️ ').strip()}")
        if trace.get("text_engine_error"):
            out.append(f"**{name}**: pdftotext unavailable, PyMuPDF text used: column assignment is less reliable.")
        for c in trace.get("certificates") or []:
            if c.get("llm_error"):
                out.append(f"**{name}** certificate {c['certificate']}: Gemini {c['llm_error']['error_type']} error: {c['llm_error']['error']}")
            elif "llm" in str(c.get("route") or ""):
                out.append(f"**{name}** certificate {c['certificate']}: extracted by Gemini ({c.get('route')}), not a rule-based parser.")
        conflicting = _conflicting_duplicates(doc)
        if conflicting:
            out.append(f"**{name}**: {len(conflicting)} duplicate row(s) removed with a different value from the one kept.")
        for s in doc.get("samples") or []:
            if s.get("error"):
                out.append(f"**{name}** / {s['sample_id']}: matching failed: {s['error']}")
            low = [d for d in s["diagnostic"] if str(d.get("status", "")).startswith("low_confidence")]
            if low:
                out.append(f"**{name}** / {s['sample_id']}: {len(low)} match(es) rejected below the confidence threshold.")
    for p in result["merge"]["pairings"]:
        if p.get("row_count_mismatch"):
            out.append(f"Merged sample **{p['display_name']}**: approval rebuilt a different number of rows than the proposal implied.")
    for f in result["merge"]["failed_recoveries"]:
        out.append(f"Sample **{f['sample_id']}**: MV recovery failed; held back, not scored.")
    for s in result["samples"]:
        if s.get("listed") and s.get("plausibility"):
            out.append(f"Sample **{s['display_name']}**: implausible value(s), flagged and still scored: "
                       + "; ".join(_plausibility_text(w) for w in s["plausibility"]))
    for sample, lost in null_overwrites(result):
        out.append(
            f"Sample **{sample['sample_id']}** combines {len(sample['documents'])} PDFs; "
            f"{len(lost)} value(s) from an earlier PDF were replaced by empty values from a later one: "
            + ", ".join(lost[:8]) + (" …" if len(lost) > 8 else "")
        )
    return out


def _plausibility_text(w: dict) -> str:
    """One pipeline/plausibility.py warning as a short phrase."""
    if w["rule"] == "exceeds":
        return f"{w['parameter']} {w['value']:g} > {w['related']} {w['related_value']:g}"
    if w["rule"] == "sum_exceeds":
        curve = f" (lab's curve clay {w['related_value']:g})" if w.get("related") else ""
        return f"Lutum + Silt + Zand = {w['value']:g}{curve}"
    sign = "<" if w["rule"] == "below_min" else ">"
    return f"{w['parameter']} {w['value']:g} {sign} {w['limit']:g}"


def _conflicting_duplicates(doc: dict) -> list[tuple[dict, dict]]:
    kept = {(r["sample_id"], r["parameter"]): r for r in doc.get("stored_rows") or []}
    out = []
    for r in (doc.get("trace") or {}).get("dedup_removed") or []:
        k = kept.get((r["sample_id"], r["parameter"]))
        if k and (str(k["value"]) != str(r.get("value")) or str(k["unit"] or "") != str(r.get("unit") or "")):
            out.append((r, k))
    return out


def null_overwrites(result: dict) -> list[tuple[dict, list[str]]]:
    """Samples where a later document's NULL replaced an earlier document's value
    (load_sample_scores keeps the latest write per parameter)."""
    by_doc = {d["document_id"]: {s["sample_id"]: s for s in d.get("samples") or []} for d in result["documents"]}
    out = []
    for sample in result["samples"]:
        if sample["kind"] != "document" or len(sample["documents"]) < 2:
            continue
        lost = set()
        for document_id in sample["documents"][:-1]:
            earlier = by_doc.get(document_id, {}).get(sample["sample_id"])
            for parameter, value in (earlier or {}).get("values", {}).items():
                if value is not None and sample["input"].get(parameter) is None:
                    lost.add(parameter)
        if lost:
            out.append((sample, sorted(lost)))
    return out


# ── Sections ────────────────────────────────────────────────────────────────

def _extraction(doc: dict, full: bool) -> list[str]:
    trace = doc.get("trace") or {}
    certs = trace.get("certificates") or []
    out = [f"### {doc['filename']}\n"]
    out.append(table(["Detected format", "Parser text", "Pages selected", "Certificates", "Rows stored", "Extraction time"], [[
        trace.get("format"), trace.get("text_engine"),
        f"{len(doc.get('selected_pages') or [])} of {len(doc.get('pages') or [])} ({', '.join(map(str, doc.get('selected_pages') or []))})",
        len(certs), len(doc.get("stored_rows") or []), f"{doc.get('extraction_ms')} ms",
    ]]))
    if trace.get("cover_pages_added"):
        out.append(f"Cover page(s) {trace['cover_pages_added']} added back for MV recovery.\n")

    if full:
        cert_of, kept = {}, {}
        for c in certs:
            for p in c["pages"]:
                cert_of[p["page_number"]] = c["certificate"]
                kept[p["page_number"]] = p["classification"]
        selected = set(doc.get("selected_pages") or [])
        out.append("**Pages**\n")
        out.append(table(["Page", "Class", "Selected", "Certificate", "Parser page filter", "Text preview"], [
            [p["page_number"], p["classification"], "yes" if p["page_number"] in selected else "no",
             cert_of.get(p["page_number"]), kept.get(p["page_number"]), (p.get("text_preview") or "")[:140]]
            for p in doc.get("pages") or []
        ]))

    out.append("**Certificates and parser route**\n")
    out.append(table(["Cert", "Pages", "Route", "Rule-based rows", "Gemini rows", "Junk removed", "Notes"], [[
        c["certificate"], ", ".join(str(p["page_number"]) for p in c["pages"]), c.get("route"),
        len(c.get("deterministic_rows") or []) if c.get("deterministic_attempted") else "not attempted",
        len(c.get("llm_rows") or []) if c.get("llm_meta") is not None else "—",
        len(c.get("junk_removed") or []),
        "; ".join(filter(None, [
            f"LLM {c['llm_error']['error_type']} error" if c.get("llm_error") else "",
            f"model {c['llm_meta'].get('model_used')}" if c.get("llm_meta") else "",
            "page filter kept all pages" if c.get("page_filter_fell_back") else "",
        ])),
    ] for c in certs]))

    dups = trace.get("dedup_removed") or []
    kept_rows = {(r["sample_id"], r["parameter"]): r for r in doc.get("stored_rows") or []}
    out.append(f"**Duplicates removed ({len(dups)})**: the first row per sample and parameter is kept.\n")
    out.append(table(["Sample", "Parameter", "Removed", "Kept"], [
        [r["sample_id"], r["parameter"], f"{cell(r.get('value'))} {r.get('unit') or ''}",
         f"{cell(kept_rows.get((r['sample_id'], r['parameter']), {}).get('value'))} {kept_rows.get((r['sample_id'], r['parameter']), {}).get('unit') or ''}"]
        for r in dups
    ]))
    junk = [dict(r, certificate=c["certificate"]) for c in certs for r in c.get("junk_removed") or []]
    if full or junk:
        out.append(f"**Junk rows removed ({len(junk)})**\n")
        out.append(table(["Cert", "Sample", "Parameter", "Value", "Unit"], [
            [r["certificate"], r.get("sample_id"), r.get("parameter"), r.get("value"), r.get("unit")] for r in junk
        ]))
    llm_rows = [r for c in certs for r in c.get("llm_rows") or []]
    if llm_rows:
        out.append("**Gemini rows with their confidence columns** (not kept by the live site)\n")
        out.append(table(["Sample", "Parameter", "Value", "Unit", "Confidence", "Param known", "Unit known"], [
            [r.get("sample_id"), r.get("parameter"), r.get("value"), r.get("unit"),
             r.get("extraction_confidence"), r.get("param_recognized"), r.get("unit_recognized")] for r in llm_rows
        ]))
    if full:
        rows = doc.get("stored_rows") or []
        out.append(f"**Final extraction as stored ({len(rows)} rows)**\n")
        out.append(table(["Sample", "Parameter", "Value", "Unit", "Source format"], [
            [r["sample_id"], r["parameter"], r["value"], r["unit"], r["source_format"]] for r in rows
        ]))
        out.append("<details><summary>Parser log</summary>\n\n" + codeblock(doc.get("extraction_log") or []) + "\n</details>\n")
    return out


def _decision_rows(diagnostic: list[dict], include_skipped: bool) -> list[list]:
    return [[
        d.get("extracted_parameter"), f"{cell(d.get('extracted_value'))} {d.get('extracted_unit') or ''}",
        d.get("canonical_parameter"), f"{cell(d.get('converted_value'))} {d.get('converted_unit') or ''}",
        d.get("confidence"), d.get("status"), d.get("conversion_source"), d.get("calculation_detail"),
    ] for d in diagnostic if include_skipped or d.get("status") != _SKIP]


_DECISION_HEADERS = ["Extracted parameter", "Value", "Canonical", "Converted", "Conf.", "Status", "How", "Calculation"]


def _matching(doc: dict, full: bool) -> list[str]:
    samples = doc.get("samples") or []
    out = [f"### {doc['filename']}\n"]
    if not samples:
        return out + ["_No samples were extracted._\n"]
    check = doc.get("ai_check") or {}
    if check.get("unknown_names"):
        out.append("**Names the alias table does not know (no_match, not scored)**\n")
        out.append(", ".join(check["unknown_names"]) + "\n")
    groups = ["alias", "ai", "derived / converted", "below threshold", "unmatched", "other", "skipped"]
    rows = []
    for s in samples:
        counts = {g: 0 for g in groups}
        for d in s["diagnostic"]:
            counts[match_group(d)] += 1
        rows.append([s["sample_id"], len(s["input_rows"]), s["matched_count"], s["route"]] + [counts[g] for g in groups])
    out.append(table(["Sample", "Input rows", "Values", "Route"] + groups, rows))

    for s in samples:
        out.append(f"#### {s['sample_id']}\n")
        if s.get("error"):
            out.append(f"> Matching failed: {s['error']}\n")
        values = [[p, v] for p, v in s["values"].items() if v is not None]
        out.append(f"Stored values ({len(values)}):\n")
        out.append(table(["Canonical parameter", "Value"], values))
        decisions = _decision_rows(s["diagnostic"], include_skipped=False)
        skipped = sum(1 for d in s["diagnostic"] if d.get("status") == _SKIP)
        if full:
            out.append(f"Every decision except the {skipped} labels on the skip list:\n")
            out.append(table(_DECISION_HEADERS, decisions))
            if skipped:
                names = [d.get("extracted_parameter") for d in s["diagnostic"] if d.get("status") == _SKIP]
                out.append(f"Skipped as known irrelevant: {cell(', '.join(map(str, names)))}\n")
            out.append("<details><summary>Matcher log</summary>\n\n" + codeblock(s.get("log") or []) + "\n</details>\n")
        else:
            problems = [r for r, d in zip(decisions, [d for d in s["diagnostic"] if d.get("status") != _SKIP])
                        if match_group(d) in ("below threshold", "unmatched", "other")]
            if problems:
                out.append("Labels that did not produce a value:\n")
                out.append(table(_DECISION_HEADERS, problems))
    return out


def _merge(result: dict, full: bool) -> list[str]:
    merge = result["merge"]
    name = {d["document_id"]: d["filename"] for d in result["documents"]}
    out = ["**Samples and roles**\n", table(["PDF", "Sample", "Format", "Role", "Rows", "Merge-key fields"], [
        [name.get(g["document_id"]), g["sample_id"], g["source_format"], g["role"], g["row_count"],
         "; ".join(f"{k.replace('__meta_', '')}={v}" for k, v in (g.get("meta") or {}).items())]
        for g in merge["document_samples"]
    ])]
    out.append(f"**Pairings ({len(merge['pairings'])})**\n")
    out.append(table(["Merged sample", "Case", "Key", "WBO", "Supplement", "Grain size from", "Overlaps", "Rows scored", "Values"], [[
        p["display_name"], p["case"], f"point {p['match_key'].get('point')} layer {p['match_key'].get('layer')}",
        f"{p['wbo']['sample_id']} ({name.get(p['wbo']['document_id'])})",
        f"{p['supplement']['sample_id']} ({name.get(p['supplement']['document_id'])})",
        p["grain_size_source"], len(p["overlaps"]), len(p["rebuilt_rows"]),
        (p.get("match") or {}).get("matched_count"),
    ] for p in merge["pairings"]]))
    for p in merge["pairings"]:
        if p["overlaps"]:
            out.append(f"Overlaps for **{p['display_name']}** (WBO value kept):\n")
            out.append(table(["Parameter", "WBO", "Supplement", "Agree"], [
                [o["param"], f"{o['wbo_value']} {o['wbo_unit']}", f"{o['supplement_value']} {o['supplement_unit']}",
                 "yes" if str(o["wbo_value"]) == str(o["supplement_value"]) else "**no**"] for o in p["overlaps"]
            ]))
        if full and p.get("match"):
            out.append(f"Matcher decisions for **{p['display_name']}**:\n")
            out.append(table(_DECISION_HEADERS, _decision_rows(p["match"]["diagnostic"], include_skipped=False)))
    out.append(f"**WBO samples without a supplement ({len(merge['wbo_only'])})**: "
               + (", ".join(o["sample_id"] for o in merge["wbo_only"]) or "none") + "\n")
    out.append(f"**Supplements without a WBO ({len(merge['orphan_supplements'])})**\n")
    out.append(table(["Sample", "PDF", "Format", "Rescored"], [
        [o["sample_id"], name.get(o["document_id"]), o["source_format"],
         f"yes, {(o.get('rescore') or {}).get('matched_count')} values" if o["grain_size_mapped"] else "no, unscored"]
        for o in merge["orphan_supplements"]
    ]))
    out.append(f"**Failed MV recoveries ({len(merge['failed_recoveries'])})**: "
               + (", ".join(o["sample_id"] for o in merge["failed_recoveries"]) or "none") + "\n")
    return out


def _scoring(result: dict, full: bool) -> list[str]:
    name = {d["document_id"]: d["filename"] for d in result["documents"]}
    out = []
    for s in result["samples"]:
        label = s["display_name"] + (f" (`{s['sample_id']}`)" if s["display_name"] != s["sample_id"] else "")
        out.append(f"### {label}: {s['kind']} sample, {s['merge_status']}\n")
        docs = ", ".join(name.get(d, d) for d in s["documents"])
        out.append(f"Values from: {docs}" + (" (latest write wins per parameter)" if len(s["documents"]) > 1 else "") + "\n")
        targets = sorted(s["scores"].items(), key=lambda kv: -(kv[1] or 0) * (s["coverage"].get(kv[0], {}).get("fraction") or 0))
        out.append(table(["Target", "Score", "Coverage (weight)", "Criteria with a value"], [
            [t, pct(score), pct(s["coverage"].get(t, {}).get("fraction")),
             f"{s['coverage'].get(t, {}).get('criteria_present')} / {s['coverage'].get(t, {}).get('criteria_total')}"]
            for t, score in targets
        ]))
        if s.get("plausibility"):
            out.append("Implausible values (flagged, not changed, still scored): "
                       + "; ".join(_plausibility_text(w) for w in s["plausibility"]) + "\n")
        if full:
            values = [[p, v, name.get(s["value_source"].get(p), "")] for p, v in s["input"].items() if v is not None]
            out.append("Scored values:\n")
            out.append(table(["Parameter", "Value", "Written by"], values))
            for target, criteria in s["criteria"].items():
                out.append(f"<details><summary>{cell(target)}: {pct(s['scores'].get(target))}</summary>\n")
                out.append(table(["Parameter", "Value", "Min", "Max", "Weight", "Result", "Distance %"], [[
                    c["parameter"], c["value"], c["min"] if (c["min"] or 0) > 0 else None,
                    c["max"] if (c["max"] or 0) < 999999 else None, c["weight"],
                    {1: "pass", 0: "**fail**"}.get(c["passed"], "no value"), c["distance_pct"],
                ] for c in criteria]))
                out.append("</details>\n")
    return out


def _changes(title: str, changes: dict | None, as_pct: bool = False) -> list[str]:
    if not changes:
        return []
    if changes["total"] == 0:
        return [f"- {title}: no change\n"]
    fmt = pct if as_pct else cell
    rows = ([["changed", c["key"], fmt(c["before"]), fmt(c["after"])] for c in changes["changed"]]
            + [["added", c["key"], "—", fmt(c["after"])] for c in changes["added"]]
            + [["removed", c["key"], fmt(c["before"]), "—"] for c in changes["removed"]])
    return [f"- {title}: **{changes['total']} changed**\n", table(["", "What", "Before", "After"], rows)]


def _accuracy(acc: dict, full: bool) -> list[str]:
    out = []
    for doc in acc["documents"]:
        out.append(f"### {doc['filename']}\n")
        g = doc.get("ground_truth")
        if not g:
            out.append("No ground truth for this PDF.\n")
        else:
            ex = g["extraction"]
            out.append(f"Ground truth reviewed by {g.get('reviewed_by') or '—'}, saved {g.get('updated')}.\n")
            out.append(table(["Precision", "Recall", "Rows reviewed"] + list(ex["counts"]), [
                [pct(ex["precision"]), pct(ex["recall"]), pct(ex["reviewed_fraction"])] + list(ex["counts"].values())
            ]))
            wrong = [r for r in ex["rows"] if r["status"] not in ("correct", "unreviewed")]
            if wrong:
                out.append(table(["Result", "Sample", "Parameter", "Extracted", "Expected"], [
                    [r["status"].replace("_", " "), r["sample_id"], r["parameter"],
                     f"{cell(r['actual_value'])} {r['actual_unit'] or ''}",
                     "should not exist" if r["status"] == "extra" else f"{cell(r['expected_value'])} {r['expected_unit'] or ''}"]
                    for r in wrong
                ]))
            m = g["matching"]
            if m["rows"]:
                c = m["counts"]
                out.append(f"Expected matches: {c['correct']} correct, {c['wrong']} wrong, {c['unmatched']} unmatched, "
                           f"{c['not_extracted']} not extracted (accuracy {pct(m['accuracy'])}).\n")
                bad = [r for r in m["rows"] if r["status"] != "correct"]
                if bad:
                    out.append(table(["Result", "Lab label", "Expected", "Matched to"], [
                        [r["status"], r["parameter"], r["expected"] or "should not score",
                         ", ".join(a or "not scored" for a in r["actual"])] for r in bad
                    ]))
            d = g.get("downstream")
            if d:
                out.append(f"Truth-fed rerun: {d['values_affected']} canonical value(s) and {d['scores_affected']} "
                           f"target score(s) differ; largest score change {pct(d['max_score_change'])}.\n")
                for s in d["samples"]:
                    if s["score_changes"] or (full and s["value_changes"]):
                        out.append(f"{s['sample_id']}:\n")
                        out.append(table(["Target", "This run", "From ground truth"],
                                         [[c["target"], pct(c["actual"]), pct(c["truth"])] for c in s["score_changes"]]))
                        if full:
                            out.append(table(["Canonical", "This run", "From ground truth"],
                                             [[c["parameter"], c["actual"], c["truth"]] for c in s["value_changes"]]))
        prev = doc.get("previous_run")
        if not prev:
            out.append("First completed run of this PDF.\n")
        else:
            out.append(f"Compared with run `{prev['run_id']}` (code {_version(prev.get('code_version'))}):\n")
            for k, v in prev["diff"]["facts"].items():
                out.append(f"- {k}: {cell(v['before'])} → {cell(v['after'])}\n")
            out += _changes("Extracted rows", prev["diff"]["extraction"])
            out += _changes("Canonical values", prev["diff"]["canonical_values"])
            out += _changes("Scores for this PDF's own samples", prev["diff"]["document_scores"], as_pct=True)
    s = acc.get("session_previous_run")
    out.append("### Session compared with its previous run\n")
    if not s:
        out.append("First completed run of this session.\n")
    else:
        out.append(f"Compared with run `{s['run_id']}` (code {_version(s.get('code_version'))}):\n")
        out += _changes("Merge pairings", s["diff"]["pairings"])
        out += _changes("Final values", s["diff"]["final_values"])
        out += _changes("Final scores", s["diff"]["final_scores"], as_pct=True)
    return out


# ── Report ──────────────────────────────────────────────────────────────────

def build(session: dict, summary: dict, result: dict, acc: dict, detail: str = "summary") -> str:
    full = detail == "full"
    settings = result["settings"]
    version = result.get("code_version") or {}
    merge = result["merge"]
    lines = [
        f"# CBO backend test report: {session['name']}\n",
        f"_{'Full' if full else 'Summary'} report generated by Testing_CBO_Testing from run `{summary['run_id']}`._\n",
        table(["Run", "Started", "Finished", "Code", "Gemini", "Min confidence", "Rules"], [[
            summary["run_id"], summary.get("started"), summary.get("finished"), _version(version),
            "on" if settings.get("llm_active") else "off", settings.get("min_confidence"), settings.get("rules_db"),
        ]]),
    ]
    if version.get("uncommitted_changes"):
        lines.append("Uncommitted changes at run time: " + ", ".join(f"`{c}`" for c in version["uncommitted_changes"]) + "\n")

    lines.append("## Summary\n")
    lines.append(table(["PDF", "Format", "Rows stored", "Samples", "Canonical values"], [[
        d["filename"], (d.get("trace") or {}).get("format"), len(d.get("stored_rows") or []),
        len(d.get("samples") or []), sum(s["matched_count"] for s in d.get("samples") or []),
    ] for d in result["documents"]]))
    lines.append(f"Merge: {len(merge['pairings'])} paired, {len(merge['wbo_only'])} WBO-only, "
                 f"{len(merge['orphan_supplements'])} orphan supplements, {len(merge['failed_recoveries'])} failed recoveries. "
                 f"{len(result['samples'])} samples scored.\n")

    lines.append("## Findings\n")
    found = findings(result)
    lines += [f"- {f}" for f in found] if found else ["No warnings."]
    lines.append("")
    for doc in acc["documents"]:
        g = doc.get("ground_truth")
        if g:
            ex = g["extraction"]
            lines.append(f"- **{doc['filename']}** against ground truth: precision {pct(ex['precision'])}, "
                         f"recall {pct(ex['recall'])}, {pct(ex['reviewed_fraction'])} of rows reviewed.")
        prev = doc.get("previous_run")
        if prev:
            changed = sum(prev["diff"][k]["total"] for k in ("extraction", "canonical_values", "document_scores"))
            lines.append(f"- **{doc['filename']}** since run `{prev['run_id']}`: "
                         + (f"{changed} change(s)." if changed else "no changes."))
    lines.append("")

    lines.append("## 1. Extraction\n")
    for doc in result["documents"]:
        lines += _extraction(doc, full)
    lines.append("## 2. Matching\n")
    for doc in result["documents"]:
        lines += _matching(doc, full)
    lines.append("## 3. Merge\n")
    lines += _merge(result, full)
    lines.append("## 4. Scoring\n")
    lines.append("Score = passed weight / weight of the criteria the sample has a value for. "
                 "Read it with coverage: how much of the target's weight had a value.\n")
    lines += _scoring(result, full)
    lines.append("## 5. Accuracy\n")
    lines += _accuracy(acc, full)
    lines.append("\n---\nNot reproduced by the testing site: database-only behaviour (`DISTINCT ON` in the analysis "
                 "data view, display-name overwrite on merge proposal), documents processed at different times, "
                 "other samples in the same live account, and Gemini nondeterminism.\n")
    return "\n".join(lines)


def filename(session: dict, run_id: str, detail: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", session["name"]).strip("-")[:50] or "session"
    return f"CBO-report_{slug}_{run_id[:15]}_{detail}.md"
