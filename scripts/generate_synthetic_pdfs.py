"""Generate deterministic, realistic synthetic Dutch laboratory PDF reports.

These synthetic reports contain zero real client data and follow the text
layouts of Eurofins Analytico (WBO), Eurofins Agro BemestingsWijzer (BW), and
AQUON so that the real deterministic parsers, matcher, WBO+BW sample merger,
and CBC scoring engine can be tested and demonstrated end-to-end.

Usage:
    python scripts/generate_synthetic_pdfs.py
"""
from __future__ import annotations

import shutil
from pathlib import Path
import fitz  # PyMuPDF

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = PROJECT_ROOT / "sample_data" / "pdfs"
DEMO_PUBLIC_DIR = PROJECT_ROOT / "frontend" / "public" / "demo-pdfs"


def _write_monospace_pdf(path: Path, pages_lines: list[list[str]], title: str) -> None:
    """Render each page's pre-aligned monospace lines cleanly into a text-based PDF."""
    doc = fitz.open()
    for lines in pages_lines:
        page = doc.new_page(width=595, height=842)  # A4 portrait
        y = 42
        for line in lines:
            page.insert_text(
                (32, y),
                line,
                fontsize=8.2,
                fontname="cour",
                color=(0.08, 0.12, 0.10),
            )
            y += 12.2
    doc.set_metadata({"title": title, "author": "CBC Synthetic Lab Generator"})
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


def build_analytico_wbo(path: Path) -> None:
    """4-sample Eurofins Analytico WBO report (Case B keys: BW-01-S1 .. BW-04-S1)."""
    page1 = [
        "Eurofins Analytico B.V. — SYNTHETIC DEMO REPORT (NO REAL CLIENT DATA)",
        "Analysecertificaat",
        "Certificaatnummer/Versie : AR-421-2026-001001-01",
        "Uw projectnaam           : North Harbor Dredging Phase 2 (Synthetic)",
        "Uw ordernummer           : DEMO-2026-NH01",
        "Datum rapportage         : 15-03-2026",
        "",
        "Analyse                                  Eenheid          1       2       3       4",
        "-----------------------------------------------------------------------------------",
        "S0  Droge stof                           % (m/m)       74,2    62,5    54,8    58,1",
        "S0  Organische stof                      % (m/m) ds     1,8     7,2     3,8     9,2",
        "S0  Gloeiverlies                         % (m/m) ds     2,1     7,8     4,6     9,8",
        "S0  Calciumcarbonaat                     % (m/m) ds     1,2     1,1     8,5     4,2",
        "S0  Organische koolstof                  % (m/m) ds     0,9     3,8     1,3     4,9",
        "S0  Lutum                                % (m/m) ds     3,2     4,8    24,5    12,4",
        "S0  Korrelgrootte > 2 mm                 % (m/m) ds     1,5     0,8     0,5     1,1",
        "S0  Korrelgrootte < 2 um                 % min. delen   3,4     5,2    27,8    14,2",
        "S0  Korrelgrootte < 8 um                 % min. delen   4,5    11,0    52,0    28,5",
        "S0  Korrelgrootte < 16 um                % min. delen   5,1    13,5    58,5    34,0",
        "S0  Korrelgrootte < 63 um                % min. delen   7,8    21,5    64,2    49,5",
        "S0  Korrelgrootte < 250 um               % min. delen  38,0    68,0    84,5    78,0",
        "S0  Korrelgrootte < 2000 um              % min. delen 100,0   100,0   100,0   100,0",
        "S0  M50                                  um             295     185      42      95",
        "S0  D60/D10                              -              3,1     4,2    14,5     8,8",
        "S0  Zuurgraad (pH-CaCl2)                                7,4     6,4     7,5     7,0",
        "S0  Stikstof totaal                      mg/kg ds       420    1650    1420    2350",
        "S0  Ammonium                             mg/kg ds       8,5    24,0    19,5    38,0",
        "S0  Zwavel totaal                        mg/kg ds       280     420     390     850",
        "S0  Koper                                mg/kg ds      12,0    22,0    28,0    35,0",
        "S0  Zink                                 mg/kg ds      48,0    95,0   118,0   145,0",
        "",
        "Monsteromschrijving",
        "Nr  Monsteromschrijving             Matrix             Datum       Labnummer",
        "1   BW-01-S1                        Waterbodem AS3000  10-03-2026  421-2026-000101",
        "2   BW-02-S1                        Waterbodem AS3000  10-03-2026  421-2026-000102",
        "3   BW-03-S1                        Waterbodem AS3000  10-03-2026  421-2026-000103",
        "4   BW-04-S1                        Waterbodem AS3000  10-03-2026  421-2026-000104",
    ]
    _write_monospace_pdf(path, [page1], "Synthetic WBO North Harbor (Eurofins Analytico)")


