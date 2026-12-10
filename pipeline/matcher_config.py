"""
matcher_config.py
-----------------
Static configuration tables for the matching/processing pipeline.
Edit these tables when onboarding new lab formats or correcting mappings.

Three sections:
  1. UNIT_CONVERSIONS  — deterministic unit conversion lookup
  2. ALIAS_MAP         — known extracted-name → canonical mappings (bypass LLM)
  3. DEDUP_PRIORITY    — priority rules for multi-row parameter conflicts
"""


# ── 1. UNIT CONVERSION TABLE ──────────────────────────────────────────────
#
# Key:   (canonical_parameter, source_unit_lowercase)
# Value: dict with:
#   "factor"  — multiply raw value by this (None = unconvertible)
#   "offset"  — added after factor (default 0, used for e.g. complement)
#   "target"  — target unit string
#   "invert"  — if True, compute (offset - value*factor) instead of (value*factor + offset)
#
# Lookup: normalise the source unit to lowercase, strip whitespace, then
#         check (canonical, normalised_unit). If not found → identity check
#         (source == target) → if not → "unit_not_in_registry".
#
# Molar masses used:
#   Ca = 40.078 g/mol (valence 2)   K  = 39.098 g/mol (valence 1)
#   Mg = 24.305 g/mol (valence 2)   Na = 22.990 g/mol (valence 1)
#   Al = 26.982 g/mol (valence 3)   P  = 30.974 g/mol
#   N  = 14.007 g/mol               S  = 32.060 g/mol
#   NH4 = 18.039 g/mol
#   P2O5 → P factor = 0.4364        CaCO3 molar mass = 100.09 g/mol
#   C → CaCO3 factor = 100.09/12.011 ≈ 8.33

