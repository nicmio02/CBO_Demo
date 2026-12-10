"""
Standalone verification for:
- the DS->MD grain-size basis conversion fix (DS_TO_MD_CONVERSION_HANDOFF.md)
- the waterbodem pipet-format Lutum/Silt + Minerale Delen <16um fix
  (WATERBODEM_PIPET_PARSING_HANDOFF.md)

Feeds synthetic extracted-parameter rows straight into
pipeline.matcher.match_parameters() (no LLM calls — all parameter names below
resolve via the deterministic alias table) and asserts on the resulting
scored values.

Run: .venv/bin/python -m pipeline.tests.test_ds_md_conversion
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline import matcher

FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        FAILURES.append(label)


def row(parameter: str, value: str, unit: str, sample_id: str) -> dict:
    return {"parameter": parameter, "value": value, "unit": unit, "sample_id": sample_id}


def test_a_ds_native_converts() -> None:
    """DS-native cumulative series (no protected/pipet value) must be ÷MF-converted."""
    print("\nTest A — DS-native series converts to MD basis")
    extracted = [
        row("korrelgrootte < 2 µm", "13.5", "% (m/m ds)", "TEST_A"),
        row("korrelgrootte < 16 µm", "24.8", "% (m/m ds)", "TEST_A"),
        row("korrelgrootte < 32 µm", "31.5", "% (m/m ds)", "TEST_A"),
        row("korrelgrootte < 63 µm", "38.4", "% (m/m ds)", "TEST_A"),
        row("korrelgrootte < 250 µm", "46.2", "% (m/m ds)", "TEST_A"),
        row("korrelgrootte < 2000 µm", "49.7", "% (m/m ds)", "TEST_A"),
        row("organische stof", "27.4", "%", "TEST_A"),
    ]
    scoring_df = matcher.match_parameters(extracted, min_confidence=0.7, diagnostic=False)
    result = scoring_df.iloc[0]

    lutum = result["Lutum (fractie < 2um)"]
    silt = result["Silt (2um < fractie < 63um)"]
    zand = result["Zand (63um < fractie < 2mm)"]
    total = lutum + silt + zand
    print(f"    Lutum={lutum:.2f}  Silt={silt:.2f}  Zand={zand:.2f}  sum={total:.2f}")

    check("Lutum ~= 27.2 (was 13.5 pre-fix)", abs(lutum - 27.2) < 0.5, f"got {lutum:.2f}")
    check("Silt ~= 50.1", abs(silt - 50.1) < 0.5, f"got {silt:.2f}")
    check("Zand ~= 22.7", abs(zand - 22.7) < 0.5, f"got {zand:.2f}")
    check("Lutum + Silt + Zand ~= 100", abs(total - 100.0) < 0.5, f"got {total:.2f}")


def test_b_md_native_unchanged() -> None:
    """MD-native (laser, _md-routed) series must NOT be touched by the DS->MD fix."""
    print("\nTest B — MD-native series stays unchanged")
    extracted = [
        row("korrelgrootte < 2 µm", "21.7", "% (m/m md)", "TEST_B"),
        row("korrelgrootte < 63 µm", "54.0", "% (m/m md)", "TEST_B"),
        row("korrelgrootte < 250 µm", "87.2", "% (m/m md)", "TEST_B"),
        row("korrelgrootte < 1000 µm", "99.1", "% (m/m md)", "TEST_B"),
    ]
    scoring_df = matcher.match_parameters(extracted, min_confidence=0.7, diagnostic=False)
    result = scoring_df.iloc[0]

    lutum = result["Lutum (fractie < 2um)"]
    silt = result["Silt (2um < fractie < 63um)"]
    zand = result["Zand (63um < fractie < 2mm)"]
    total = lutum + silt + zand
    print(f"    Lutum={lutum:.2f}  Silt={silt:.2f}  Zand={zand:.2f}  sum={total:.2f}")

    check("Lutum == 21.7 exactly", abs(lutum - 21.7) < 0.05, f"got {lutum:.2f}")
    check("Silt == 32.3 exactly", abs(silt - 32.3) < 0.05, f"got {silt:.2f}")
    check("Zand == 46.0 exactly", abs(zand - 46.0) < 0.05, f"got {zand:.2f}")
    check("Lutum + Silt + Zand == 100.0", abs(total - 100.0) < 0.05, f"got {total:.2f}")


def test_c_protected_lutum_not_overwritten() -> None:
    """A directly-measured (NEN-method) Lutum must win over a *different*
    cumulative-recomputed value, and still get ÷MF-rescaled (not left on DS)."""
    print("\nTest C — protected pipet Lutum preserved, not overwritten by cumulative recompute")
    extracted = [
        # Directly-measured, NEN-protected (gravimetrisch keyword) — the value that must survive.
        row("korrelgrootte < 2 µm, gravimetrisch", "13.5", "% ds", "TEST_C"),
        # A *different* plain cumulative <2um reading (e.g. laser) — must be discarded, not used.
        row("korrelgrootte < 2 µm", "20.0", "% (m/m ds)", "TEST_C"),
        row("korrelgrootte < 16 µm", "24.8", "% (m/m ds)", "TEST_C"),
        row("korrelgrootte < 32 µm", "31.5", "% (m/m ds)", "TEST_C"),
        row("korrelgrootte < 63 µm", "38.4", "% (m/m ds)", "TEST_C"),
        row("korrelgrootte < 250 µm", "46.2", "% (m/m ds)", "TEST_C"),
        row("korrelgrootte < 2000 µm", "49.7", "% (m/m ds)", "TEST_C"),
        row("organische stof", "27.4", "%", "TEST_C"),
    ]
    scoring_df = matcher.match_parameters(extracted, min_confidence=0.7, diagnostic=False)
    result = scoring_df.iloc[0]
    lutum = result["Lutum (fractie < 2um)"]
    print(f"    Lutum={lutum:.2f}  (expect ~27.2 = 13.5/0.497; NOT ~40.2 = 20.0/0.497)")

    check("Lutum derived from protected 13.5% value (~27.2)", abs(lutum - 27.2) < 0.5, f"got {lutum:.2f}")
    check("Lutum NOT derived from discarded 20.0% cumulative value (~40.2)", abs(lutum - 40.2) > 1.0, f"got {lutum:.2f}")


WATERBODEM_SAMPLES = {
    # sample_id: (lutum, cum16, cum32, cum63, cum250, cum2000, organische_stof,
    #             exp_lutum, exp_silt, exp_zand, exp_250_2mm, exp_63_250, exp_20_63, exp_leem, exp_md16)
    "7929642": (13.5, 24.8, 31.5, 38.4, 46.2, 49.7, 27.4,
                27.16, 50.10, 22.74, 7.04, 15.69, 27.36, 77.26, 49.90),
    "7929643": (14.9, 23.7, 55.8, 71.2, 74.8, 75.6, 8.0,
                19.71, 74.47, 5.82, 1.06, 4.76, 62.83, 94.18, 31.35),
    "7929644": (5.4, 9.9, 37.5, 50.1, 64.8, 76.1, 7.8,
                7.10, 58.73, 34.17, 14.85, 19.32, 52.83, 65.83, 13.01),
}


def test_waterbodem_pipet_format() -> None:
    """Eurofins Omegam waterbodem (pipet method): standalone Lutum row, no
    <2µm cumulative bin. Uses the certificate's real parameter names/units
    (lutumgehalte (pipetmethode), % (m/m ds)) to exercise both the new alias
    and the new UNIT_CONVERSIONS entry, not just the derivation math."""
    print("\nTest D — waterbodem pipet format (real reference samples)")
    for sample_id, vals in WATERBODEM_SAMPLES.items():
        (lutum, cum16, cum32, cum63, cum250, cum2000, os_,
         exp_lutum, exp_silt, exp_zand, exp_250_2mm, exp_63_250, exp_20_63, exp_leem, exp_md16) = vals

        extracted = [
            row("lutumgehalte (pipetmethode)", str(lutum), "% (m/m ds)", sample_id),
            row("fractie < 16 um", str(cum16), "% (m/m ds)", sample_id),
            row("fractie < 32 um", str(cum32), "% (m/m ds)", sample_id),
            row("fractie < 63 um", str(cum63), "% (m/m ds)", sample_id),
            row("fractie < 250 um", str(cum250), "% (m/m ds)", sample_id),
            row("korrelgrootte < 2000 um", str(cum2000), "% (m/m ds)", sample_id),
            row("organische stof", str(os_), "%", sample_id),
        ]
        scoring_df = matcher.match_parameters(extracted, min_confidence=0.7, diagnostic=False)
        result = scoring_df.iloc[0]

        lutum_out = result["Lutum (fractie < 2um)"]
        silt_out = result["Silt (2um < fractie < 63um)"]
        zand_out = result["Zand (63um < fractie < 2mm)"]
        f250_out = result["(250um < fractie < 2mm)"]
        f63_250_out = result["(63um < fractie < 250um)"]
        f20_63_out = result["(20 < fractie < 63um)"]
        leem_out = result["Leem (lutum+silt)"]
        md16_out = result["Minerale Delen < 16um"]
        total = lutum_out + silt_out + zand_out

        print(f"    [{sample_id}] Lutum={lutum_out:.2f} Silt={silt_out:.2f} Zand={zand_out:.2f} "
              f"sum={total:.2f} MD16={md16_out:.2f}")

        check(f"[{sample_id}] Lutum ~= {exp_lutum} (Bug 1)", abs(lutum_out - exp_lutum) < 0.3, f"got {lutum_out:.2f}")
        check(f"[{sample_id}] Silt ~= {exp_silt} (Bug 1)", abs(silt_out - exp_silt) < 0.3, f"got {silt_out:.2f}")
        check(f"[{sample_id}] Lutum + Silt + Zand ~= 100", abs(total - 100.0) < 0.3, f"got {total:.2f}")
        check(f"[{sample_id}] Zand ~= {exp_zand} (baseline unchanged)", abs(zand_out - exp_zand) < 0.3, f"got {zand_out:.2f}")
        check(f"[{sample_id}] (250<f<2mm) ~= {exp_250_2mm} (baseline unchanged)", abs(f250_out - exp_250_2mm) < 0.3, f"got {f250_out:.2f}")
        check(f"[{sample_id}] (63<f<250) ~= {exp_63_250} (baseline unchanged)", abs(f63_250_out - exp_63_250) < 0.3, f"got {f63_250_out:.2f}")
        check(f"[{sample_id}] (20<f<63) ~= {exp_20_63} (baseline unchanged)", abs(f20_63_out - exp_20_63) < 0.3, f"got {f20_63_out:.2f}")
        check(f"[{sample_id}] Leem ~= {exp_leem} (baseline unchanged)", abs(leem_out - exp_leem) < 0.3, f"got {leem_out:.2f}")
        check(f"[{sample_id}] Minerale Delen<16um ~= {exp_md16} (Bug 2)", abs(md16_out - exp_md16) < 0.3, f"got {md16_out:.2f}")


def main() -> int:
    test_a_ds_native_converts()
    test_b_md_native_unchanged()
    test_c_protected_lutum_not_overwritten()
    test_waterbodem_pipet_format()

    print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s) did not pass:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