def build_agro_bw(path: Path, sample_name: str, values: dict[str, str]) -> None:
    """Standalone Eurofins Agro BemestingsWijzer PDF matching a WBO sample via Case B."""
    page1 = [
        f"{sample_name}",
        "Eurofins Agro — BemestingsWijzer (SYNTHETIC DEMO REPORT)",
        "Onderzoek waterbodem — landbouwkundige aanvulling",
        "",
        "Samenvatting fysisch & chemisch",
        f"Slib (<16 um)             %          {values['slib']}",
        f"CEC-bezetting             %          {values['cec_bez']}        > 95",
        f"Ca-bezetting              %          {values['ca_bez']}         80 - 90",
        f"Mg-bezetting              %          {values['mg_bez']}         6 - 12",
        f"K-bezetting               %          {values['k_bez']}          2 - 5",
        f"C/N-ratio                 -          {values['cn']}             15 - 30",
        f"N-leverend vermogen       kg N/ha    {values['n_lev']}",
    ]
    page2 = [
        f"{sample_name}",
        "Eurofins Agro — BemestingsWijzer — Laboratoriumresultaten",
        "Methode   Resultaat   Eenheid   Methode   RvA",
        f"Analyse   N-totale bodemvoorraad      {values['n_tot']}    mg N/kg          Em: NIRS     Q",
        f"          P-bodemvoorraad             {values['p_al']}     mg P2O5/100 g    Em: NIRS     Q",
        f"          P-plantbeschikbaar          {values['p_avail']}  mg P/kg          Em: CCL3     Q",
        f"          S-totale bodemvoorraad      {values['s_tot']}    mg S/kg          Em: NIRS     Q",
        f"          S-plantbeschikbaar          {values['s_avail']}  mg S/kg          Em: CCL3     Q",
        f"          K-bodemvoorraad             {values['k_stock']}  mmol+/kg         Em: NIRS     Q",
        f"          Mg-bodemvoorraad            {values['mg_stock']} mmol+/kg         Em: NIRS     Q",
        f"          Ca-plantbeschikbaar         {values['ca_avail']} mmol Ca/l        Em: CCL3     Q",
        f"          Na-plantbeschikbaar         {values['na_avail']} mg Na/kg         Em: CCL3     Q",
        f"          Zn-plantbeschikbaar         {values['zn_avail']} ug/kg            Em: CCL3     Q",
        f"          Cu-plantbeschikbaar         {values['cu_avail']} ug/kg            Em: CCL3     Q",
        f"          Klei-humus (CEC)            {values['cec']}      mmol+/kg         Em: NIRS     Q",
        f"          Organische stof             {values['os']}       %                Em: NIRS     Q",
        f"          Koolzure kalk               {values['caco3']}    %                Em: NIRS     Q",
        f"          Zuurgraad (pH)              {values['ph']}                        Em: NIRS     Q",
    ]
    _write_monospace_pdf(path, [page1, page2], f"Synthetic BemestingsWijzer {sample_name} (Eurofins Agro)")