UNIT_CONVERSIONS: dict[tuple[str, str], dict] = {

    # ── Grain size fractions (all % → %, identity) ──
    # Handled by identity short-circuit, no entries needed.

    # ── Organic matter / carbon ──
    ("Gehalte organische stof", "%"):              {"factor": 1.0, "target": "%"},
    ("Gehalte organische stof", "% m/m ds"):       {"factor": 1.0, "target": "%"},
    ("Gehalte organische stof", "% (m/m)"):        {"factor": 1.0, "target": "%"},
    ("Gehalte organische stof", "% (m/m) ds"):      {"factor": 1.0, "target": "%"},
    ("Gehalte organische stof", "g/kg"):           {"factor": 0.1, "target": "%"},
    ("Gehalte organische stof", "mg/kg"):          {"factor": 0.0001, "target": "%"},   # FIX: mg C/kg → %
    ("Gehalte organische koolstof (TOC)", "%"):    {"factor": 1.0, "target": "%"},
    ("Gehalte organische koolstof (TOC)", "g/kg"): {"factor": 0.1, "target": "%"},
    ("Gehalte organische koolstof (TOC)", "mg/kg"):{"factor": 0.0001, "target": "%"},   # FIX: Aquon reports mg C/kg
    ("Gehalte organische koolstof (TOC)", "mg/kg ds"):{"factor": 0.0001, "target": "%"},   # AL-West

    # ── Kalk (CaCO3) ──
    ("Kalk (CaCO3)", "%"):                         {"factor": 1.0, "target": "%"},
    ("Kalk (CaCO3)", "% m/m ds"):                  {"factor": 1.0, "target": "%"},
    ("Kalk (CaCO3)", "% (m/m)"):                   {"factor": 1.0, "target": "%"},
    ("Kalk (CaCO3)", "g/kg"):                      {"factor": 0.1, "target": "%"},
    ("Kalk (CaCO3)", "g caco3/kg"):                {"factor": 0.1, "target": "%"},
    # Anorganisch koolstof (als C) → CaCO3: multiply by 8.33
    ("Kalk (CaCO3)", "g c/kg"):                    {"factor": 0.833, "target": "%"},  # g C/kg → % CaCO3: ×8.33 then ÷10

    # ── pH ──
    ("pH-waarde", "ph"):                           {"factor": 1.0, "target": "pH"},
    ("pH-waarde", "ph (unitless)"):                {"factor": 1.0, "target": "pH"},   # FIX: Aquon extractor emits this variant
    ("pH-waarde", "dimsls"):                       {"factor": 1.0, "target": "pH"},
    ("pH-waarde", "-"):                            {"factor": 1.0, "target": "pH"},
    ("pH-waarde", ""):                             {"factor": 1.0, "target": "pH"},

    # ── Fosfor totaal ──
    # CONFIRMED from reference card image: CBO_rules.db thresholds (200–800) are in mg P2O5/kg.
    # Old DB values (20–80) were in mg P/kg — the unit AND values both changed.
    # P → P2O5 factor = P2O5_molar / (2×P_molar) = 141.945 / (2×30.974) = 2.2914
    # Note: ×10 ratio between old and new is NOT purely P→P2O5 (which is ×2.29);
    # the old thresholds were also numerically incorrect. New values are agronomically correct.
    # ALL source units must be converted to mg P2O5/kg for comparison.
    ("Fosfor totaal (destructie)", "mg p2o5/kg"):  {"factor": 1.0, "target": "mg P2O5/kg"},
    ("Fosfor totaal (destructie)", "mg p2o5/100g"):{"factor": 10.0, "target": "mg P2O5/kg"},
    ("Fosfor totaal (destructie)", "mg p2o5/100 g"):{"factor": 10.0, "target": "mg P2O5/kg"},   # Agro: space before g
    ("Fosfor totaal (destructie)", "mg p/kg"):     {"factor": 2.2914, "target": "mg P2O5/kg"},  # mg P/kg → mg P2O5/kg
    ("Fosfor totaal (destructie)", "mg/kg"):       {"factor": 2.2914, "target": "mg P2O5/kg"},  # assume elemental P
    ("Fosfor totaal (destructie)", "g/kg"):        {"factor": 2291.4, "target": "mg P2O5/kg"},
    ("Fosfor totaal (destructie)", "mg p/100g"):   {"factor": 22.914, "target": "mg P2O5/kg"},
    ("Fosfor totaal (destructie)", "mg/100g"):     {"factor": 22.914, "target": "mg P2O5/kg"},
    ("Fosfor totaal (destructie)", "mg p/100 g"):  {"factor": 22.914, "target": "mg P2O5/kg"},  # Agro: space before g
    ("Fosfor totaal (destructie)", "g/kg ds"):     {"factor": 2291.4, "target": "mg P2O5/kg"},
    ("Fosfor totaal (destructie)", "g p/kg ds"):   {"factor": 2291.4, "target": "mg P2O5/kg"},   # explicit elemental P
    ("Fosfor totaal (destructie)", "g p2o5/kg ds"):{"factor": 1000.0, "target": "mg P2O5/kg"},   # Analytico: g P2O5/kg ds → mg P2O5/kg (just g→mg, no stoich)
    ("Fosfor totaal (destructie)", "g p/kg"):      {"factor": 2291.4, "target": "mg P2O5/kg"},   # Analytico g P/kg → mg P2O5/kg
    ("Fosfor totaal (destructie)", "g p2o5/kg"):  {"factor": 1000.0, "target": "mg P2O5/kg"},   # g P2O5/kg → mg P2O5/kg

    # ── Fosfor beschikbaar ──
    ("Fosfor beschikbaar", "mg p/kg"):              {"factor": 1.0, "target": "mg P/kg"},
    ("Fosfor beschikbaar", "mg/kg"):                {"factor": 1.0, "target": "mg P/kg"},
    ("Fosfor beschikbaar", "mg p/100g"):            {"factor": 10.0, "target": "mg P/kg"},
    ("Fosfor beschikbaar", "mg p/100 g"):           {"factor": 10.0, "target": "mg P/kg"},    # Agro: space before g
    ("Fosfor beschikbaar", "mg/100g"):              {"factor": 10.0, "target": "mg P/kg"},
    ("Fosfor beschikbaar", "mg p2o5/100g"):         {"factor": 4.364, "target": "mg P/kg"},
    ("Fosfor beschikbaar", "mg p2o5/100 g"):        {"factor": 4.364, "target": "mg P/kg"},   # Agro: space before g

    # ── Fosfor voorraad (P-AL; P-AL = fosfor voorraad) ──
    ("Fosfor voorraad", "mg p2o5/100g"):  {"factor": 10.0, "target": "mg P2O5/kg"},
    ("Fosfor voorraad", "mg p2o5/100 g"): {"factor": 10.0, "target": "mg P2O5/kg"},
    ("Fosfor voorraad", "mg p/100g"):     {"factor": 22.914, "target": "mg P2O5/kg"},
    ("Fosfor voorraad", "mg p/100 g"):    {"factor": 22.914, "target": "mg P2O5/kg"},
    ("Fosfor voorraad", "mg p2o5/kg"):    {"factor": 1.0, "target": "mg P2O5/kg"},
    ("Fosfor voorraad", "mg/kg"):         {"factor": 2.2914, "target": "mg P2O5/kg"},

    # ── Stikstof totaal (N-Kjeldahl) ──
    ("Stikstof totaal (N-Kjeldahl)", "mg n/kg"):    {"factor": 1.0, "target": "mg N/kg"},
    ("Stikstof totaal (N-Kjeldahl)", "mg/kg"):      {"factor": 1.0, "target": "mg N/kg"},
    ("Stikstof totaal (N-Kjeldahl)", "g/kg"):       {"factor": 1000.0, "target": "mg N/kg"},
    ("Stikstof totaal (N-Kjeldahl)", "g/kg ds"):    {"factor": 1000.0, "target": "mg N/kg"},   # AL-West
    ("Stikstof totaal (N-Kjeldahl)", "mg n/100g"):  {"factor": 10.0, "target": "mg N/kg"},

    # ── Ammonium totaal ──
    # FIX: "mg/kg" is ambiguous — Aquon (and many Dutch labs) report this as
    # mg N/kg (uitgedrukt in stikstof). The old factor of 1.0 was wrong;
    # plain mg/kg now routes to the N→NH4+ conversion (×18.039/14.007).
    # If a lab genuinely reports in mg NH4+/kg they will write "mg nh4+/kg",
    # which still hits the identity entry above.
    ("Ammonium totaal", "mg nh4+/kg"):              {"factor": 1.0, "target": "mg NH4+/kg"},
    ("Ammonium totaal", "mg nh4/kg"):               {"factor": 1.0, "target": "mg NH4+/kg"},
    ("Ammonium totaal", "mg/kg"):                   {"factor": 18.039 / 14.007, "target": "mg NH4+/kg"},  # FIX: assume mg N/kg
    ("Ammonium totaal", "mg n/kg"):                 {"factor": 18.039 / 14.007, "target": "mg NH4+/kg"},  # N → NH4+
    ("Ammonium totaal", "mg nh4+/kg ds"):           {"factor": 1.0, "target": "mg NH4+/kg"},
    ("Ammonium totaal", "mg n/kg ds"):              {"factor": 18.039 / 14.007, "target": "mg NH4+/kg"},
    # FIX: Aquon extractor may pass full hoedanigheid string instead of stripping to bare "mg/kg"
    ("Ammonium totaal", "mg/kg uitgedrukt in stikstof / drooggewicht"): {"factor": 18.039 / 14.007, "target": "mg NH4+/kg"},
    ("Ammonium totaal", "mg/kg uitgedrukt in stikstof/drooggewicht"):   {"factor": 18.039 / 14.007, "target": "mg NH4+/kg"},

    # ── Stikstof levering ── Agro "N-leverend vermogen", a calculated value (scored in CBO_rules.db)
    ("Stikstof levering", "kg n/ha"):               {"factor": 1.0, "target": "kg N/ha"},
    ("Stikstof levering", "kg/ha"):                 {"factor": 1.0, "target": "kg N/ha"},

    # ── C/N verhouding ──
    # Direct lab report (preferred). If not present, can be derived — see DERIVED_PARAMS below.
    ("C/N verhouding", "-"):                        {"factor": 1.0, "target": "-"},
    ("C/N verhouding", ""):                         {"factor": 1.0, "target": "-"},
    ("C/N verhouding", "dimsls"):                   {"factor": 1.0, "target": "-"},

    # ── Zwavel totaal ──
    ("Zwavel totaal", "%"):                         {"factor": 1.0, "target": "%"},
    ("Zwavel totaal", "mg s/kg"):                   {"factor": 0.0001, "target": "%"},  # mg/kg → % = ÷10000
    ("Zwavel totaal", "mg/kg"):                     {"factor": 0.0001, "target": "%"},
    ("Zwavel totaal", "mg/kg ds"):                  {"factor": 0.0001, "target": "%"},   # AL-West
    ("Zwavel totaal", "g/kg"):                      {"factor": 0.1, "target": "%"},
    ("Zwavel totaal", "g s/kg"):                    {"factor": 0.1, "target": "%"},
    ("Zwavel totaal", "mmol+/kg"):                  {"factor": 0.003206, "target": "%"},  # mmol S/kg → % : ×32.06/1e6×100 ≈ ×0.003206

    # ── Zwavel beschikbaar ──
    ("Zwavel beschikbaar", "mg s/kg"):              {"factor": 1.0, "target": "mg S/kg"},
    ("Zwavel beschikbaar", "mg/kg"):                {"factor": 1.0, "target": "mg S/kg"},

    # ── Wateroplosbare Zouten (chloride) ──
    ("Wateroplosbare Zouten (chloride)", "%"):       {"factor": 1.0, "target": "%"},
    ("Wateroplosbare Zouten (chloride)", "mg/kg"):   {"factor": 0.0001, "target": "%"},  # ÷10000
    ("Wateroplosbare Zouten (chloride)", "g/kg"):    {"factor": 0.1, "target": "%"},

    # ── CEC ──
    ("CEC", "mmol+/kg"):                            {"factor": 1.0, "target": "mmol+/kg"},
    ("CEC", "cmol+/kg"):                            {"factor": 10.0, "target": "mmol+/kg"},
    ("CEC", "meq/100g"):                            {"factor": 10.0, "target": "mmol+/kg"},

    # ── CEC bezettingen (all % → %) ──
    # Removed from legacy rules in 2026-06, scored again in CBO_rules.db (CBO_rules.db).
    ("CEC bezetting totaal", "%"):                  {"factor": 1.0, "target": "%"},
    ("CEC bezetting calcium", "%"):                 {"factor": 1.0, "target": "%"},
    ("CEC bezetting kalium", "%"):                  {"factor": 1.0, "target": "%"},
    ("CEC bezetting magnesium", "%"):               {"factor": 1.0, "target": "%"},

    # ── Kalium totaal ──
    # CONFIRMED: CBO_rules.db thresholds (150–750) are in mg K2O/kg.
    # Verified: old 3.18–15.92 mmol+/kg × (K2O molar mass / 2) = 149.8–749.8 mg K2O/kg → perfect match.
    # ALL source units must be converted to mg K2O/kg for comparison.
    # K2O molar mass = 94.196 g/mol; K2O/K factor = 94.196/(2×39.098) = 1.2046
    ("Kalium totaal", "mg k2o/kg"):               {"factor": 1.0, "target": "mg K2O/kg"},
    ("Kalium totaal", "mg/kg"):                   {"factor": 1.2046, "target": "mg K2O/kg"},   # mg K/kg → mg K2O/kg
    ("Kalium totaal", "mg k/kg"):                 {"factor": 1.2046, "target": "mg K2O/kg"},
    ("Kalium totaal", "g/kg"):                    {"factor": 1204.6, "target": "mg K2O/kg"},   # g K/kg → mg K2O/kg
    ("Kalium totaal", "mg/100g"):                 {"factor": 12.046, "target": "mg K2O/kg"},   # mg K/100g → mg K2O/kg
    ("Kalium totaal", "mg k/100g"):               {"factor": 12.046, "target": "mg K2O/kg"},
    ("Kalium totaal", "mg k2o/100g"):             {"factor": 10.0, "target": "mg K2O/kg"},     # /100g → /kg
    # mmol+/kg → mg K2O/kg: ×(94.196/2) = ×47.098
    ("Kalium totaal", "mmol+/kg"):                {"factor": 94.196 / 2.0, "target": "mg K2O/kg",
                                                    "note": "K2O 94.196 g/mol, 2 K+ per K2O"},

    # ── Kalium beschikbaar ──
    ("Kalium beschikbaar", "mg k/kg"):              {"factor": 1.0, "target": "mg K/kg"},
    ("Kalium beschikbaar", "mg/kg"):                {"factor": 1.0, "target": "mg K/kg"},
    ("Kalium beschikbaar", "mg k/100g"):            {"factor": 10.0, "target": "mg K/kg"},
    ("Kalium beschikbaar", "mg/100g"):              {"factor": 10.0, "target": "mg K/kg"},

    # ── Magnesium totaal ── target unit changed to mg/kg (CBO_rules.db thresholds are mg/kg, was mmol+/kg)
    ("Magnesium totaal", "mg/kg"):                  {"factor": 1.0, "target": "mg/kg"},
    ("Magnesium totaal", "mg mg/kg"):               {"factor": 1.0, "target": "mg/kg"},
    ("Magnesium totaal", "g/kg"):                   {"factor": 1000.0, "target": "mg/kg"},
    ("Magnesium totaal", "mg/100g"):                {"factor": 10.0, "target": "mg/kg"},
    ("Magnesium totaal", "mg mg/100g"):             {"factor": 10.0, "target": "mg/kg"},
    # mmol+/kg → mg/kg: ×(24.305/2) because Mg is divalent (mmol charge → mmol element → mg)
    ("Magnesium totaal", "mmol+/kg"):               {"factor": 24.305 / 2.0, "target": "mg/kg",
                                                    "note": "Mg 24.305 g/mol, Mg2+ carries 2 charges"},

    # ── Magnesium beschikbaar ──
    ("Magnesium beschikbaar", "mg mg/kg"):          {"factor": 1.0, "target": "mg Mg/kg"},
    ("Magnesium beschikbaar", "mg/kg"):             {"factor": 1.0, "target": "mg Mg/kg"},
    ("Magnesium beschikbaar", "mg mg/100g"):        {"factor": 10.0, "target": "mg Mg/kg"},

    # ── Calcium totaal ── (Ca → mmol+/kg: ÷40.078, ×2 for valence)
    # NOTE: Calcium totaal has weight=0 (inactive) across ALL targets in CBO_rules.db.
    # These entries are kept for forward compatibility in case Ca is reactivated.
    # If reactivated, verify whether DB thresholds will be mmol+/kg or mg/kg.
    ("Calcium totaal", "mmol+/kg"):                 {"factor": 1.0, "target": "mmol+/kg"},
    ("Calcium totaal", "mg/kg"):                    {"factor": 2.0 / 40.078, "target": "mmol+/kg"},  # divalent
    ("Calcium totaal", "mg ca/kg"):                 {"factor": 2.0 / 40.078, "target": "mmol+/kg"},
    ("Calcium totaal", "g/kg"):                     {"factor": 2000.0 / 40.078, "target": "mmol+/kg"},
    ("Calcium totaal", "mg/100g"):                  {"factor": 20.0 / 40.078, "target": "mmol+/kg"},
    ("Calcium totaal", "mg ca/100g"):               {"factor": 20.0 / 40.078, "target": "mmol+/kg"},

    # ── Calcium beschikbaar ──
    ("Calcium beschikbaar", "mmol ca/l"):           {"factor": 1.0, "target": "mmol Ca/L"},
    ("Calcium beschikbaar", "mg/l"):                {"factor": 1.0 / 40.078, "target": "mmol Ca/L"},
    ("Calcium beschikbaar", "mg ca/l"):             {"factor": 1.0 / 40.078, "target": "mmol Ca/L"},
    ("Calcium beschikbaar", "mg/kg"):               {"factor": 1.0, "target": "mg Ca/kg"},  # passthrough if no liquid

    # ── Aluminium totaal ──
    ("Aluminium totaal", "mg al/kg"):               {"factor": 1.0, "target": "mg Al/kg"},
    ("Aluminium totaal", "mg/kg"):                  {"factor": 1.0, "target": "mg Al/kg"},
    ("Aluminium totaal", "mg/kg ds"):               {"factor": 1.0, "target": "mg Al/kg"},   # AL-West
    ("Aluminium totaal", "g/kg"):                   {"factor": 1000.0, "target": "mg Al/kg"},
    ("Aluminium totaal", "mg/100g"):                {"factor": 10.0, "target": "mg Al/kg"},

    # ── Natrium totaal ── (Na → mmol+/kg: ÷22.990, valence=1)
    ("Natrium totaal", "mmol+/kg"):                 {"factor": 1.0, "target": "mmol+/kg"},
    ("Natrium totaal", "mg/kg"):                    {"factor": 1.0 / 22.990, "target": "mmol+/kg"},
    ("Natrium totaal", "mg na/kg"):                 {"factor": 1.0 / 22.990, "target": "mmol+/kg"},
    ("Natrium totaal", "mg Na/kg"):                 {"factor": 1.0 / 22.990, "target": "mmol+/kg"},
    ("Natrium totaal", "g/kg"):                     {"factor": 1000.0 / 22.990, "target": "mmol+/kg"},
    ("Natrium totaal", "mg/100g"):                  {"factor": 10.0 / 22.990, "target": "mmol+/kg"},
    ("Natrium totaal", "mg na/100g"):               {"factor": 10.0 / 22.990, "target": "mmol+/kg"},
    ("Natrium totaal", "mg Na/100g"):               {"factor": 10.0 / 22.990, "target": "mmol+/kg"},

    # ── Destruction totals (e.g. AQUON aqua regia) ── kept as the lab reports
    # them, in mg element/kg. Not scored: CBC K/Mg norms are exchangeable stock.
    ("Kalium totaal (destructie)", "mg/kg"):        {"factor": 1.0, "target": "mg/kg"},
    ("Kalium totaal (destructie)", "mg/kg ds"):     {"factor": 1.0, "target": "mg/kg"},
    ("Kalium totaal (destructie)", "g/kg"):         {"factor": 1000.0, "target": "mg/kg"},
    ("Magnesium totaal (destructie)", "mg/kg"):     {"factor": 1.0, "target": "mg/kg"},
    ("Magnesium totaal (destructie)", "mg/kg ds"):  {"factor": 1.0, "target": "mg/kg"},
    ("Magnesium totaal (destructie)", "g/kg"):      {"factor": 1000.0, "target": "mg/kg"},
    ("Calcium totaal (destructie)", "mg/kg"):       {"factor": 1.0, "target": "mg/kg"},
    ("Calcium totaal (destructie)", "mg/kg ds"):    {"factor": 1.0, "target": "mg/kg"},
    ("Calcium totaal (destructie)", "g/kg"):        {"factor": 1000.0, "target": "mg/kg"},
    ("Natrium totaal (destructie)", "mg/kg"):       {"factor": 1.0, "target": "mg/kg"},
    ("Natrium totaal (destructie)", "mg/kg ds"):    {"factor": 1.0, "target": "mg/kg"},
    ("Natrium totaal (destructie)", "g/kg"):        {"factor": 1000.0, "target": "mg/kg"},

    # ── Zink totaal ──
    ("Zink totaal", "ug/kg"):                       {"factor": 1.0, "target": "ug/kg"},
    ("Zink totaal", "ug/kg ds"):                    {"factor": 1.0, "target": "ug/kg"},
    ("Zink totaal", "mg/kg"):                       {"factor": 1000.0, "target": "ug/kg"},
    ("Zink totaal", "mg/kg ds"):                    {"factor": 1000.0, "target": "ug/kg"},
    ("Zink totaal", "mg zn/kg"):                    {"factor": 1000.0, "target": "ug/kg"},
    ("Zink totaal", "mg zn/kg ds"):                 {"factor": 1000.0, "target": "ug/kg"},

    # ── Koper totaal ──
    ("Koper totaal", "ug/kg"):                      {"factor": 1.0, "target": "ug/kg"},
    ("Koper totaal", "ug/kg ds"):                   {"factor": 1.0, "target": "ug/kg"},
    ("Koper totaal", "mg/kg"):                      {"factor": 1000.0, "target": "ug/kg"},
    ("Koper totaal", "mg/kg ds"):                   {"factor": 1000.0, "target": "ug/kg"},
    ("Koper totaal", "mg cu/kg"):                   {"factor": 1000.0, "target": "ug/kg"},
    ("Koper totaal", "mg cu/kg ds"):                {"factor": 1000.0, "target": "ug/kg"},

    # ── Natrium beschikbaar (Agro Na-plantbeschikbaar; CBC Na norms are on this) ──
    ("Natrium beschikbaar", "mg na/kg"):            {"factor": 1.0, "target": "mg Na/kg"},
    ("Natrium beschikbaar", "mg/kg"):               {"factor": 1.0, "target": "mg Na/kg"},

    # ── Koper beschikbaar (CCL3 extract ≠ totaal; CBC Cu norms are on this) ──
    ("Koper beschikbaar", "ug/kg"):                 {"factor": 1.0, "target": "ug/kg"},
    ("Koper beschikbaar", "ug cu/kg"):              {"factor": 1.0, "target": "ug/kg"},
    ("Koper beschikbaar", "mg/kg"):                 {"factor": 1000.0, "target": "ug/kg"},

    # ── Zink beschikbaar (CCL3 extract ≠ totaal; CBC Zn norms are on this) ──
    ("Zink beschikbaar", "ug/kg"):                  {"factor": 1.0, "target": "ug/kg"},
    ("Zink beschikbaar", "ug zn/kg"):               {"factor": 1.0, "target": "ug/kg"},
    ("Zink beschikbaar", "mg/kg"):                  {"factor": 1000.0, "target": "ug/kg"},

    # ── Gloeiverlies ── (new canonical in CBO_rules.db EigID=42; target unit %)
    ("Gloeiverlies", "%"):                         {"factor": 1.0, "target": "%"},
    ("Gloeiverlies", "% m/m ds"):                  {"factor": 1.0, "target": "%"},
    ("Gloeiverlies", "% (m/m) ds"):                {"factor": 1.0, "target": "%"},
    ("Gloeiverlies", "% (m/m ds)"):                {"factor": 1.0, "target": "%"},
    ("Gloeiverlies", "g/kg"):                      {"factor": 0.1, "target": "%"},

    # ── Minerale Delen < 16um ── (new canonical in CBO_rules.db EigID=43; target unit %)
    ("Minerale Delen < 16um", "%"):                {"factor": 1.0, "target": "%"},
    ("Minerale Delen < 16um", "% (m/m md)"):       {"factor": 1.0, "target": "%"},
    ("Minerale Delen < 16um", "% (m/m ds)"):       {"factor": 1.0, "target": "%"},
    ("Minerale Delen < 16um", "% m/m ds"):         {"factor": 1.0, "target": "%"},

    # ── Grof materiaal ──
    ("Grof materiaal (fractie)", "%"):               {"factor": 1.0, "target": "%"},
    ("Grof materiaal (fractie)", "% m/m ds"):        {"factor": 1.0, "target": "%"},
    ("Grof materiaal (fractie)", "% (m/m) ds"):      {"factor": 1.0, "target": "%"},
    ("Grof materiaal (fractie)", "g/kg"):            {"factor": 0.1, "target": "%"},

    # ── Bodemvreemd ──
    ("Bodemvreemd", "%"):                            {"factor": 1.0, "target": ""},
    ("Bodemvreemd", "% m/m ds"):                     {"factor": 1.0, "target": ""},
    ("Bodemvreemd", ""):                             {"factor": 1.0, "target": ""},

    # ── Korrelverdeling ──
    ("Korrelverdeling (D60/D10)", "-"):              {"factor": 1.0, "target": "-"},
    ("Korrelverdeling (D60/D10)", ""):               {"factor": 1.0, "target": "-"},
    ("Korrelverdeling (M50)", "um"):                 {"factor": 1.0, "target": "um"},
    ("Korrelverdeling (M50)", "µm"):                 {"factor": 1.0, "target": "um"},

    # ══════════════════════════════════════════════════════════════════════
    # ADDITIONS — Omegam / Analytico unit variants observed in test CSVs
    # ══════════════════════════════════════════════════════════════════════

    # ── "% (m/m ds)" — Omegam format (parenthesised, no space before ds) ──
    ("Kalk (CaCO3)", "% (m/m ds)"):                     {"factor": 1.0, "target": "%"},
    ("Gehalte organische stof", "% (m/m ds)"):          {"factor": 1.0, "target": "%"},
    ("Grof materiaal (fractie)", "% (m/m ds)"):         {"factor": 1.0, "target": "%"},
    ("Bodemvreemd", "% (m/m ds)"):                      {"factor": 1.0, "target": ""},
    # Waterbodem pipet format: "lutumgehalte (pipetmethode)" reports this unit.
    ("Lutum (fractie < 2um)", "% (m/m ds)"):            {"factor": 1.0, "target": "%"},

    # ── "% (m/m md)" — Omegam grain-size as % of mineral delen ──
    ("Lutum (fractie < 2um)", "% (m/m md)"):            {"factor": 1.0, "target": "%"},
    ("Lutum (fractie < 2um)", "% (m/m) ds"):            {"factor": 1.0, "target": "%"},

    # ── "g/kg ds" — Omegam/Analytico with dry-weight suffix ──
    # For tot. carbonaat (already in CaCO3 units): g/kg → %
    ("Kalk (CaCO3)", "g/kg ds"):                        {"factor": 0.1, "target": "%"},

    # ── Lutum from non-standard unit variants ──
    ("Lutum (fractie < 2um)", "% ds"):                  {"factor": 1.0, "target": "%"},
    ("Lutum (fractie < 2um)", "% min. delen"):          {"factor": 1.0, "target": "%"},

    # ── Kalk from "% (m/m) ds" — Analytico format with space before ds ──
    ("Kalk (CaCO3)", "% (m/m) ds"):                     {"factor": 1.0, "target": "%"},
}


