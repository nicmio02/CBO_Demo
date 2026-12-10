"""The own-norms Excel template: every scored criterion with its standard limits,
and two columns for the user's own limits.

An empty own-limit cell means the standard limit; "geen" (or "none") means no
limit on that side. The own-limit columns are always empty on download, even
when the account has own norms, so that a download never shows values that look
like defaults. An upload replaces all own norms, so anything left empty goes back
to the standard. The file name is never read, only the workbook.
"""
from __future__ import annotations

import io
import math

from backend.app.models import NormOverrideIn
from backend.app.services.norms import default_limits
from pipeline.manual_input import TemplateError, check_unpacked_size
from pipeline.matcher import TARGET_UNITS

SHEET_NAME = "Normen"
HELP_SHEET_NAME = "Uitleg - Explanation"
HEADERS = ("Toepassing", "Parameter", "Eenheid", "Basis", "Standaard min", "Standaard max", "Eigen min", "Eigen max")
OWN_MIN_COLUMN = 7
OWN_MAX_COLUMN = 8
NO_LIMIT_WORDS = {"geen", "none"}
NO_LIMIT_TEXT = "geen"
DOWNLOAD_NAME = "CBC-eigen-normen.xlsx"
# Each section starts with its heading, shown in bold.
HELP_SECTIONS = (
    (
        "Eigen normen voor de CBC Tool (Nederlands)",
        "Vul op het tabblad 'Normen' alleen de gele kolommen 'Eigen min' en 'Eigen max' in, "
        "en alleen voor de criteria die u wilt aanpassen.",
        "Een lege cel betekent: de standaardnorm uit de kolommen 'Standaard min' en 'Standaard max'. "
        "Daarom is de template bij het downloaden leeg.",
        "Typ 'geen' voor helemaal geen grens aan die kant. Een criterium moet minstens één grens houden.",
        "Getallen mogen een komma of een punt hebben (1,5 of 1.5) en zijn 0 of meer.",
        "Let op: het bestand vervangt al uw eigen normen. Vul dus ook de eigen normen in die u wilt houden; "
        "wat leeg blijft, gaat terug naar de standaard.",
        "Uw eigen normen gelden voor al uw analyses tot u ze terugzet. De standaardnormen veranderen niet.",
        "U mag het bestand elke naam geven.",
    ),
    (
        "Own norms for the CBC Tool (English)",
        "On the 'Normen' sheet, fill in only the yellow columns 'Eigen min' (own minimum) and "
        "'Eigen max' (own maximum), and only for the criteria you want to change.",
        "An empty cell means the default norm from the columns 'Standaard min' and 'Standaard max'. "
        "That is why the template is empty when you download it.",
        "Type 'geen' (or 'none') for no limit at all on that side. A criterion must keep at least one limit.",
        "Numbers may use a comma or a point (1,5 or 1.5) and must be 0 or more.",
        "Note: the file replaces all your own norms. Also fill in the own norms you want to keep; "
        "anything left empty goes back to the default.",
        "Your own norms apply to all your analyses until you reset them. The default norms do not change.",
        "The file may have any name.",
        "The column names are in Dutch: Toepassing = application, Eenheid = unit, "
        "Basis = basis, Standaard = default, Eigen = own.",
    ),
)
OWN_COLUMN_NOTE = (
    "Leeg = standaardnorm, 'geen' = geen grens.\n"
    "Empty = default norm, 'geen' = no limit."
)


def _ordered_rules(rules: list[dict]) -> list[dict]:
    """Rules grouped by application, in the order the applications first appear."""
    order: dict[str, int] = {}
    for rule in rules:
        order.setdefault(rule["TargetName"], len(order))
    return sorted(rules, key=lambda rule: order[rule["TargetName"]])


def _shown(limit: float | None) -> object:
    return NO_LIMIT_TEXT if limit is None else limit