def build_aquon_wbo(path: Path) -> None:
    """Bundled 3-sample AQUON WBO report (3 distinct Rapportnummers)."""
    samples = [
        ("R20260101", "26-001001", "WC-SL01", "68.5", "4.2", "4.8", "3.4", "1.9", "11.0", "29.0", "58.0", "7.3", "1150", "22.0", "380", "2.1"),
        ("R20260102", "26-001002", "WC-SL02", "51.2", "8.6", "9.4", "5.1", "4.3", "19.5", "38.0", "41.5", "6.9", "2480", "44.0", "720", "1.4"),
        ("R20260103", "26-001003", "WC-SL03", "78.4", "1.4", "1.8", "0.9", "0.7", "2.8",  "6.2",  "89.0", "7.5", "310",  "6.5",  "190", "3.8"),
    ]
    pages = []
    for rap, mnr, code, ds, os_v, gloei, kalk, toc, lutum, silt, zand, ph, ntot, nh4, svol, grof in samples:
        pages.append([
            "AQUON — Laboratorium voor wateronderzoek (SYNTHETIC DEMO REPORT)",
            f"Rapportnummer: {rap} / 1  Pagina 1 van 1",
            f"Monsternummer                 {mnr}",
            f"Monsterpuntcode               {code}",
            "Matrix                        Waterbodem",
            "Soort onderzoek               Verkennend waterbodemonderzoek (Synthetisch)",
            "",
            "Droge stof + gloeirest",
            f"S  Droge stof                                    {ds}  %       Niet van toepassing",
            f"S  Organische stof                               {os_v}  %       t.o.v. drooggewicht",
            f"S  Gloeiverlies                                  {gloei}  %       t.o.v. drooggewicht",
            f"S  Calciumcarbonaat                              {kalk}  %       t.o.v. drooggewicht",
            f"S  Organische koolstof                           {toc}  %       t.o.v. drooggewicht",
            "",
            "Korrelgrootteverdeling",
            f"S  Korrelgrootte < 2 um                          {lutum}  %       t.o.v. minerale delen",
            f"S  Korrelgrootte < 16 um                         {round(float(lutum) + float(silt)*0.55, 1)}  %       t.o.v. minerale delen",
            f"S  Korrelgrootte < 63 um                         {round(float(lutum) + float(silt), 1)}  %       t.o.v. minerale delen",
            f"S  Korrelgrootte < 250 um                        {round(min(98.0, float(lutum) + float(silt) + float(zand)*0.55), 1)}  %       t.o.v. minerale delen",
            f"S  Korrelgrootte < 2000 um                       100.0  %       t.o.v. minerale delen",
            f"S  Korrelgrootte > 2 mm                          {grof}  %       t.o.v. drooggewicht",
            "",
            "Zuurgraad & Nutriënten",
            f"S  Zuurgraad (pH-CaCl2)                          {ph}  DIMSLS  Niet van toepassing",
            f"S  Stikstof totaal                               {ntot}  mg/kg   uitgedrukt in stikstof / drooggewicht",
            f"S  Ammonium                                      {nh4}  mg/kg   t.o.v. drooggewicht",
            f"S  Zwavel totaal                                 {svol}  mg/kg   t.o.v. drooggewicht",
        ])
    _write_monospace_pdf(path, pages, "Synthetic WBO West Canal (AQUON)")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    DEMO_PUBLIC_DIR.mkdir(parents=True, exist_ok=True)

    analytico_path = OUT_DIR / "WBO_NorthHarbor_Analytico.pdf"
    bw02_path = OUT_DIR / "BW_NorthHarbor_BW02_Agro.pdf"
    bw04_path = OUT_DIR / "BW_NorthHarbor_BW04_Agro.pdf"
    aquon_path = OUT_DIR / "WBO_WestCanal_AQUON.pdf"

    build_analytico_wbo(analytico_path)
    build_agro_bw(bw02_path, "BW-02-S1", {
        "slib": "14", "cec_bez": "96", "ca_bez": "84", "mg_bez": "9", "k_bez": "2,5",
        "cn": "24", "n_lev": "65", "n_tot": "1720", "p_al": "48", "p_avail": "0,5",
        "s_tot": "440", "s_avail": "18,5", "k_stock": "6,8", "mg_stock": "14,2",
        "ca_avail": "0,65", "na_avail": "125", "zn_avail": "8200", "cu_avail": "140",
        "cec": "85", "os": "7,4", "caco3": "1,2", "ph": "6,4",
    })
    build_agro_bw(bw04_path, "BW-04-S1", {
        "slib": "34", "cec_bez": "98", "ca_bez": "86", "mg_bez": "10", "k_bez": "1,8",
        "cn": "22", "n_lev": "92", "n_tot": "2410", "p_al": "22", "p_avail": "0,6",
        "s_tot": "810", "s_avail": "45,0", "k_stock": "8,4", "mg_stock": "16,5",
        "ca_avail": "0,85", "na_avail": "210", "zn_avail": "14500", "cu_avail": "220",
        "cec": "115", "os": "9,0", "caco3": "4,3", "ph": "7,0",
    })
    build_aquon_wbo(aquon_path)

    for pdf in (analytico_path, bw02_path, bw04_path, aquon_path):
        shutil.copy2(pdf, DEMO_PUBLIC_DIR / pdf.name)
        print(f"Generated {pdf.relative_to(PROJECT_ROOT)} ({pdf.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