# ── 2. STATIC ALIAS MAP ──────────────────────────────────────────────────
#
# Key:   normalised extracted parameter name (lowercase, stripped)
# Value: dict with:
#   "canonical"   — target canonical parameter name
#   "confidence"  — confidence to assign (typically 0.95–1.0)
#   "transform"   — optional: "complement" means value = 100 - raw_value
#                    "sum" means sum all matched rows (for Bodemvreemd)
#                    None means use value as-is (default)
#
# Lookup: normalise extracted name to lowercase, strip whitespace, then
#         check for exact match. If not found, check prefix/contains rules.
#
# Add new aliases here as you onboard new lab formats.

ALIAS_MAP: dict[str, dict] = {
    # ── Gloeirest / Gloeiverlies ──
    # Gloeirest  = residue REMAINING after ignition. Not scored itself: it is a
    #   sidecar (matcher._SIDECAR_PARAMS), kept only so Gloeiverlies can be
    #   derived as 100 - Gloeirest when the lab does not report it.
    # Gloeiverlies = loss ON ignition. In CBO_rules.db (EigID=42), Gloeiverlies is
    #   its OWN canonical parameter (used for Exctrusie/Handgevormde/Keramische targets).
    #   It NO LONGER maps to Gehalte organische stof. The DEDUP_PRIORITY entry for
    #   "Gehalte organische stof" has also been updated to remove "gloeiverlies".
    "gloeirest":                                {"canonical": "Gloeirest", "confidence": 0.98},
    "gloeiverlies":                             {"canonical": "Gloeiverlies", "confidence": 0.98},
    # Waterbodem pipet format qualifies both with "van slib" — exact-match
    # lookup means the bare aliases above don't catch these variants.
    "gloeirest van slib":                       {"canonical": "Gloeirest", "confidence": 0.98},
    "gloeiverlies van slib":                    {"canonical": "Gloeiverlies", "confidence": 0.98},

    # ── Phosphorus ──
    # P-AL extraction ≠ destruction: "Fosfor totaal (destructie)" is a separate value
    "p-bodemvoorraad":                          {"canonical": "Fosfor voorraad", "confidence": 0.95},
    "p-totale bodemvoorraad":                   {"canonical": "Fosfor voorraad", "confidence": 0.95},
    "p-al":                                     {"canonical": "Fosfor voorraad", "confidence": 0.95},
    "p-al getal":                               {"canonical": "Fosfor voorraad", "confidence": 0.95},
    "pal-getal":                                {"canonical": "Fosfor voorraad", "confidence": 0.95},
    "fosfor voorraad":                          {"canonical": "Fosfor voorraad", "confidence": 0.98},
    "fosfor totaal":                            {"canonical": "Fosfor totaal (destructie)", "confidence": 0.95},
    "p-plantbeschikbaar":                       {"canonical": "Fosfor beschikbaar", "confidence": 0.95},
    "fosfor beschikbaar":                       {"canonical": "Fosfor beschikbaar", "confidence": 0.98},

    # ── Nitrogen ──
    "n-totale bodemvoorraad":                   {"canonical": "Stikstof totaal (N-Kjeldahl)", "confidence": 0.95},
    "stikstof-kjeldahl":                        {"canonical": "Stikstof totaal (N-Kjeldahl)", "confidence": 0.98},
    "stikstof kjeldahl":                        {"canonical": "Stikstof totaal (N-Kjeldahl)", "confidence": 0.98},
    "stikstof totaal":                          {"canonical": "Stikstof totaal (N-Kjeldahl)", "confidence": 0.95},
    "stikstof levering":                        {"canonical": "Stikstof levering", "confidence": 0.98},
    "n-levering":                               {"canonical": "Stikstof levering", "confidence": 0.95},
    "ammonium":                                 {"canonical": "Ammonium totaal", "confidence": 0.90},
    "ammonium totaal":                          {"canonical": "Ammonium totaal", "confidence": 0.98},
    "c/n verhouding":                           {"canonical": "C/N verhouding", "confidence": 0.98},
    "c/n":                                      {"canonical": "C/N verhouding", "confidence": 0.90},
    "c-n ratio":                                {"canonical": "C/N verhouding", "confidence": 0.90},

    # ── Sulphur ──
    "s-totale bodemvoorraad":                   {"canonical": "Zwavel totaal", "confidence": 0.95},
    "zwavel totaal":                            {"canonical": "Zwavel totaal", "confidence": 0.98},
    "s-plantbeschikbaar":                       {"canonical": "Zwavel beschikbaar", "confidence": 0.95},
    "zwavel beschikbaar":                       {"canonical": "Zwavel beschikbaar", "confidence": 0.98},

    # ── CEC ──
    "klei-humus (cec)":                         {"canonical": "CEC", "confidence": 0.98},
    "klei-humus cec":                           {"canonical": "CEC", "confidence": 0.98},
    "cec":                                      {"canonical": "CEC", "confidence": 0.98},
    "kationen uitwisselings capaciteit":        {"canonical": "CEC", "confidence": 0.95},
    "cec bezetting totaal":                     {"canonical": "CEC bezetting totaal", "confidence": 0.98},
    "cec bezetting calcium":                    {"canonical": "CEC bezetting calcium", "confidence": 0.98},
    "cec bezetting kalium":                     {"canonical": "CEC bezetting kalium", "confidence": 0.98},
    "cec bezetting magnesium":                  {"canonical": "CEC bezetting magnesium", "confidence": 0.98},

    # ── Cations ──
    # "Kalium totaal" etc. hold the exchangeable stock (Agro "K-bodemvoorraad"),
    # which CBC norms use. The bare element names and "... totaal" that WBO
    # labs such as AQUON print are destruction totals (aqua regia), a different
    # quantity some 10x larger, so they go to "... totaal (destructie)", which
    # is shown but not scored. Separated to keep totals distinct from stock.
    "k-bodemvoorraad":                          {"canonical": "Kalium totaal", "confidence": 0.95},
    "uitwisselbaar kalium":                     {"canonical": "Kalium totaal", "confidence": 0.90},
    "kalium totaal":                            {"canonical": "Kalium totaal (destructie)", "confidence": 0.98},
    "kalium":                                   {"canonical": "Kalium totaal (destructie)", "confidence": 0.92},
    "mg-bodemvoorraad":                         {"canonical": "Magnesium totaal", "confidence": 0.95},
    "magnesium totaal":                         {"canonical": "Magnesium totaal (destructie)", "confidence": 0.98},
    "magnesium":                                {"canonical": "Magnesium totaal (destructie)", "confidence": 0.92},
    "ca-bodemvoorraad":                         {"canonical": "Calcium totaal", "confidence": 0.95},
    "calcium totaal":                           {"canonical": "Calcium totaal (destructie)", "confidence": 0.98},
    "calcium":                                  {"canonical": "Calcium totaal (destructie)", "confidence": 0.92},
    "na-bodemvoorraad":                         {"canonical": "Natrium totaal", "confidence": 0.95},
    "natrium totaal":                           {"canonical": "Natrium totaal (destructie)", "confidence": 0.98},
    "natrium":                                  {"canonical": "Natrium totaal (destructie)", "confidence": 0.92},
    "na-plantbeschikbaar":                      {"canonical": "Natrium beschikbaar", "confidence": 0.95},
    "natrium beschikbaar":                      {"canonical": "Natrium beschikbaar", "confidence": 0.98},
    "aluminium totaal":                         {"canonical": "Aluminium totaal", "confidence": 0.98},
    "aluminium":                                {"canonical": "Aluminium totaal", "confidence": 0.92},

    # ── Cations: beschikbaar ──
    "k-plantbeschikbaar":                       {"canonical": "Kalium beschikbaar", "confidence": 0.95},
    "kalium beschikbaar":                       {"canonical": "Kalium beschikbaar", "confidence": 0.98},
    "mg-plantbeschikbaar":                      {"canonical": "Magnesium beschikbaar", "confidence": 0.95},
    "magnesium beschikbaar":                    {"canonical": "Magnesium beschikbaar", "confidence": 0.98},
    "ca-plantbeschikbaar":                      {"canonical": "Calcium beschikbaar", "confidence": 0.95},
    "calcium beschikbaar":                      {"canonical": "Calcium beschikbaar", "confidence": 0.98},

    # ── Heavy metals ──
    "cu-plantbeschikbaar":                      {"canonical": "Koper beschikbaar", "confidence": 0.85},  # CCL3 extract ≠ totaal (destruction)
    "koper totaal":                             {"canonical": "Koper totaal", "confidence": 0.98},
    "koper":                                    {"canonical": "Koper totaal", "confidence": 0.90},
    "koper (cu)":                               {"canonical": "Koper totaal", "confidence": 0.98},
    "zn-plantbeschikbaar":                      {"canonical": "Zink beschikbaar", "confidence": 0.85},  # CCL3 extract ≠ totaal (destruction)
    "zink totaal":                              {"canonical": "Zink totaal", "confidence": 0.98},
    "zink":                                     {"canonical": "Zink totaal", "confidence": 0.90},
    "zink (zn)":                                {"canonical": "Zink totaal", "confidence": 0.98},

    # ── pH ──
    "zuurgraad":                                {"canonical": "pH-waarde", "confidence": 0.98},
    "zuurgraad (ph-cacl2)":                     {"canonical": "pH-waarde", "confidence": 0.98},
    "zuurgraad (ph)":                           {"canonical": "pH-waarde", "confidence": 0.97},   # Agro BemestingsWijzer
    "ph":                                       {"canonical": "pH-waarde", "confidence": 0.98},
    "ph-waarde":                                {"canonical": "pH-waarde", "confidence": 0.98},
    "ph-cacl2":                                 {"canonical": "pH-waarde", "confidence": 0.95},
    # pH-KCl is interchangeable with pH-CaCl2 on neutral/basic soil; pH-H2O is
    # not and has no accurate conversion, so it is kept out (LLM_SKIP_SUBSTRINGS).
    "zuurgraad (ph-kcl)":                       {"canonical": "pH-waarde", "confidence": 0.95},
    "ph-kcl":                                   {"canonical": "pH-waarde", "confidence": 0.95},
    "ph kcl":                                   {"canonical": "pH-waarde", "confidence": 0.95},

    # ── Chloride — REMOVED: lab-reported chloride (mg/kg, soil extraction)
    # does not correspond to DB "Wateroplosbare Zouten (chloride)" thresholds.
    # "chloride":                                 {"canonical": "Wateroplosbare Zouten (chloride)", "confidence": 0.95},
    # "chloorion":                                {"canonical": "Wateroplosbare Zouten (chloride)", "confidence": 0.90},
    # "wateroplosbare zouten":                    {"canonical": "Wateroplosbare Zouten (chloride)", "confidence": 0.95},

    # ── Organic matter / carbon ──
    "organische stof":                          {"canonical": "Gehalte organische stof", "confidence": 0.95},
    "organische stof (gloeiverlies)":           {"canonical": "Gehalte organische stof", "confidence": 0.95},
    # Waterbodem pipet format: OS corrected for lutum content. Used as the
    # Route 1 (component-formula) fallback OSTOF when Route 2 (raw_cum_2000um)
    # is unavailable.
    "organische stof (gec. voor lutum)":        {"canonical": "Gehalte organische stof", "confidence": 0.95},
    "organische stof, na lutum correctie":      {"canonical": "Gehalte organische stof", "confidence": 0.95},  # AL-West
    "organisch stof":                           {"canonical": "Gehalte organische stof", "confidence": 0.95},
    "humus":                                    {"canonical": "Gehalte organische stof", "confidence": 0.90},
    "gehalte organische stof":                  {"canonical": "Gehalte organische stof", "confidence": 0.98},
    "toc":                                      {"canonical": "Gehalte organische koolstof (TOC)", "confidence": 0.95},
    "organische koolstof":                      {"canonical": "Gehalte organische koolstof (TOC)", "confidence": 0.95},
    "gehalte organische koolstof":              {"canonical": "Gehalte organische koolstof (TOC)", "confidence": 0.95},
    # FIX: Aquon word order — "koolstof organisch" (noun before adjective)
    "koolstof organisch":                       {"canonical": "Gehalte organische koolstof (TOC)", "confidence": 0.95},
    # Agro BemestingsWijzer name for TOC
    "c-organisch":                              {"canonical": "Gehalte organische koolstof (TOC)", "confidence": 0.97},

    # ── CaCO3 / carbonaat aliases ──
    "calciumcarbonaat":                         {"canonical": "Kalk (CaCO3)", "confidence": 0.98},
    "kite (caco3)":                             {"canonical": "Kalk (CaCO3)", "confidence": 0.90},
    "kalk":                                     {"canonical": "Kalk (CaCO3)", "confidence": 0.90},
    "koolzure kalk":                            {"canonical": "Kalk (CaCO3)", "confidence": 0.97},   # Agro BemestingsWijzer
    "calciet (tic)":                            {"canonical": "Kalk (CaCO3)", "confidence": 0.90},
    "anorganisch koolstof":                     {"canonical": "Kalk (CaCO3)", "confidence": 0.90},
    "anorganisch koolstof (als c)":             {"canonical": "Kalk (CaCO3)", "confidence": 0.90},

    # ── Grain size direct aliases ──
    # NOTE: "fractie < 2 um" routes to raw_cum_2um (NOT directly to Lutum).
    # This is critical for Omegam Type3 reports where the unit is "% (m/m md)":
    # the cumulative pipeline's unit-rerouting logic detects the MD indicator
    # and redirects to raw_cum_2um_md, enabling correct mineral-factor conversion.
    "fractie < 2 um":                           {"canonical": "raw_cum_2um", "confidence": 0.98},
    "fractie < 2 µm":                           {"canonical": "raw_cum_2um", "confidence": 0.98},
    "lutum":                                    {"canonical": "Lutum (fractie < 2um)", "confidence": 0.98},
    "lutum (fractie < 2um)":                    {"canonical": "Lutum (fractie < 2um)", "confidence": 0.99},
    # Eurofins Omegam waterbodem (pipet method): Lutum reported as a standalone
    # row, not part of the cumulative curve — this format's cumulative series
    # starts at 16µm with no <2µm point. "pipetmethode" also matches
    # _NEN_METHOD_KEYWORDS, so this value is NEN-protected once matched.
    "lutumgehalte (pipetmethode)":               {"canonical": "Lutum (fractie < 2um)", "confidence": 0.99},
    "lutumgehalte":                              {"canonical": "Lutum (fractie < 2um)", "confidence": 0.99},
    "lutum (pipetmethode)":                      {"canonical": "Lutum (fractie < 2um)", "confidence": 0.99},
    # AL-West: the parser appends the method from the "Fracties (pipet)" heading.
    "fraktie < 2 µm (lutum) (pipet)":            {"canonical": "Lutum (fractie < 2um)", "confidence": 0.99},
    "fraktie < 2 um (lutum) (pipet)":            {"canonical": "Lutum (fractie < 2um)", "confidence": 0.99},
    # SYNLAB korrelgrootteverdeling lutum row: "min. delen <2um" with the unit
    # "% vd DS". The label names the fraction (mineral parts below 2 um); the
    # unit gives the basis, as everywhere else (measurement_basis). It used to
    # be read as MD despite the unit; the reported unit decides,
    # so it is the DS <2um bin and gets the usual DS->MD conversion.
    "min. delen <2um":   {"canonical": "raw_cum_2um", "confidence": 0.97},
    "min. delen < 2um":  {"canonical": "raw_cum_2um", "confidence": 0.97},
    # NOTE: BemestingsWijzer NIRS grain-size aliases (Klei <2µm, Silt 2-50µm,
    # Zand >50µm) were intentionally REMOVED. They are agronomic NIRS estimates
    # on a 50µm cutoff (not the 63µm NEN canonical) and only appear on standalone
    # BW reports, which are never scored on their own. When a BW is grouped with a
    # WBO, the WBO supplies the correct laser-derived grain-size; emitting the BW
    # NIRS values here would contaminate the grain-size criterion via the BW side
    # of the score average. Do NOT re-add these without revisiting KNOWN_ISSUES 5c.
    # Bare "Zand" from Aquon is on total dry-weight basis — use only if grain-size
    # derivation from the mineral-fraction series produces nothing.
    "zand":                                     {"canonical": "Zand (63um < fractie < 2mm)", "confidence": 0.60},
    # Catch-all: bare "korrelgroottefractie" with no size suffix — confidence kept
    # below the 0.7 min_confidence threshold so it always surfaces as low_confidence
    # for manual review rather than silently matching to Lutum.
    "korrelgroottefractie":                     {"canonical": "Lutum (fractie < 2um)", "confidence": 0.60},
    "korrelgrootte < 2 µm (lutum) (minerale delen)": {"canonical": "raw_cum_2um", "confidence": 0.95},

    # ── Korrelgrootte cumulative (Eurofins Analytico format) ──
    "korrelgrootte < 2 µm":                     {"canonical": "raw_cum_2um", "confidence": 0.99},
    "korrelgrootte < 2 um":                     {"canonical": "raw_cum_2um", "confidence": 0.99},

    # ── Korrelgroottefractie cumulative (Aquon format) ──
    # TWO SEPARATE NAMESPACES:
    #   raw_cum_*    = total dry-weight basis (plain "Korrelgroottefractie < X um")
    #   raw_cum_*_md = mineral-fraction basis  ("Korrelgroottefractie < X um / minerale delen")
    #
    # Grain-size derivation in matcher.py uses the _md series as primary input
    # (correct basis for Dutch NEN soil classification) and falls back to the
    # plain series only when no _md values are present.
    # Total-sample basis (plain):
    "korrelgroottefractie < 2 um":                      {"canonical": "raw_cum_2um",      "confidence": 0.99},
    "korrelgroottefractie < 8 um":                      {"canonical": "raw_cum_8um",      "confidence": 0.99},
    "korrelgroottefractie < 16 um":                     {"canonical": "raw_cum_16um",     "confidence": 0.99},
    "korrelgroottefractie < 32 um":                     {"canonical": "raw_cum_32um",     "confidence": 0.99},
    "korrelgroottefractie < 50 um":                     {"canonical": "raw_cum_50um",     "confidence": 0.99},
    "korrelgroottefractie < 63 um":                     {"canonical": "raw_cum_63um",     "confidence": 0.99},
    "korrelgroottefractie < 125 um":                    {"canonical": "raw_cum_125um",    "confidence": 0.99},
    "korrelgroottefractie < 250 um":                    {"canonical": "raw_cum_250um",    "confidence": 0.99},
    "korrelgroottefractie < 500 um":                    {"canonical": "raw_cum_500um",    "confidence": 0.99},
    "korrelgroottefractie < 1000 um":                   {"canonical": "raw_cum_1000um",   "confidence": 0.99},
    "korrelgroottefractie < 2000 um":                   {"canonical": "raw_cum_2000um",   "confidence": 0.99},
    # Mineral-fraction basis (_md suffix):
    "korrelgroottefractie < 2 um / minerale delen":     {"canonical": "raw_cum_2um_md",   "confidence": 0.99},
    "korrelgroottefractie < 8 um / minerale delen":     {"canonical": "raw_cum_8um_md",   "confidence": 0.99},
    "korrelgroottefractie < 16 um / minerale delen":    {"canonical": "raw_cum_16um_md",  "confidence": 0.99},
    "korrelgroottefractie < 32 um / minerale delen":    {"canonical": "raw_cum_32um_md",  "confidence": 0.99},
    "korrelgroottefractie < 50 um / minerale delen":    {"canonical": "raw_cum_50um_md",  "confidence": 0.99},
    "korrelgroottefractie < 63 um / minerale delen":    {"canonical": "raw_cum_63um_md",  "confidence": 0.99},
    "korrelgroottefractie < 125 um / minerale delen":   {"canonical": "raw_cum_125um_md", "confidence": 0.99},
    "korrelgroottefractie < 250 um / minerale delen":   {"canonical": "raw_cum_250um_md", "confidence": 0.99},
    "korrelgroottefractie < 500 um / minerale delen":   {"canonical": "raw_cum_500um_md", "confidence": 0.99},
    "korrelgroottefractie < 1000 um / minerale delen":  {"canonical": "raw_cum_1000um_md","confidence": 0.99},
    "korrelgroottefractie < 2000 um / minerale delen":  {"canonical": "raw_cum_2000um_md","confidence": 0.99},
    "korrelgrootte < 8 µm":                     {"canonical": "raw_cum_8um", "confidence": 0.99},
    "korrelgrootte < 8 um":                     {"canonical": "raw_cum_8um", "confidence": 0.99},
    "korrelgrootte < 16 µm":                    {"canonical": "raw_cum_16um", "confidence": 0.99},
    "korrelgrootte < 16 um":                    {"canonical": "raw_cum_16um", "confidence": 0.99},
    "korrelgrootte < 32 µm":                    {"canonical": "raw_cum_32um", "confidence": 0.99},
    "korrelgrootte < 32 um":                    {"canonical": "raw_cum_32um", "confidence": 0.99},
    "korrelgrootte < 50 µm":                    {"canonical": "raw_cum_50um", "confidence": 0.99},
    "korrelgrootte < 50 um":                    {"canonical": "raw_cum_50um", "confidence": 0.99},
    "korrelgrootte < 63 µm":                    {"canonical": "raw_cum_63um", "confidence": 0.99},
    "korrelgrootte < 63 um":                    {"canonical": "raw_cum_63um", "confidence": 0.99},
    "korrelgrootte < 125 µm":                   {"canonical": "raw_cum_125um", "confidence": 0.99},
    "korrelgrootte < 125 um":                   {"canonical": "raw_cum_125um", "confidence": 0.99},
    "korrelgrootte < 250 µm":                   {"canonical": "raw_cum_250um", "confidence": 0.99},
    "korrelgrootte < 250 um":                   {"canonical": "raw_cum_250um", "confidence": 0.99},
    "korrelgrootte < 500 µm":                   {"canonical": "raw_cum_500um", "confidence": 0.99},
    "korrelgrootte < 500 um":                   {"canonical": "raw_cum_500um", "confidence": 0.99},
    "korrelgrootte < 1000 µm":                  {"canonical": "raw_cum_1000um", "confidence": 0.99},
    "korrelgrootte < 1000 um":                  {"canonical": "raw_cum_1000um", "confidence": 0.99},
    "korrelgrootte < 2000 µm":                  {"canonical": "raw_cum_2000um", "confidence": 0.99},
    "korrelgrootte < 2000 um":                  {"canonical": "raw_cum_2000um", "confidence": 0.99},

    # ── Korrelgrootte > 2mm → Grof materiaal ──
    "korrelgrootte > 2 mm":                     {"canonical": "Grof materiaal (fractie)", "confidence": 0.95},
    "korrelgrootte > 2mm":                      {"canonical": "Grof materiaal (fractie)", "confidence": 0.95},

    # ── M50 getal → Korrelverdeling (M50) ──
    "m50 getal":                                {"canonical": "Korrelverdeling (M50)", "confidence": 0.98},
    "m50":                                      {"canonical": "Korrelverdeling (M50)", "confidence": 0.95},
    "m50 mediaan":                              {"canonical": "Korrelverdeling (M50)", "confidence": 0.98},
    "d60/d10":                                  {"canonical": "Korrelverdeling (D60/D10)", "confidence": 0.95},
    "d60/d10 ratio":                            {"canonical": "Korrelverdeling (D60/D10)", "confidence": 0.98},
    "korrelverdeling (d60/d10)":                {"canonical": "Korrelverdeling (D60/D10)", "confidence": 0.99},

    # ── Dry matter (Droge stof) — not in REQUIRED_COLS yet but alias-ready ──
    "droge stof":                               {"canonical": "Droge stof", "confidence": 0.98},
    "droge stof gehalte":                       {"canonical": "Droge stof", "confidence": 0.98},
    "drooggewicht":                             {"canonical": "Droge stof", "confidence": 0.90},

    # ── Grof materiaal / Bodemvreemd ──
    "grof materiaal":                           {"canonical": "Grof materiaal (fractie)", "confidence": 0.95},
    "grind > 2 mm":                             {"canonical": "Grof materiaal (fractie)", "confidence": 0.90},
    "grind":                                    {"canonical": "Grof materiaal (fractie)", "confidence": 0.85},
    "bodemvreemd":                              {"canonical": "Bodemvreemd", "confidence": 0.95},
    "afval > 2 mm":                             {"canonical": "Bodemvreemd", "confidence": 0.85},
    "puin > 2 mm":                              {"canonical": "Bodemvreemd", "confidence": 0.85},

    # ── Leem ──
    "leem":                                     {"canonical": "Leem (lutum+silt)", "confidence": 0.90},
    "leem (lutum+silt)":                        {"canonical": "Leem (lutum+silt)", "confidence": 0.98},
    "leemfractie":                              {"canonical": "Leemfractie (fractie < 10um)", "confidence": 0.90},

    # ── Minerale Delen < 16um ── (new canonical in CBO_rules.db EigID=43)
    "minerale delen < 16um":                    {"canonical": "Minerale Delen < 16um", "confidence": 0.99},
    "minerale delen < 16 um":                   {"canonical": "Minerale Delen < 16um", "confidence": 0.99},
    "minerale delen < 16 µm":                   {"canonical": "Minerale Delen < 16um", "confidence": 0.99},
    "fractie < 16 µm (minerale delen)":         {"canonical": "Minerale Delen < 16um", "confidence": 0.98},
    "fractie < 16 um (minerale delen)":         {"canonical": "Minerale Delen < 16um", "confidence": 0.98},
    "slib (< 16 µm)":                           {"canonical": "Minerale Delen < 16um", "confidence": 0.95},
    "slib (< 16 um)":                           {"canonical": "Minerale Delen < 16um", "confidence": 0.95},
    "slib (<16 µm)":                            {"canonical": "Minerale Delen < 16um", "confidence": 0.95},
    "slib (<16 um)":                            {"canonical": "Minerale Delen < 16um", "confidence": 0.95},

    # ══════════════════════════════════════════════════════════════════════
    # ADDITIONS — BemestingsWijzer (EurofinsOmegam Type1) formats
    # ══════════════════════════════════════════════════════════════════════

    # ── CEC bezetting variants (BemestingsWijzer format) ──
    "cec-bezetting":                            {"canonical": "CEC bezetting totaal", "confidence": 0.98},
    "ca-bezetting":                             {"canonical": "CEC bezetting calcium", "confidence": 0.98},
    "k-bezetting":                              {"canonical": "CEC bezetting kalium", "confidence": 0.98},
    "mg-bezetting":                             {"canonical": "CEC bezetting magnesium", "confidence": 0.98},

    # ── C/N-ratio with hyphen (BemestingsWijzer format) ──
    "c/n-ratio":                                {"canonical": "C/N verhouding", "confidence": 0.98},

    # ── P-bodemvoorraad with unit suffix (extractor-generated) ──
    "p-bodemvoorraad [mg p/100 g]":             {"canonical": "Fosfor voorraad", "confidence": 0.95},
    "p-bodemvoorraad [mg p2o5/100 g]":          {"canonical": "Fosfor voorraad", "confidence": 0.93},

    # ── C-anorganisch (BemestingsWijzer inorganic carbon → CaCO3) ──
    "c-anorganisch":                            {"canonical": "Kalk (CaCO3)", "confidence": 0.85},

    # ── N-leverend vermogen (BemestingsWijzer N supply) ──
    "n-leverend vermogen":                      {"canonical": "Stikstof levering", "confidence": 0.95},

    # ══════════════════════════════════════════════════════════════════════
    # ADDITIONS — Eurofins Analytico formats
    # ══════════════════════════════════════════════════════════════════════

    # ── Fosfaat totaal variants (Analytico reports P in 3 forms) ──
    "fosfaat totaal (p)":                       {"canonical": "Fosfor totaal (destructie)", "confidence": 0.98},
    # AL-West reports elemental P after the aqua regia digestion, as Analytico
    # does, in "mg/kg DS"; the override marks it as elemental (×2.2914 to P2O5).
    "fosfor (p)":                               {"canonical": "Fosfor totaal (destructie)", "confidence": 0.95,
                                                  "unit_override": "mg p/kg"},
    # AL-West analysis reports (2026, "Fracties (sedigraaf)"). The cumulative
    # series is on % Md DS; the parser adds ", minerale delen" to those labels
    # because "< 2 µm" and "< 16 µm" are printed on % DS as well. The unit
    # reroutes them to raw_cum_*_md, as for the other labs' series.
    "fractie < 2 µm, minerale delen":           {"canonical": "raw_cum_2um", "confidence": 0.98},
    "fractie < 16 µm, minerale delen":          {"canonical": "raw_cum_16um", "confidence": 0.98},
    "fractie < 32 µm, minerale delen":          {"canonical": "raw_cum_32um", "confidence": 0.98},
    "fractie < 50 µm, minerale delen":          {"canonical": "raw_cum_50um", "confidence": 0.98},
    "fractie < 63 µm, minerale delen":          {"canonical": "raw_cum_63um", "confidence": 0.98},
    "fractie < 125 µm, minerale delen":         {"canonical": "raw_cum_125um", "confidence": 0.98},
    "fractie < 250 µm, minerale delen":         {"canonical": "raw_cum_250um", "confidence": 0.98},
    "fractie < 500 µm, minerale delen":         {"canonical": "raw_cum_500um", "confidence": 0.98},
    "fractie < 1000 µm, minerale delen":        {"canonical": "raw_cum_1000um", "confidence": 0.98},
    "fractie < 2000 µm, minerale delen":        {"canonical": "raw_cum_2000um", "confidence": 0.98},
    "fractie < 16 µm":                          {"canonical": "raw_cum_16um", "confidence": 0.98},
    "fractie > 2mm (%)":                        {"canonical": "Grof materiaal (fractie)", "confidence": 0.95},
    "calciet (caco3)":                          {"canonical": "Kalk (CaCO3)", "confidence": 0.95},
    "stikstof volgens kjeldahl (n)":            {"canonical": "Stikstof totaal (N-Kjeldahl)", "confidence": 0.98},
    "zwavel, totaal [s]":                       {"canonical": "Zwavel totaal", "confidence": 0.98},
    "totaal organisch koolstof (toc)":          {"canonical": "Gehalte organische koolstof (TOC)", "confidence": 0.98},
    # Aqua regia totals, like the bare element names above.
    "kalium (k)":                               {"canonical": "Kalium totaal (destructie)", "confidence": 0.95},
    "magnesium (mg)":                           {"canonical": "Magnesium totaal (destructie)", "confidence": 0.95},
    "calcium (ca)":                             {"canonical": "Calcium totaal (destructie)", "confidence": 0.95},
    "natrium (na)":                             {"canonical": "Natrium totaal (destructie)", "confidence": 0.95},
    "aluminium (al)":                           {"canonical": "Aluminium totaal", "confidence": 0.95},
    "fosfaat totaal (po4)":                     {"canonical": "Fosfor totaal (destructie)", "confidence": 0.90},
    # unit_override rewrites the raw unit before UNIT_CONVERSIONS lookup so that
    # "g/kg ds" (ambiguous — could be elemental P or P2O5) becomes "g p2o5/kg ds",
    # which maps to factor=1000 (g→mg only, no ×2.2914 stoichiometric factor).
    "fosfaat totaal (p2o5)":                    {"canonical": "Fosfor totaal (destructie)", "confidence": 0.93,
                                                  "unit_override": "g p2o5/kg ds"},

    # ── Anorg. koolstof (CaCO3) — Analytico abbreviation with period ──
    "anorg. koolstof (caco3)":                  {"canonical": "Kalk (CaCO3)", "confidence": 0.97},

    # ── Korrelgrootte with method suffix (Analytico specific) ──
    "korrelgrootte < 2 µm, gravimetrisch":      {"canonical": "Lutum (fractie < 2um)", "confidence": 0.98},
    "korrelgrootte < 2 um, gravimetrisch":      {"canonical": "Lutum (fractie < 2um)", "confidence": 0.98},
    "korrelgrootte < 2 µm (stokes), laser":     {"canonical": "Lutum (fractie < 2um)", "confidence": 0.95},
    "korrelgrootte < 2 um (stokes), laser":     {"canonical": "Lutum (fractie < 2um)", "confidence": 0.95},
    "korrelgrootte < 2 µm, laser":              {"canonical": "raw_cum_2um", "confidence": 0.95},
    "korrelgrootte < 2 um, laser":              {"canonical": "raw_cum_2um", "confidence": 0.95},
    # ── Korrelgrootte laser-suffixed (all thresholds) — generated by parser
    #    disambiguation step for MD-basis rows. Mapped to plain raw_cum_*;
    #    the matcher's unit-based rerouting (line 958-975) detects "min. delen"
    #    in the unit string and redirects to raw_cum_*_md automatically.
    "korrelgrootte < 8 µm, laser":              {"canonical": "raw_cum_8um", "confidence": 0.95},
    "korrelgrootte < 8 um, laser":              {"canonical": "raw_cum_8um", "confidence": 0.95},
    "korrelgrootte < 16 µm, laser":             {"canonical": "raw_cum_16um", "confidence": 0.95},
    "korrelgrootte < 16 um, laser":             {"canonical": "raw_cum_16um", "confidence": 0.95},
    "korrelgrootte < 32 µm, laser":             {"canonical": "raw_cum_32um", "confidence": 0.95},
    "korrelgrootte < 32 um, laser":             {"canonical": "raw_cum_32um", "confidence": 0.95},
    "korrelgrootte < 50 µm, laser":             {"canonical": "raw_cum_50um", "confidence": 0.95},
    "korrelgrootte < 50 um, laser":             {"canonical": "raw_cum_50um", "confidence": 0.95},
    "korrelgrootte < 63 µm, laser":             {"canonical": "raw_cum_63um", "confidence": 0.95},
    "korrelgrootte < 63 um, laser":             {"canonical": "raw_cum_63um", "confidence": 0.95},
    "korrelgrootte < 125 µm, laser":            {"canonical": "raw_cum_125um", "confidence": 0.95},
    "korrelgrootte < 125 um, laser":            {"canonical": "raw_cum_125um", "confidence": 0.95},
    "korrelgrootte < 250 µm, laser":            {"canonical": "raw_cum_250um", "confidence": 0.95},
    "korrelgrootte < 250 um, laser":            {"canonical": "raw_cum_250um", "confidence": 0.95},
    "korrelgrootte < 500 µm, laser":            {"canonical": "raw_cum_500um", "confidence": 0.95},
    "korrelgrootte < 500 um, laser":            {"canonical": "raw_cum_500um", "confidence": 0.95},
    "korrelgrootte < 1000 µm, laser":           {"canonical": "raw_cum_1000um", "confidence": 0.95},
    "korrelgrootte < 1000 um, laser":           {"canonical": "raw_cum_1000um", "confidence": 0.95},
    "korrelgrootte < 2000 µm, laser":           {"canonical": "raw_cum_2000um", "confidence": 0.95},
    "korrelgrootte < 2000 um, laser":           {"canonical": "raw_cum_2000um", "confidence": 0.95},

    # ── Korrelgroottefractie > 2000 um — Aquon coarse fraction ──
    "korrelgroottefractie > 2000 um":           {"canonical": "Grof materiaal (fractie)", "confidence": 0.95},

    # ══════════════════════════════════════════════════════════════════════
    # ADDITIONS — Eurofins Omegam (Type3) formats
    # ══════════════════════════════════════════════════════════════════════

    # ── tot. carbonaat — Omegam abbreviation for total carbonate ──
    "tot. carbonaat":                           {"canonical": "Kalk (CaCO3)", "confidence": 0.95},

    # ── "fractie < X um" without "korrelgrootte" prefix — Omegam format ──
    "fractie < 8 um":                           {"canonical": "raw_cum_8um", "confidence": 0.99},
    "fractie < 16 um":                          {"canonical": "raw_cum_16um", "confidence": 0.99},
    "fractie < 16 µm":                          {"canonical": "raw_cum_16um", "confidence": 0.99},   # AL-West
    # Waterbodem pipet format qualifies this specific bin with "(pipetmethode)"
    # — the other cumulative bins (32/63/250/1000 um) do not carry this suffix.
    "fractie < 16 um (pipetmethode)":           {"canonical": "raw_cum_16um", "confidence": 0.99},
    "fractie < 32 um":                          {"canonical": "raw_cum_32um", "confidence": 0.99},
    "fractie < 50 um":                          {"canonical": "raw_cum_50um", "confidence": 0.99},
    "fractie < 63 um":                          {"canonical": "raw_cum_63um", "confidence": 0.99},
    "fractie < 125 um":                         {"canonical": "raw_cum_125um", "confidence": 0.99},
    "fractie < 250 um":                         {"canonical": "raw_cum_250um", "confidence": 0.99},
    "fractie < 500 um":                         {"canonical": "raw_cum_500um", "confidence": 0.99},
    "fractie < 1000 um":                        {"canonical": "raw_cum_1000um", "confidence": 0.99},
    # Waterbodem pipet format uses "mm" with a comma decimal for the top bin,
    # not "um" like the rest of this series — this is the <2mm mineral-factor
    # bin (raw_cum_2000um), critical for DS→MD conversion (Route 2).
    "fractie < 2,0 mm":                         {"canonical": "raw_cum_2000um", "confidence": 0.99},
    "fractie < 2.0 mm":                         {"canonical": "raw_cum_2000um", "confidence": 0.99},
    "fractie < 2 mm":                           {"canonical": "raw_cum_2000um", "confidence": 0.99},
}


