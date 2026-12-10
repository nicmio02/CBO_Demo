REQUIRED_COLS = [
    "Zand (63um < fractie < 2mm)",           # %
    "(250um < fractie < 2mm)",               # %
    "(63um < fractie < 250um)",              # %
    "Silt (2um < fractie < 63um)",           # %
    "(20 < fractie < 63um)",                 # %
    "Leemfractie (fractie < 10um)",          # %
    "Lutum (fractie < 2um)",                 # %
    "Leem (lutum+silt)",                     # %
    "Korrelverdeling (D60/D10)",             # unitless (ratio)
    "Korrelverdeling (M50)",                 # um
    "Gehalte organische koolstof (TOC)",     # %
    "Gehalte organische stof",               # %
    "Kalk (CaCO3)",                          # %
    "pH-waarde",                             # pH
    "Grof materiaal (fractie)",              # %
    "Fosfor totaal (destructie)",            # mg P/kg
    "Fosfor beschikbaar",                    # mg P/kg
    "Stikstof totaal (N-Kjeldahl)",          # mg N/kg
    "Ammonium totaal",                       # mg NH4+/kg
    "C/N verhouding",                        # unitless
    "Zwavel totaal",                         # %
    "Zwavel beschikbaar",                    # mg S/kg
    "Wateroplosbare Zouten (chloride)",      # %
    "CEC",                                   # mmol+/kg
    "Kalium totaal",                         # mmol+/kg
    "Kalium beschikbaar",                    #
    "Magnesium totaal",                      # mmol+/kg
    "Magnesium beschikbaar",                 #
    "Calcium totaal",                        # mmol+/kg
    "Calcium beschikbaar",                   # mmol Ca/L
    "Aluminium totaal",                      #
    "Natrium totaal",                        # mmol+/kg
    "Zink totaal",                           # ug/kg
    "Koper totaal",                          # ug/kg
    "Gloeiverlies",                          # %
    "Minerale Delen < 16um",                 # %
    # Extended CBC norms (CBO_rules.db): Agro values re-enabled or added
    "CEC bezetting totaal",                  # %
    "CEC bezetting calcium",                 # %
    "CEC bezetting kalium",                  # %
    "CEC bezetting magnesium",               # %
    "Stikstof levering",                     # kg N/ha (Agro calculates it)
    "Fosfor voorraad",                       # mg P2O5/kg (P-AL)
    "Natrium beschikbaar",                   # mg Na/kg
    "Zink beschikbaar",                      # ug/kg
    "Koper beschikbaar",                     # ug/kg
    # CBC norms: grain size on DS basis, derived in the matcher (Step 5c3/4)
    "Zandgehalte (% ds)",                    # %
    "Siltgehalte (% ds)",                    # %
    "Lutumgehalte (% ds)",                   # %
    "Leemfractie lutum+silt (% ds)",         # %
    "Fractie 63-250um (% ds)",               # %
    "Fractie 250um-2mm (% ds)",              # %
    "Organische stof + lutum (% ds)",        # %
    # CBC norms: cumulative mineral fractions on MD basis
    "Minerale Delen < 2um",                  # %
    "Minerale Delen < 63um",                 # %
    "Minerale Delen < 250um",                # %
    # Destruction totals (e.g. AQUON aqua regia), kept apart from the
    # exchangeable stock above ("K-bodemvoorraad" etc.), which is what CBC
    # norms use. Shown, not scored.
    "Kalium totaal (destructie)",            # mg/kg
    "Magnesium totaal (destructie)",         # mg/kg
    "Calcium totaal (destructie)",           # mg/kg
    "Natrium totaal (destructie)",           # mg/kg
]
