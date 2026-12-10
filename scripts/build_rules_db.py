"""Build the CBC rules database, human-readable workbook, and browser demo JSON.

The source of truth is the CSV files in data/rules/. This script turns them into:
    data/CBO_rules.db              SQLite rules DB read by pipeline/cbc_rules.run_cbc
    data/rules/CBO_rules.xlsx      Human-readable reference workbook
    frontend/src/demo/demoRules.json  (optional) JSON bundle for the static browser demo

Usage:
    python scripts/build_rules_db.py
    python scripts/build_rules_db.py --check
    python scripts/build_rules_db.py --export-demo-json frontend/src/demo/demoRules.json
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.FeatureList import REQUIRED_COLS  # noqa: E402
from pipeline.matcher import TARGET_UNITS, _GRAIN_SIZE_FRACTION_PARAMS  # noqa: E402
from pipeline.matcher_config import (  # noqa: E402
    ALIAS_MAP, DERIVED_ONLY_CANONICALS, DERIVED_PARAMS, DS_BASIS_ORGANIC_PREFERENCE,
)

RULES_DIR = PROJECT_ROOT / "data" / "rules"
DB_PATH = PROJECT_ROOT / "data" / "CBO_rules.db"
XLSX_PATH = RULES_DIR / "CBO_rules.xlsx"
SOURCES = ("targets", "parameters", "criteria", "not_scored", "flags", "removed")

NO_MIN, NO_MAX = 0.0, 999999.0   # run_cbc's sentinels for "no limit"


class RulesError(Exception):
    pass


def load_sources() -> dict[str, list[dict]]:
    sources = {}
    for name in SOURCES:
        with open(RULES_DIR / f"{name}.csv", newline="", encoding="utf-8") as f:
            sources[name] = [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]
    return sources


def source_hash() -> str:
    digest = hashlib.sha256()
    for name in SOURCES:
        digest.update((RULES_DIR / f"{name}.csv").read_bytes())
    return digest.hexdigest()[:16]


def _number(text: str, default: float) -> float:
    return default if text == "" else float(text)


def resolve(sources: dict) -> dict:
    """Validate the CSV sources and resolve every criterion to its canonical parameter."""
    errors: list[str] = []
    producible = (
        {info["canonical"] for info in ALIAS_MAP.values()}
        | set(DERIVED_ONLY_CANONICALS) | set(_GRAIN_SIZE_FRACTION_PARAMS) | set(DERIVED_PARAMS)
    )

    targets = {int(t["target_id"]): t for t in sources["targets"]}

    params: dict[tuple[str, str], dict] = {}
    for p in sources["parameters"]:
        key = (p["concept"], p["basis"])
        canonical = p["canonical"]
        if key in params:
            errors.append(f"parameters.csv: {key} listed twice")
        if canonical not in REQUIRED_COLS:
            errors.append(f"parameters.csv: '{canonical}' is not in REQUIRED_COLS (pipeline/FeatureList.py)")
        elif TARGET_UNITS.get(canonical) != p["unit"]:
            errors.append(f"parameters.csv: '{canonical}' unit '{p['unit']}' but the matcher "
                          f"produces '{TARGET_UNITS.get(canonical)}'")
        if canonical not in producible:
            errors.append(f"parameters.csv: nothing in the matcher produces '{canonical}'")
        params[key] = p

    criteria = []
    seen: set[tuple[int, str]] = set()
    for i, c in enumerate(sources["criteria"], start=2):
        where = f"criteria.csv line {i}"
        target_id = int(c["target_id"])
        param = params.get((c["concept"], c["basis"]))
        if target_id not in targets:
            errors.append(f"{where}: unknown target_id {target_id}")
            continue
        if param is None:
            errors.append(f"{where}: no parameter for concept '{c['concept']}' on basis '{c['basis']}'")
            continue
        lo, hi = _number(c["min"], NO_MIN), _number(c["max"], NO_MAX)
        if lo >= hi:
            errors.append(f"{where}: min {lo} is not below max {hi}")
        if c["min"] == "" and c["max"] == "":
            errors.append(f"{where}: no limit at all")
        if float(c["weight"]) <= 0:
            errors.append(f"{where}: weight must be > 0 (list unscored norms in not_scored.csv)")
        key = (target_id, param["canonical"])
        if key in seen:
            errors.append(f"{where}: target {target_id} already has a criterion on '{param['canonical']}'")
        seen.add(key)
        criteria.append({**c, "target_id": target_id, "canonical": param["canonical"],
                         "unit": param["unit"], "min_db": lo, "max_db": hi, "weight": float(c["weight"])})

    for target_id, t in targets.items():
        if not any(c["target_id"] == target_id for c in criteria):
            errors.append(f"targets.csv: '{t['name']}' has no criteria")

    flags = []
    for f in sources["flags"]:
        param = params.get((f["concept"], f["basis"]))
        if param is None:
            errors.append(f"flags.csv: no parameter for '{f['concept']}' on basis '{f['basis']}'")
            continue
        flags.append({**f, "canonical": param["canonical"], "unit": param["unit"],
                      "min_db": _number(f["min"], NO_MIN), "max_db": _number(f["max"], NO_MAX)})

    removed = {(int(r["target_id"]), r["parameter"]): r["reason"] for r in sources["removed"]}
    for key in removed:
        if key in seen:
            errors.append(f"removed.csv: {key} is listed as removed but still has a criterion")

    if errors:
        raise RulesError("\n".join(errors))

    used = {c["canonical"] for c in criteria} | {f["canonical"] for f in flags}
    eig_ids: dict[str, int] = {}
    next_id = 1
    for p in sources["parameters"]:
        canonical = p["canonical"]
        if canonical not in used or canonical in eig_ids:
            continue
        eig_ids[canonical] = next_id
        next_id += 1

    return {"targets": targets, "params": params, "criteria": criteria, "flags": flags,
            "eig_ids": eig_ids, "removed": removed}


SCHEMA = """
CREATE TABLE TARGET (
    TargetID INTEGER PRIMARY KEY,
    Name TEXT NOT NULL,
    OldName TEXT, GroupName TEXT, Owner TEXT, Status TEXT, Note TEXT
);
CREATE TABLE EIGENSCHAP (
    EigID INTEGER PRIMARY KEY,
    Name TEXT NOT NULL,
    Concept TEXT, Basis TEXT, Unit TEXT, Bron TEXT, Derivation TEXT
);
CREATE TABLE HEEFT (
    HeeftID INTEGER PRIMARY KEY,
    TargetID INTEGER NOT NULL REFERENCES TARGET(TargetID),
    EigID INTEGER NOT NULL REFERENCES EIGENSCHAP(EigID),
    Weight REAL NOT NULL,
    Min REAL NOT NULL,
    Max REAL NOT NULL,
    Basis TEXT, Unit TEXT, ReferenceLabel TEXT, Bron TEXT, NormText TEXT, NormUnit TEXT,
    Source TEXT, Status TEXT, WeightStatus TEXT, Note TEXT
);
CREATE TABLE FLAG (
    FlagID INTEGER PRIMARY KEY,
    Name TEXT NOT NULL,
    EigName TEXT NOT NULL,
    Min REAL NOT NULL,
    Max REAL NOT NULL,
    Unit TEXT, Description TEXT
);
CREATE TABLE NOT_SCORED (TargetID INTEGER, ReferenceLabel TEXT, NormText TEXT, NormUnit TEXT, Reason TEXT);
CREATE TABLE META (Key TEXT PRIMARY KEY, Value TEXT);
"""


def write_db(db: sqlite3.Connection, rules: dict, sources: dict) -> None:
    db.executescript(SCHEMA)
    db.executemany(
        "INSERT INTO TARGET VALUES (?,?,?,?,?,?,?)",
        [(i, t["name"], t["old_name"], t["group"], t["owner"], t["status"], t["note"])
         for i, t in sorted(rules["targets"].items())],
    )
    by_canonical = {p["canonical"]: p for p in rules["params"].values()}
    db.executemany(
        "INSERT INTO EIGENSCHAP VALUES (?,?,?,?,?,?,?)",
        [(eig, name, by_canonical[name]["concept"], by_canonical[name]["basis"],
          by_canonical[name]["unit"], by_canonical[name]["bron"], by_canonical[name]["derivation"])
         for name, eig in sorted(rules["eig_ids"].items(), key=lambda kv: kv[1])],
    )
    db.executemany(
        "INSERT INTO HEEFT (TargetID, EigID, Weight, Min, Max, Basis, Unit, ReferenceLabel, Bron, "
        "NormText, NormUnit, Source, Status, WeightStatus, Note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(c["target_id"], rules["eig_ids"][c["canonical"]], c["weight"], c["min_db"], c["max_db"],
          c["basis"], c["unit"], c["reference_label"], c["bron"], c["norm_text"], c["norm_unit"],
          c["source"], c["status"], "standard", c["note"])
         for c in rules["criteria"]],
    )
    db.executemany(
        "INSERT INTO FLAG (Name, EigName, Min, Max, Unit, Description) VALUES (?,?,?,?,?,?)",
        [(f["name"], f["canonical"], f["min_db"], f["max_db"], f["unit"], f["description"])
         for f in rules["flags"]],
    )
    db.executemany(
        "INSERT INTO NOT_SCORED VALUES (?,?,?,?,?)",
        [(int(n["target_id"]), n["reference_label"], n["norm_text"], n["norm_unit"], n["reason"])
         for n in sources["not_scored"]],
    )
    db.executemany("INSERT INTO META VALUES (?,?)", [
        ("source_hash", source_hash()),
        ("built_by", "scripts/build_rules_db.py"),
        ("ds_basis_organic_preference", " > ".join(DS_BASIS_ORGANIC_PREFERENCE)),
        ("no_min_sentinel", f"{NO_MIN:g}"),
        ("no_max_sentinel", f"{NO_MAX:g}"),
    ])
    db.commit()


def dump(db: sqlite3.Connection) -> dict[str, list[tuple]]:
    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {t: sorted(db.execute(f"SELECT * FROM {t}"), key=repr) for t in tables}


def export_demo_json(path: Path, rules: dict) -> None:
    """Export a clean JSON representation for the browser-only static demo scoring engine."""
    target_order = [rules["targets"][tid]["name"] for tid in sorted(rules["targets"])]
    by_target: dict[str, list[dict]] = {name: [] for name in target_order}
    for c in rules["criteria"]:
        tname = rules["targets"][c["target_id"]]["name"]
        by_target[tname].append({
            "parameter": c["canonical"],
            "weight": c["weight"],
            "min": c["min_db"],
            "max": c["max_db"],
            "unit": c["unit"],
            "basis": c["basis"],
            "norm_text": c["norm_text"],
            "source": c["source"],
            "status": c["status"],
            "weight_status": "standard",
        })
    flags = [
        {
            "name": f["name"],
            "parameter": f["canonical"],
            "min": f["min_db"] if f["min_db"] > NO_MIN else None,
            "max": f["max_db"] if f["max_db"] < NO_MAX else None,
            "unit": f["unit"],
            "description": f["description"],
        }
        for f in rules["flags"]
    ]
    payload = {
        "source_hash": source_hash(),
        "targets": target_order,
        "criteria": by_target,
        "flags": flags,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


FILLS = {
    "reviewed": "E2EFDA",
    "provisional": "FCE4D6",
    "not scored": "EDEDED",
}


def write_xlsx(path: Path, rules: dict, sources: dict) -> None:
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    font, bold = Font(name="Arial", size=10), Font(name="Arial", size=10, bold=True)
    head_fill = PatternFill("solid", fgColor="D9D9D9")
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    def fill(colour):
        return PatternFill("solid", fgColor=colour)

    def table(ws, header, rows, widths):
        ws.append(header)
        for row in rows:
            ws.append(list(row))
        for cells in ws.iter_rows():
            for cell in cells:
                cell.font, cell.alignment, cell.border = font, wrap, border
        for cell in ws[1]:
            cell.font, cell.fill = bold, head_fill
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"

    wb = Workbook()
    ws = wb.active
    ws.title = "Overzicht"
    target_ids = sorted(rules["targets"])
    first = 6
    labels = ["Groep", "Doel", "Oude naam", "Status"]
    for r, label in enumerate(labels, start=1):
        ws.cell(row=r, column=1, value=label)
    for j, tid in enumerate(target_ids):
        t = rules["targets"][tid]
        col = first + j
        for r, value in enumerate([t["group"], t["name"],
                                   t["old_name"] if t["old_name"] != t["name"] else "",
                                   t["status"]], start=1):
            ws.cell(row=r, column=col, value=value)
    header_row = 5
    for col, value in enumerate(["Parameter", "Basis", "Eenheid", "Bron", "Weging"], start=1):
        ws.cell(row=header_row, column=col, value=value)

    by_cell = {(c["concept"], c["basis"], c["target_id"]): c for c in rules["criteria"]}
    used = [p for p in sources["parameters"] if any(
        (p["concept"], p["basis"], tid) in by_cell for tid in target_ids)]
    for i, p in enumerate(used, start=header_row + 1):
        weights = sorted({by_cell[(p["concept"], p["basis"], tid)]["weight"]
                          for tid in target_ids if (p["concept"], p["basis"], tid) in by_cell})
        ws.cell(row=i, column=1, value=p["concept"])
        ws.cell(row=i, column=2, value=p["basis"])
        ws.cell(row=i, column=3, value=p["unit"])
        ws.cell(row=i, column=4, value=p["bron"])
        ws.cell(row=i, column=5, value=" / ".join(f"{w:g}" for w in weights))
        for j, tid in enumerate(target_ids):
            c = by_cell.get((p["concept"], p["basis"], tid))
            if c is None:
                continue
            text = c["norm_text"]
            if c["norm_unit"] and c["norm_unit"] not in text:
                text = f"{text} {c['norm_unit']}"
            cell = ws.cell(row=i, column=first + j, value=text)
            cell.fill = fill(FILLS.get(c["status"], FILLS["reviewed"]))
            if c["note"]:
                cell.comment = Comment(c["note"], "build_rules_db")

    last_row = header_row + len(used)
    for cells in ws.iter_rows(min_row=1, max_row=last_row, max_col=first + len(target_ids) - 1):
        for cell in cells:
            cell.font = bold if cell.row <= header_row or cell.column == 1 else font
            cell.alignment, cell.border = wrap, border
            if cell.row <= header_row:
                cell.fill = head_fill
    ws.column_dimensions["A"].width = 26
    for col, w in (("B", 7), ("C", 12), ("D", 15), ("E", 9)):
        ws.column_dimensions[col].width = w
    for j in range(len(target_ids)):
        ws.column_dimensions[get_column_letter(first + j)].width = 15
    ws.freeze_panes = ws.cell(row=header_row + 1, column=first)

    names = {tid: t["name"] for tid, t in rules["targets"].items()}

    def limit(value, sentinel):
        return "" if value == sentinel else value

    table(wb.create_sheet("Criteria"),
          ["Doel", "Referentielabel", "Concept", "Basis", "Canonical", "Eenheid (DB)", "Min (DB)",
           "Max (DB)", "Weging", "Norm (bron)", "Eenheid norm", "Bron", "Herkomst", "Status", "Opmerking"],
          [(names[c["target_id"]], c["reference_label"], c["concept"], c["basis"], c["canonical"], c["unit"],
            limit(c["min_db"], NO_MIN), limit(c["max_db"], NO_MAX), c["weight"], c["norm_text"],
            c["norm_unit"], c["bron"], c["source"], c["status"], c["note"]) for c in rules["criteria"]],
          [22, 22, 22, 6, 28, 12, 9, 9, 8, 14, 15, 14, 18, 14, 45])

    table(wb.create_sheet("Parameters"),
          ["EigID", "Concept", "Basis", "Canonical", "Eenheid", "Bron", "Afleiding"],
          [(rules["eig_ids"].get(p["canonical"], ""), p["concept"], p["basis"], p["canonical"],
            p["unit"], p["bron"], p["derivation"]) for p in sources["parameters"]],
          [7, 24, 6, 30, 12, 15, 70])

    table(wb.create_sheet("Niet gescoord"),
          ["Doel", "Referentielabel", "Norm", "Eenheid", "Reden"],
          [(names[int(n["target_id"])], n["reference_label"], n["norm_text"], n["norm_unit"], n["reason"])
           for n in sources["not_scored"]],
          [22, 24, 26, 12, 70])

    table(wb.create_sheet("Vlaggen"),
          ["Vlag", "Parameter", "Min", "Max", "Eenheid", "Betekenis"],
          [(f["name"], f["canonical"], limit(f["min_db"], NO_MIN), limit(f["max_db"], NO_MAX),
            f["unit"], f["description"]) for f in rules["flags"]],
          [24, 22, 8, 8, 10, 80])

    info = wb.create_sheet("Info")
    info_rows = [
        ("Wat", "Deze werkmap beschrijft data/CBO_rules.db. Gegenereerd door scripts/build_rules_db.py "
                "uit data/rules/*.csv; wijzig de CSV-bestanden, niet deze werkmap of de database."),
        ("Bron-hash", source_hash()),
        ("Weging", "Korrelgrootte 1,0; OS/kalk/pH/gloeiverlies/TOC 0,75; voorraden en CEC 0,5; beschikbaar 0,25."),
        ("Basis", "ds = droge stof, md = minerale delen ('gesch.' = gescheiden = md). Omrekening md -> ds: "
                  "L = 1 - organisch - kalk - grof, organisch = "
                  + " > ".join(DS_BASIS_ORGANIC_PREFERENCE) + "."),
        ("Grenzen", f"Min {NO_MIN:g} = geen minimum, Max {NO_MAX:g} = geen maximum; grenzen zijn inclusief."),
    ]
    table(info, ["Onderwerp", "Toelichting"], info_rows, [18, 110])
    wb.save(path)


def build(db_path: str) -> tuple[dict, dict]:
    sources = load_sources()
    rules = resolve(sources)
    db = sqlite3.connect(db_path)
    try:
        write_db(db, rules, sources)
    finally:
        db.close()
    return rules, sources


def check() -> list[str]:
    """Differences between the committed DB and a fresh build ([] when equal)."""
    with tempfile.TemporaryDirectory() as tmp:
        fresh_path = os.path.join(tmp, "fresh.db")
        build(fresh_path)
        fresh = sqlite3.connect(fresh_path)
        committed = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        try:
            a, b = dump(committed), dump(fresh)
        finally:
            fresh.close()
            committed.close()
    return [f"table {t}: committed DB differs from the CSVs" for t in sorted(set(a) | set(b))
            if a.get(t) != b.get(t)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="fail if data/CBO_rules.db does not match the CSVs")
    parser.add_argument("--export-demo-json", type=Path, default=None,
                        help="also export resolved rules as JSON for the static demo")
    args = parser.parse_args()
    try:
        if args.check:
            if not DB_PATH.exists():
                print(f"FAIL  {DB_PATH.relative_to(PROJECT_ROOT)} does not exist")
                return 1
            problems = check()
            for p in problems:
                print(f"FAIL  {p}")
            if not problems:
                print("PASS  data/CBO_rules.db matches data/rules/*.csv")
            return 1 if problems else 0

        fd, tmp_path = tempfile.mkstemp(suffix=".db", dir=DB_PATH.parent)
        os.close(fd)
        os.unlink(tmp_path)
        rules, sources = build(tmp_path)
        os.replace(tmp_path, DB_PATH)
        write_xlsx(XLSX_PATH, rules, sources)
        if args.export_demo_json:
            export_demo_json(args.export_demo_json, rules)
            print(f"wrote {args.export_demo_json}")
    except RulesError as e:
        print(f"Rules not built:\n{e}")
        return 1
    print(f"wrote {DB_PATH.relative_to(PROJECT_ROOT)}: {len(rules['targets'])} targets, "
          f"{len(rules['criteria'])} criteria, {len(rules['flags'])} flag(s)")
    print(f"wrote {XLSX_PATH.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