# ── 3. DEDUPLICATION PRIORITY ─────────────────────────────────────────────
#
# When multiple extracted parameters resolve to the same canonical,
# keep only the one with the highest priority (lowest number).
#
# Key:   canonical parameter name
# Value: list of (pattern, priority) tuples. Pattern is matched against
#        the lowercase extracted parameter name using `in` containment.
#        Lower priority number = preferred. If no pattern matches,
#        priority defaults to 99.
#
# The first extracted row whose name matches the highest-priority
# (lowest number) pattern wins. All others are dropped before matching.

DEDUP_PRIORITY: dict[str, list[tuple[str, int]]] = {

    # Fosfor: DB thresholds are in mg P2O5/kg (confirmed from reference card).
    # Prefer P2O5 source forms (no conversion error); elemental P forms need ×2.2914.
    "Fosfor totaal (destructie)": [
        ("mg p2o5/kg", 1),
        ("mg p2o5/100g", 1),
        ("mg p2o5/100 g", 1),
        ("fosfaat totaal (p2o5)", 1),        # Analytico P2O5 form — direct match to DB unit
        ("fosfaat totaal (p)", 2),           # Analytico elemental P — needs ×2.2914
        ("mg p/100g", 2),
        ("mg p/100 g", 2),
        ("mg p/kg", 2),
        ("fosfaat totaal (po4)", 3),         # PO4 — least preferred
        # p-bodemvoorraad (P-AL) maps to "Fosfor voorraad", a different analysis
    ],

    # Lutum: gravimetrisch > minerale delen > Stokes > laser
    "Lutum (fractie < 2um)": [
        ("gravimetrisch", 1),
        ("minerale delen", 2),
        ("lutum", 3),
        ("stokes", 4),
        ("laser", 5),
    ],

    # pH: CaCl2 is the scoring baseline; KCl is interchangeable on basic soil
    "pH-waarde": [
        ("cacl2", 1),
        ("kcl", 2),
        ("zuurgraad", 3),
        ("ph", 4),
    ],

    # Zwavel: prefer mg S/kg or % over mmol+/kg or kg/ha
    "Zwavel totaal": [
        ("mg s/kg", 1),
        ("g s/kg", 1),
        ("%", 2),
        ("mmol", 3),
        ("kg/ha", 99),  # unconvertible without bulk density
    ],

    # Grof materiaal: prefer grind over afval/puin
    "Grof materiaal (fractie)": [
        ("grind", 1),
        ("grof materiaal", 2),
        ("afval", 3),
        ("puin", 3),
    ],

    # Organische stof: direct gravimetric measurement beats LOI-derived estimates.
    # gloeiverlies is now its OWN canonical in CBO_rules.db — it is NOT a proxy
    # for organische stof anymore and has been removed from this priority list.
    "Gehalte organische stof": [
        ("gehalte organische stof", 1),
        ("organisch stof", 1),
        ("organische stof", 1),       # catches "organische stof (gloeiverlies)" too
        ("humus", 3),
    ],

    # TOC: prefer dedicated TOC analysis over derived c-organisch proxies
    "Gehalte organische koolstof (TOC)": [
        ("gehalte organische koolstof", 1),
        ("koolstof organisch", 1),    # Aquon word-order variant
        ("toc", 1),
        ("organische koolstof", 2),
        ("c-organisch", 3),
    ],

    # Kalk (CaCO3): volumetric/calcimetry beats derived anorganisch koolstof.
    # calciumcarbonaat / koolzure kalk are direct; anorganisch koolstof needs
    # a stoichiometric conversion (×8.33) and is less reliable.
    "Kalk (CaCO3)": [
        ("calciumcarbonaat", 1),
        ("koolzure kalk", 1),
        ("anorg. koolstof (caco3)", 1),   # Analytico direct CaCO3 value
        ("kalk", 2),
        ("calciet", 3),
        ("anorganisch koolstof", 4),  # derived from C — use only as fallback
        ("c-anorganisch", 4),         # BemestingsWijzer C form — also derived
    ],

    # Cations: the stock (bodemvoorraad) and the destruction total are separate
    # canonicals; within each, prefer the explicit name.
    "Kalium totaal": [
        ("k-bodemvoorraad", 1),
        ("uitwisselbaar kalium", 2),
    ],
    "Magnesium totaal": [
        ("mg-bodemvoorraad", 1),
    ],
    "Calcium totaal": [
        ("ca-bodemvoorraad", 1),
    ],
    "Natrium totaal": [
        ("na-bodemvoorraad", 1),
    ],
    "Kalium totaal (destructie)": [
        ("kalium totaal", 1),
        ("kalium", 2),
    ],
    "Magnesium totaal (destructie)": [
        ("magnesium totaal", 1),
        ("magnesium", 2),
    ],
    "Calcium totaal (destructie)": [
        ("calcium totaal", 1),
        ("calcium", 2),
    ],
    "Natrium totaal (destructie)": [
        ("natrium totaal", 1),
        ("natrium", 2),
    ],
    "Aluminium totaal": [
        ("aluminium totaal", 1),
        ("aluminium", 2),
    ],
}