def write_norm_template(rules: list[dict]) -> bytes:
    """The template with every criterion and empty own-limit columns."""
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill, Protection

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    input_fill = PatternFill("solid", fgColor="FFFBEA")
    unlocked = Protection(locked=False)
    for column, header in enumerate(HEADERS, start=1):
        ws.cell(1, column, header).font = Font(bold=True)
    for column in (OWN_MIN_COLUMN, OWN_MAX_COLUMN):
        ws.cell(1, column).comment = Comment(OWN_COLUMN_NOTE, "CBC Tool", width=260, height=60)

    for row, rule in enumerate(_ordered_rules(rules), start=2):
        target, parameter = rule["TargetName"], rule["EigName"]
        default_min, default_max = default_limits(rule)
        ws.cell(row, 1, target)
        ws.cell(row, 2, parameter)
        ws.cell(row, 3, rule.get("Unit") or TARGET_UNITS.get(parameter) or "")
        ws.cell(row, 4, rule.get("Basis") or "")
        ws.cell(row, 5, _shown(default_min))
        ws.cell(row, 6, _shown(default_max))
        for column in (OWN_MIN_COLUMN, OWN_MAX_COLUMN):
            cell = ws.cell(row, column)
            cell.fill = input_fill
            cell.protection = unlocked
            cell.alignment = Alignment(horizontal="right")

    for letter, width in zip("ABCDEFGH", (26, 40, 10, 8, 14, 14, 12, 12)):
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "C2"
    # Without a password: it stops accidental edits to the names, not a determined user.
    ws.protection.sheet = True
    ws.protection.formatColumns = False
    ws.auto_filter.ref = f"A1:H{ws.max_row}"
    ws.protection.autoFilter = False

    # The explanation is the first tab and opens first, so it is read before filling in.
    help_ws = wb.create_sheet(HELP_SHEET_NAME, 0)
    help_ws.column_dimensions["A"].width = 110
    row = 1
    for heading, *lines in HELP_SECTIONS:
        help_ws.cell(row, 1, heading).font = Font(bold=True, size=12)
        for row, line in enumerate(lines, start=row + 1):
            help_ws.cell(row, 1, line).alignment = Alignment(wrap_text=True, vertical="top")
        row += 2
    wb.active = 0
    help_ws.sheet_view.tabSelected = True
    # Otherwise Excel opens with both tabs selected as a group, and typing goes into both.
    ws.sheet_view.tabSelected = False

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


_EMPTY = object()


def _own_limit(raw: object) -> object:
    """A cell as a limit: _EMPTY for the standard, None for no limit, or a number.

    Raises ValueError for anything else.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return _EMPTY
    if isinstance(raw, bool):
        raise ValueError
    if isinstance(raw, (int, float)):
        number = float(raw)
    else:
        text = str(raw).strip()
        if text.lower() in NO_LIMIT_WORDS:
            return None
        number = float(text.replace(",", "."))
    if not math.isfinite(number) or number < 0:
        raise ValueError
    return number


def read_norm_template(content: bytes, rules: list[dict]) -> list[NormOverrideIn]:
    """The own norms in a filled-in template; every problem is named by row."""
    from openpyxl import load_workbook

    check_unpacked_size(content)
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:
        raise TemplateError([f"Het bestand is geen leesbaar Excel-bestand ({type(exc).__name__})."]) from exc
    if SHEET_NAME not in wb.sheetnames:
        raise TemplateError([f"Het werkblad '{SHEET_NAME}' ontbreekt; gebruik de normen-template van de site."])
    rows = wb[SHEET_NAME].iter_rows(values_only=True)
    header = next(rows, ())
    if tuple(header[:len(HEADERS)]) != HEADERS:
        raise TemplateError(["De kolommen kloppen niet; gebruik de normen-template van de site."])

    by_key = {(rule["TargetName"], rule["EigName"]): rule for rule in rules}
    seen: set = set()
    overrides: list[NormOverrideIn] = []
    problems: list[str] = []
    for number, row in enumerate(rows, start=2):
        row = tuple(row) + (None,) * (len(HEADERS) - len(row))
        target, parameter = (str(cell).strip() if cell is not None else "" for cell in row[:2])
        raw_min, raw_max = row[OWN_MIN_COLUMN - 1], row[OWN_MAX_COLUMN - 1]
        if not target and not parameter:
            continue
        key = (target, parameter)
        rule = by_key.get(key)
        if rule is None:
            problems.append(f"Rij {number}: onbekend criterium '{target} / {parameter}'.")
            continue
        if key in seen:
            problems.append(f"Rij {number}: '{target} / {parameter}' staat er twee keer in.")
            continue
        seen.add(key)

        limits = []
        for raw, label in ((raw_min, "Eigen min"), (raw_max, "Eigen max")):
            try:
                limits.append(_own_limit(raw))
            except ValueError:
                problems.append(f"Rij {number}, {label}: '{raw}' is geen getal van 0 of meer, en ook niet 'geen'.")
                limits.append(_EMPTY)
        if all(limit is _EMPTY for limit in limits):
            continue
        default_min, default_max = default_limits(rule)
        low = default_min if limits[0] is _EMPTY else limits[0]
        high = default_max if limits[1] is _EMPTY else limits[1]
        if (low, high) == (default_min, default_max):
            continue
        if low is None and high is None:
            problems.append(f"Rij {number}: '{target} / {parameter}' moet minstens één grens houden.")
        elif low is not None and high is not None and low > high:
            problems.append(f"Rij {number}: het minimum is groter dan het maximum ({target} / {parameter}).")
        else:
            overrides.append(NormOverrideIn(target=target, parameter=parameter, min=low, max=high))
    if problems:
        raise TemplateError(problems)
    return overrides
