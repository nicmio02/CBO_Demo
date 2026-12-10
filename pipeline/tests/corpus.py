"""Synthetic PDF corpus used by pipeline regression and baseline checks."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

CORPUS: list[tuple[str, str]] = [
    ("sample_data/pdfs/WBO_NorthHarbor_Analytico.pdf", "analytico_new"),
    ("sample_data/pdfs/BW_NorthHarbor_BW02_Agro.pdf",   "bemestingswijzer"),
    ("sample_data/pdfs/BW_NorthHarbor_BW04_Agro.pdf",   "bemestingswijzer"),
    ("sample_data/pdfs/WBO_WestCanal_AQUON.pdf",       "aquon"),
]