# ── 4. LLM SKIP PREFIXES / SUBSTRINGS ────────────────────────────────────
#
# Parameters whose normalised name starts with or contains any of these
# strings are skipped before the LLM call — they are known to be outside
# REQUIRED_COLS and sending them to Gemini wastes API cost and latency.
#
# Rules:
#   LLM_SKIP_PREFIXES   — checked with str.startswith() on the lowercased name
#   LLM_SKIP_SUBSTRINGS — checked with `substring in name` on the lowercased name
#
# Only add entries here when you are CERTAIN the parameter can never map to
# a REQUIRED_COLS canonical. Do not add ambiguous names.

LLM_SKIP_PREFIXES: tuple[str, ...] = (
    # Merger metadata — internal keys, never a scoring parameter
    "__meta_",
    # PAK / polycyclische aromatische koolwaterstoffen
    "naftaleen", "fenantreen", "fenanthreen", "antraceen", "anthraceen",
    "fluorantheen", "chryseen",
    "benzo(", "indeno(",
    # OCB (organochloor bestrijdingsmiddelen)
    "aldrin", "dieldrin", "endrin", "isodrin", "telodrin",
    "heptachloor", "chloordaan", "endosulfan",
    "hexachloorbenzeen", "hexachloorbutadieen", "pentachloorbenzeen",
    "alfa-hexachloor", "beta-hexachloor", "gamma-hexachloor", "delta-hexachloor",
    # OCB — HCH isomers (Analytico format: "alfa-HCH", "beta-HCH", etc.)
    "alfa-hch", "beta-hch", "gamma-hch", "delta-hch",
    # OCB — chloordaan isomers
    "alfa-chloordaan", "gamma-chloordaan",
    "cis-chloordaan", "trans-chloordaan",
    "cis-heptachloorepoxide", "trans-heptachloorepoxide",
    "alfa-endosulfan", "beta-endosulfan",
    # DDT/DDD/DDE individual isomers (Analytico format)
    "o,p'-", "p,p'-",
    # PFAS — full Dutch names
    "perfluor", "1h,1h,2h,2h-perfluor", "2-(perfluor",
    "n-methyl perfluor", "n-methylperfluor", "bisperfluor",
    # PFAS — abbreviated forms (Analytico format)
    "pfba", "pfbs", "pfpea", "pfpes", "pfhxa", "pfhxs",
    "pfhpa", "pfhps", "pfoa", "pfos", "pfna",
    "pfda", "pfds", "pfunda", "pfdoda", "pftrda",
    "pfteda", "pfhxda", "pfoda",
    "etfosaa", "mepfosaa", "etfosa", "mefosa",
    "pfosa", "hpfhpa", "4hpfunda", "f53b", "dona",
    "mefbsa", "mefbsaa", "pf-3,7", "pfbsa",
    # Som-parameters (aggregate contaminant sums)
    "som heptachloor", "som 6 poly", "som 7 poly",
    "som 21 organo", "som 23 organo", "som 10 polycycl",
    "som lineair", "som vertakte",
    # PCB individual congeners (Analytico format: "PCB 28", "PCB 52", etc.)
    "pcb ",
    # PAK VROM aggregate
    "pak vrom", "pak ",
    # Chromatogram / TPH labels
    "tph/", "tph ",
    # Fenolen
    "pentachloorfenol",
    # Veldinformatie
    "bemonstering", "deelmonster", "temperatuur",
    "aantal deelmonsters", "grondsoortcode", "meettemperatuur",
    # Agro BemestingsWijzer — biological / physical parameters not in REQUIRED_COLS
    "microbiële biomassa", "microbiële activiteit",
    "schimmel biomassa", "bacteriële biomassa",
    "bulkdichtheid",
    # Waterbodem contaminant metals — never in REQUIRED_COLS
    "arseen", "barium", "cadmium", "chroom", "kobalt", "kwik", "lood",
    "molybdeen", "nikkel", "ijzer",
    # Individual PCB congeners with IUPAC-numbered prefixes (start with digits)
    "2,2'", "2,3'", "2,4",
    # Other
    "mepfosa",
    # ── SYNLAB spellings (differ from Analytico/AQUON) ───────────────────
    # PAK without the silent 'h' (SYNLAB: "fluoranteen" vs "fluorantheen")
    "fluoranteen",
    # OCB isomers with "alpha-/-ph" spelling and no apostrophes in DDT family
    "alpha-", "o,p-", "p,p-",
    # Aggregate contaminant sums + split-header fragments ("Som"/"som ...").
    # No CBC scoring parameter starts with "som".
    "som",
    # PAK / mineral-oil aggregates and C-fractions
    "pak-totaal", "fractie c", "totaal olie",
    # Sample-prep artefacts
    "gewicht artefact", "aard van de artefact",
)

LLM_SKIP_SUBSTRINGS: tuple[str, ...] = (
    "chlorbifenyl",       # PCBs: alle polychloorbifenyl-varianten (single-o spelling)
    "chloorbifenyl",      # PCBs: double-o Dutch spelling (Analytico format)
    "dichloordifenyl",    # DDT/DDD/DDE familie
    "p/fe-ratio",         # afgeleide verhouding, geen primaire parameter
    "minerale olie",
    "som 2,4",            # som DDT/DDD/DDE-varianten
    "(som)",              # catches all "(som) (factor 0,7)" aggregate parameters
    # Agro BemestingsWijzer — ratios not in REQUIRED_COLS
    "c/s-ratio",
    "c/os-ratio",
    # NOTE: "slib (<16" was previously skipped here, but "Minerale Delen < 16um" is
    # now a real canonical in CBO_rules.db (EigID=43). It is handled by ALIAS_MAP instead.
    # Agro grain-size variants not in REQUIRED_COLS (other slib sizes remain skippable)
    # Waterbodem — som-parameters and field info not in REQUIRED_COLS
    "som heptachloorepoxide",
    "p/fe",               # P/Fe-ratio and variants
    # PFAS — fluorotelomere and sulfonamido compound families
    "fluortelomeer",
    "sulfonamido",
    "carbonzuur",         # catches misc. fluorotelomeer acid names
    "grond < 2 mm",       # Omegam: all material passing 2 mm, organic matter included; not scored
    "tph",                # Total Petroleum Hydrocarbons
    "8:2 dipap",
    "dipap",
    # BemestingsWijzer / Agro — parameters not in REQUIRED_COLS
    "schimmel/bacterie",
    "na-bezetting",
    "h-bezetting",
    "al-bezetting",
    "s-leverend",         # S-leverend vermogen — not in REQUIRED_COLS
    "ph-h2o",             # pH-H2O is not comparable to the CaCl2/KCl norms
    "ph (h2o)",
    "ph h2o",
    "(ph-h2o)",
    "chloride",           # Lab chloride ≠ DB "Wateroplosbare Zouten (chloride)" — do not score
    # BemestingsWijzer NIRS grain-size (50µm cutoff) — must NOT match 63µm canonicals.
    # Aliases removed per KNOWN_ISSUES 5c; skip here to block LLM fallback too.
    "klei (<2",           # Klei (<2 µm) NIRS — would incorrectly match Lutum
    "silt (2-50",         # Silt (2-50 µm) NIRS — wrong cutoff vs NEN 2-63µm
    "zand (>50",          # Zand (>50 µm) NIRS — wrong cutoff vs NEN 63µm-2mm
    "etpfosaa",
)


# ── 5. DERIVED PARAMETERS ─────────────────────────────────────────────────
#
# Parameters that can be calculated from other already-converted canonicals
# when not directly reported by the lab.
#
# Each entry defines:
#   "inputs"     — list of canonical names required (must all be present and converted)
#   "expression" — callable taking a dict of {canonical: converted_value}
#   "priority"   — 1=direct report (never derived), 2=TOC+N based, 3=OM-based fallback
#   "notes"      — explanation and caveats
#
# Pipeline behaviour:
#   1. After all direct matching, check which canonicals are still missing.
#   2. For each missing canonical with a DERIVED_PARAMS entry, check all inputs present.
#   3. If yes, compute and insert with confidence=0.80 (lower than direct match).
#   4. Never overwrite a directly matched value with a derived one.

DERIVED_PARAMS: dict[str, dict] = {

    # ── C/N verhouding ─────────────────────────────────────────────────────
    # C/N = (organic carbon %) * 10000 / (total N in mg N/kg)
    # Unit check: (% * 10000 = mg C/kg) / (mg N/kg) = dimensionless. Correct.
    #
    # Caveats:
    #   - N-Kjeldahl = organic-N + NH4-N, excludes NO3-N. Standard for soil C/N.
    #   - TOC must be true organic C (inorganic C excluded). "Gehalte organische
    #     koolstof (TOC)" is correct; do NOT use kalk/carbonate carbon.
    #   - Fallback via OM: if TOC absent, TOC ~ OM * 0.58 (van Bemmelen). Approximation.
    #   - Always prefer a directly reported C/N over either derivation.
    "C/N verhouding": {
        "inputs": ["Gehalte organische koolstof (TOC)", "Stikstof totaal (N-Kjeldahl)"],
        "expression": lambda v: (
            (v["Gehalte organische koolstof (TOC)"] * 10000.0) / v["Stikstof totaal (N-Kjeldahl)"]
            if v["Stikstof totaal (N-Kjeldahl)"] > 0 else None
        ),
        "priority": 2,
        "confidence": 0.80,
        "notes": "C/N = (TOC% * 10000) / (N mg/kg). Requires both TOC and N-Kjeldahl.",
    },

    # ── C/N verhouding via organic matter (last resort) ────────────────────
    # Only used when TOC is absent. Lower confidence.
    "C/N verhouding (via OM)": {
        "inputs": ["Gehalte organische stof", "Stikstof totaal (N-Kjeldahl)"],
        "expression": lambda v: (
            (v["Gehalte organische stof"] * 0.58 * 10000.0) / v["Stikstof totaal (N-Kjeldahl)"]
            if v["Stikstof totaal (N-Kjeldahl)"] > 0 else None
        ),
        "priority": 3,
        "confidence": 0.70,
        "notes": "C/N via OM%*0.58 (van Bemmelen factor). Approximation; use only if TOC absent.",
    },
}


# ── 6. GLOEIREST / GLOEIVERLIES INVERSION NOTE ────────────────────────────
#
# Gloeirest and Gloeiverlies are NOT simple complements of each other in all contexts.
#
# Gloeirest (ash residue after ignition):
#   A sidecar "Gloeirest", not scored. Its only use is the complement below.
#
# Gloeiverlies (loss on ignition = organic/volatile fraction):
#   In CBO_rules.db this is its OWN canonical (EigID=42), used for ceramic/brick
#   clay targets. It must NOT be folded into "Gehalte organische stof":
#     - Gloeiverlies includes organic matter + crystal water + CO2 from carbonates
#     - Gehalte organische stof excludes carbonate CO2 and uses different methods
#
# Complement (Gloeiverlies = 100 - Gloeirest):
#   Applied in the matcher only when the lab reports Gloeirest and not
#   Gloeiverlies.
#
# Rule summary:
#   Gloeirest    -> "Gloeirest"                         (sidecar, not scored)
#   Gloeiverlies -> "Gloeiverlies"                      (direct, own canonical)
#   Gloeirest    -> "Gloeiverlies" via (100 - value)    (only when Gloeiverlies absent)
#   Gloeiverlies -> "Gehalte organische stof"           (NEVER — wrong in new DB)


# ── 7. CBC NORMS: BASIS, DERIVED VALUES, LAB DISAGREEMENT ──────────────
#
# CBC norms score grain size on dry-solids (DS) basis and
# converts mineral-basis (MD) laser fractions with
#     L = 1 - organic - kalk - grof        (fractions of the dry solids)
# preferring gloeiverlies as the organic term and falling back to organische
# stof. The order below is that preference; swap it, or set the environment
# variable CBC_DS_ORGANIC_TERM, to change it without touching the code.
DS_BASIS_ORGANIC_PREFERENCE: tuple[str, ...] = ("Gloeiverlies", "Gehalte organische stof")

# Canonicals the matcher computes itself (Step 5c3/4). No lab row may map onto
# them and they are left out of the LLM's canonical list.
DERIVED_ONLY_CANONICALS: frozenset[str] = frozenset({
    "Zandgehalte (% ds)",
    "Siltgehalte (% ds)",
    "Lutumgehalte (% ds)",
    "Leemfractie lutum+silt (% ds)",
    "Fractie 63-250um (% ds)",
    "Fractie 250um-2mm (% ds)",
    "Organische stof + lutum (% ds)",
    "Minerale Delen < 2um",
    "Minerale Delen < 63um",
    "Minerale Delen < 250um",
})

# When a WBO and its BW supplement both report one of these, the merged sample
# scores the mean of the two (parallel lab measurements of the same sample, measured at different
# times; neither is more right). See sample_merger.merge_sample_params.
AVERAGE_ON_LAB_DISAGREEMENT: frozenset[str] = frozenset({"Gehalte organische stof"})
