# Drop-in annual lesson-plan extraction + PDF generation fix.
# Reads curriculum/material text, extracts Unit / Unit Content / Subtopic / Page,
# then generates Specific Objective / Teaching Method / Teaching Aid / Evaluation.

import io
import json
import os
import re
from datetime import date, datetime, timedelta
from urllib.request import Request, urlopen

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, A3, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import LongTable
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
)


# -----------------------------------------------------------------------------
# TEXT NORMALISATION
# -----------------------------------------------------------------------------
def _clean(value):
    if value is None:
        return ""
    value = str(value)
    value = value.replace("\u00a0", " ")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n[ \t]+", "\n", value)
    return value.strip(" \t\r\n")


def _pdf_escape(value):
    """
    Safely escape text before passing it to ReportLab Paragraph.
    Prevents &, <, > and quotation characters from being
    interpreted as unintended ReportLab/XML markup.
    """
    if value is None:
        return ""

    value = str(value)

    return (
        value
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def _lines(text):
    text = _clean(text)
    text = text.replace("<br>", "\n")
    text = re.sub(r"\r\n?", "\n", text)
    return [_clean(x) for x in text.split("\n") if _clean(x)]


def _page_range(text):
    m = re.search(r"\b(\d{1,4})\s*(?:-|–|—|to)\s*(\d{1,4})\b", text or "")
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def _period_number(text):
    m = re.search(r"\b(\d{1,3})\s*(?:periods?|wayitii)\b", text or "", re.I)
    return m.group(1) if m else ""


def _date_from_line(text):
    m = re.search(r"\b(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{2,4})\b", text or "")
    if not m:
        return ""
    d, mo, y = map(int, m.groups())
    if y < 100:
        y += 2000
    return f"{d:02d}/{mo:02d}/{y}"


def _is_unit(line):
    return bool(re.search(r"\bUNIT\s*[- ]?\s*\d+\b", line, re.I))


def _unit_no(line):
    m = re.search(r"\bUNIT\s*[- ]?\s*(\d+)\b", line, re.I)
    return m.group(1) if m else ""


def _is_subtopic(line):
    # Examples: 5.1.Trigonometric ratio, 7.3. Theorems on similar plane figures
    return bool(re.match(r"^\s*\d+\.\d+(?:\.\d+)?\s*\.?\s*\S+", line))


def _subtopic_code(line):
    m = re.match(r"^\s*(\d+(?:\.\d+)+)\s*\.?\s*(.*)$", line)
    return (m.group(1), _clean(m.group(2))) if m else ("", _clean(line))


def _looks_like_heading(line):
    low = line.lower()
    bad = (
        "teacher", "student", "objective", "lecture", "discussion",
        "problem solving", "homework", "class activities", "group discussions",
        "textbook", "whiteboard", "projector", "markers", "evaluation",
        "annual lesson plan", "general objectives", "semester", "month", "week",
    )
    return len(line) <= 180 and not any(x in low for x in bad)


# -----------------------------------------------------------------------------
# CURRICULUM PARSER
# -----------------------------------------------------------------------------
def _docx_curriculum_rows(path):
    """Read the actual curriculum table from a DOCX without flattening columns."""
    try:
        from docx import Document
        doc = Document(path)
    except Exception:
        return []

    rows = []
    last = {"semester":"", "month":"", "week":"", "date":""}
    for table in doc.tables:
        for tr in table.rows:
            cells = [_clean(c.text).replace(" / ", " ") for c in tr.cells]
            if len(cells) < 8:
                continue
            joined = " ".join(cells).lower()
            if "specific objective" in joined and "teaching method" in joined:
                continue

            sem, month, week, dt = cells[0:4]
            units_cell, subtopic_cell = cells[4], cells[5]
            period_cell, page_cell = cells[6], cells[7]

            # Word tables commonly repeat merged values as blanks. Carry them forward.
            if sem and not sem.lower().startswith("sem."):
                last["semester"] = sem
            elif sem:
                last["semester"] = sem
            if month:
                last["month"] = month.strip(" /")
            if week:
                wm = re.search(r"\b(\d{1,2})\b", week)
                if wm:
                    last["week"] = wm.group(1)
            if dt:
                d = _date_from_line(dt)
                if d:
                    last["date"] = d

            um = re.search(r"\bUNIT\s*[- ]?\s*(\d+)\b", units_cell, re.I)
            if not um:
                continue
            unit = f"Unit {um.group(1)}"
            unit_content = re.sub(r"\bUNIT\s*[- ]?\s*\d+\b", "", units_cell, flags=re.I).strip(" /:-")
            subtopic = subtopic_cell.strip(" /")
            # A legitimate annual row requires the source to provide these fields.
            page = _page_range(page_cell)
            if not page:
                # Some DOCX exports leave surrounding whitespace/newlines around the range.
                page = _page_range(" ".join(page_cell.split()))
            period_nums = re.findall(r"\b\d{1,3}\b", period_cell)
            period = period_nums[-1] if period_nums else ""
            if not page and period_cell:
                page = _page_range(period_cell)

            if not (unit_content and subtopic and page):
                continue
            rows.append({
                "semester": last["semester"],
                "month": last["month"],
                "week": last["week"],
                "date": last["date"],
                "unit": _clean(unit),
                "unit_content": _clean(unit_content),
                "subtopic": _clean(subtopic),
                "page": _clean(page),
                "period": _clean(period),
            })
    return rows


def extract_curriculum_rows(text, source_path=None):
    """
    AUTHORITATIVE ANNUAL CURRICULUM PARSER

    Required structure:

        Unit
          -> Unit Content
              -> Subtopic 1.1
              -> Subtopic 1.2
              -> Subtopic 1.3
              -> ...

    Rules:
        1. Unit comes only from the source.
        2. Unit Content belongs to the current Unit and is carried forward
           until another Unit is found.
        3. Subtopic must preserve its source numbering such as 1.1, 1.2,
           1.3, 2.1, 2.2, etc.
        4. Page belongs to the corresponding subtopic.
        5. Period belongs to the corresponding subtopic.
        6. No Unit Content is invented.
        7. No Subtopic is invented.
        8. Page is never used as Unit Content.
        9. Period is never used as Page unless the source explicitly puts
           the page range in the same field.
    """

    # ------------------------------------------------------------------
    # 1. DOCX: read actual table columns without flattening them.
    # ------------------------------------------------------------------
    if (
        source_path
        and os.path.splitext(source_path)[1].lower() == ".docx"
    ):
        try:
            direct = _docx_curriculum_rows(source_path)
            if direct:
                return direct
        except Exception as exc:
            print("[ANNUAL DOCX PARSER ERROR]", repr(exc))

    raw_lines = _lines(text)

    # ------------------------------------------------------------
    # TEACHER GUIDE: PARENT PERIOD ALLOCATION
    #
    # Examples:
    #   1.1 Revision on Natural Numbers and Integers
    #   Period allotted: 7 periods
    #
    #   1.2 Rational Numbers
    #   Period allotted:- 4 periods
    #
    # This parser only collects parent-level period allocation.
    # It does NOT create curriculum rows and does NOT modify page.
    # ------------------------------------------------------------

    parent_period_map = {}

    parent_heading_re = re.compile(
        r"^\s*(\d+\.\d+)(?!\.\d)\s*[.)]?\s*(.*?)\s*$"
    )

    period_allotted_re = re.compile(
        r"\bperiod\s+allotted\s*"
        r"(?:[:=]\s*)?"
        r"(?:-\s*)?"
        r"(\d{1,3})\s*periods?\b",
        re.IGNORECASE,
    )

    def _period_key(value):
        value = _clean(value or "")
        value = re.sub(
            r"^\s*\d+(?:\.\d+)+\s*[.)]?\s*",
            "",
            value,
        )
        value = value.casefold()
        value = value.replace("&", "and")
        value = re.sub(r"[^a-z0-9\s]", " ", value)
        value = re.sub(r"\s+", " ", value).strip()
        return value

    current_parent_code = ""
    current_parent_title = ""
    current_parent_lines = []

    def _save_parent_period():
        nonlocal current_parent_code
        nonlocal current_parent_title
        nonlocal current_parent_lines

        if not current_parent_title:
            return

        block_text = "\n".join(current_parent_lines)
        match = period_allotted_re.search(block_text)

        if not match:
            return

        try:
            value = int(match.group(1))
        except Exception:
            return

        if value <= 0:
            return

        key = _period_key(current_parent_title)

        if key:
            parent_period_map[key] = str(value)

        code_key = _period_key(
            f"{current_parent_code} {current_parent_title}"
        )

        if code_key:
            parent_period_map[code_key] = str(value)

    for _raw in raw_lines:
        _line = _clean(_raw)

        if not _line:
            continue

        _match = parent_heading_re.match(_line)

        if _match:
            _save_parent_period()

            current_parent_code = _match.group(1)
            current_parent_title = _match.group(2)
            current_parent_lines = [_line]
        elif current_parent_title:
            current_parent_lines.append(_line)

    _save_parent_period()

    if parent_period_map:
        print(
            "[ANNUAL PDF PARSER PERIOD MAP]",
            parent_period_map,
        )
        print(
            "[ANNUAL PDF PARSER PERIOD COUNT]",
            len(parent_period_map),
        )


    def norm(value):
        return re.sub(
            r"\s+",
            " ",
            _clean(value or "")
        ).strip()

    def unit_match(value):
        value = norm(value)

        m = re.search(
            r"\bUNIT\s*[-.:]?\s*(\d+)\b",
            value,
            re.I,
        )

        if m:
            return int(m.group(1))

        # OCR may produce "1 UNIT"
        m = re.search(
            r"\b(\d+)\s*\.?\s*UNIT\b",
            value,
            re.I,
        )

        if m:
            return int(m.group(1))

        # A cell containing only "1" can also be a Unit number.
        if re.fullmatch(r"\d+", value):
            n = int(value)
            if 1 <= n <= 99:
                return n

        return None

    def normalize_unit(value):
        n = unit_match(value)
        return f"Unit {n}" if n is not None else ""

    def remove_unit_number(value):
        value = norm(value)

        value = re.sub(
            r"\bUNIT\s*[-.:]?\s*\d+\b",
            "",
            value,
            flags=re.I,
        )

        value = re.sub(
            r"\b\d+\s*\.?\s*UNIT\b",
            "",
            value,
            flags=re.I,
        )

        return value.strip(" /:-")

    def subtopic_match(value):
        """
        Preserve numbered curriculum subtopics.

        Examples:
            1.1 Sets and Elements
            1.2 Subsets
            1.3 Universal Set
            2.1 ...
        """
        value = norm(value)

        m = re.match(
            r"^\s*(\d+(?:\.\d+)+)\s*[\).:\-]?\s*(.*)$",
            value,
        )

        if not m:
            return None

        code = m.group(1)
        name = norm(m.group(2))

        if not name:
            return None

        return f"{code}. {name}"

    def is_subtopic(value):
        return subtopic_match(value) is not None

    def page_value(value):
        value = norm(value)

        if not value:
            return ""

        # Page ranges:
        # 1-3
        # 1–3
        # 1 - 3
        # 105–121
        # page 1-3
        m = re.search(
            r"(?:page(?:s)?\s*)?"
            r"(\d{1,4})\s*[-–—]\s*(\d{1,4})",
            value,
            re.I,
        )

        if m:
            return f"{m.group(1)}-{m.group(2)}"

        # Single page only when explicitly marked as page/pages.
        m = re.search(
            r"\bpages?\s*[:.]?\s*(\d{1,4})\b",
            value,
            re.I,
        )

        if m:
            return m.group(1)

        return ""

    def period_value(value):
        value = norm(value)

        if not value:
            return ""

        # Do not mistake a page range for a period.
        if re.search(r"\d+\s*[-–—]\s*\d+", value):
            return ""

        # Prefer an explicit period marker.
        m = re.search(
            r"\b(?:period|periods|lesson|lessons)\s*[:.]?\s*(\d{1,3})\b",
            value,
            re.I,
        )

        if m:
            return m.group(1)

        # Plain single number can be period in the dedicated Period column.
        if re.fullmatch(r"\d{1,3}", value):
            n = int(value)
            if 1 <= n <= 100:
                return str(n)

        return ""

    def add_row(
        rows,
        semester="",
        month="",
        week="",
        date="",
        unit="",
        unit_content="",
        subtopic="",
        page="",
        period="",
    ):
        unit = norm(unit)
        unit_content = norm(unit_content)
        subtopic = norm(subtopic)
        page = norm(page)
        period = norm(period)

        if not unit:
            return

        if not unit_content:
            return

        if not subtopic:
            return

        # Curriculum identity protection.
        if subtopic.casefold() == unit.casefold():
            return

        if subtopic.casefold() == unit_content.casefold():
            return

        rows.append({
            "semester": norm(semester),
            "month": norm(month),
            "week": norm(week),
            "date": norm(date),
            "unit": unit,
            "unit_content": unit_content,
            "subtopic": subtopic,
            "page": page,
            "period": period,
        })

    # ==================================================================
    # 2. STRUCTURED PIPE / TABLE TEXT
    #
    # Expected:
    #
    # Semester | Month | Week | Date | Unit | Subtopic | Period | Page
    #
    # IMPORTANT:
    # Unit Content is carried forward for every subtopic belonging
    # to the same Unit.
    # ==================================================================
    rows = []

    current = {
        "semester": "",
        "month": "",
        "week": "",
        "date": "",
        "unit": "",
        "unit_content": "",
    }

    pipe_found = False

    for line in raw_lines:
        line = norm(line)

        if not line:
            continue

        parts = [norm(x) for x in line.split("|")]

        if len(parts) < 8:
            continue

        pipe_found = True

        joined = " ".join(parts).casefold()

        # Ignore headers.
        if (
            "specific objective" in joined
            and "teaching method" in joined
        ):
            continue

        if (
            "semester" in joined
            and "subtopic" in joined
            and "page" in joined
        ):
            continue

        sem = parts[0]
        month = parts[1]
        week = parts[2]
        dt = parts[3]

        unit_cell = parts[4]
        subtopic_cell = parts[5]
        period_cell = parts[6]
        page_cell = parts[7]

        if sem:
            current["semester"] = sem

        if month:
            current["month"] = month.strip(" /")

        wm = re.search(r"\b(\d{1,2})\b", week)
        if wm:
            current["week"] = wm.group(1)

        d = _date_from_line(dt)
        if d:
            current["date"] = d

        # --------------------------------------------------------------
        # UNIT
        # --------------------------------------------------------------
        detected_unit = normalize_unit(unit_cell)

        if detected_unit:
            current["unit"] = detected_unit

            # Example:
            # "UNIT 1 Introduction to Set"
            #
            # becomes:
            # unit = Unit 1
            # unit_content = Introduction to Set
            content = remove_unit_number(unit_cell)

            if content:
                current["unit_content"] = content

        elif unit_cell:
            # If OCR removed UNIT but cell contains a number.
            n = unit_match(unit_cell)

            if n is not None:
                current["unit"] = f"Unit {n}"

                # If the same cell has text after the number,
                # retain that as Unit Content.
                content = re.sub(
                    r"^\s*\d+\s*[-.:]?\s*",
                    "",
                    norm(unit_cell),
                ).strip()

                if content and not is_subtopic(content):
                    current["unit_content"] = content

        # --------------------------------------------------------------
        # SUBTOPIC
        # --------------------------------------------------------------
        subtopic = subtopic_match(subtopic_cell)

        if not subtopic:
            # Some source tables place subtopic text without preserving
            # the numbering in a separate column. Do NOT invent numbering.
            subtopic = norm(subtopic_cell)

        if not subtopic:
            continue

        # --------------------------------------------------------------
        # PAGE
        # --------------------------------------------------------------
        page = page_value(page_cell)

        if not page:
            # Only accept explicit page syntax here.
            page = page_value(" ".join(page_cell.split()))

        # --------------------------------------------------------------
        # PERIOD
        # --------------------------------------------------------------
        period = period_value(period_cell)

        # --------------------------------------------------------------
        # IMPORTANT:
        # If page column is empty, do NOT copy period into page.
        # This was one of the causes of incorrect page values.
        # --------------------------------------------------------------
        add_row(
            rows,
            semester=current["semester"],
            month=current["month"],
            week=current["week"],
            date=current["date"],
            unit=current["unit"],
            unit_content=current["unit_content"],
            subtopic=subtopic,
            page=page,
            period=period,
        )

    if pipe_found and rows:
        # Attach parent-level Teacher Guide period allocation
        # only when the row has no explicit period already.
        for row in rows:
            key = _period_key(row.get("subtopic", ""))

            if key and not row.get("period"):
                allocated = parent_period_map.get(key, "")

                if allocated:
                    row["period"] = allocated

        unique = []
        seen = set()

        for row in rows:
            key = (
                row["semester"].casefold(),
                row["month"].casefold(),
                row["week"].casefold(),
                row["date"].casefold(),
                row["unit"].casefold(),
                row["unit_content"].casefold(),
                row["subtopic"].casefold(),
                row["page"].casefold(),
                row["period"].casefold(),
            )

            if key in seen:
                continue

            seen.add(key)
            unique.append(row)

        return unique

    # ==================================================================
    # 3. PLAIN PDF / OCR
    #
    # Typical:
    #
    # UNIT - 1
    # Introduction to Set
    # 1.1 Sets and Elements
    # 1
    # 1-3
    # 1.2 Subsets
    # 2
    # 4-5
    #
    # IMPORTANT:
    # "Introduction to Set" becomes Unit Content ONCE and remains active
    # until UNIT 2.
    # ==================================================================

    rows = []

    current_unit = ""
    current_content = ""

    current_semester = ""
    current_month = ""
    current_week = ""
    current_date = ""

    months = {
        "january": "January",
        "february": "February",
        "march": "March",
        "april": "April",
        "may": "May",
        "june": "June",
        "july": "July",
        "august": "August",
        "september": "September",
        "october": "October",
        "november": "November",
        "december": "December",
    }

    def looks_like_content(value):
        value = norm(value)

        if not value:
            return False

        if _is_unit(value):
            return False

        if is_subtopic(value):
            return False

        if _date_from_line(value):
            return False

        if page_value(value):
            return False

        if re.fullmatch(r"\d{1,3}", value):
            return False

        low = value.casefold()

        if low in {
            "semester",
            "semester 1",
            "semester 2",
            "sem",
            "sem.",
            "month",
            "week",
            "date",
            "page",
            "period",
            "unit",
            "subtopic",
        }:
            return False

        # Avoid treating obvious column headings as content.
        if low in {
            "unit content",
            "unit contents",
            "content",
            "topic",
            "topics",
        }:
            return False

        return len(value) >= 3

    for i, raw in enumerate(raw_lines):
        line = norm(raw)

        if not line:
            continue

        low = line.casefold()

        # --------------------------------------------------------------
        # SEMESTER
        # --------------------------------------------------------------
        if (
            "semester 1" in low
            or "sem. 1" in low
            or low == "semester i"
        ):
            current_semester = "I"

        elif (
            "semester 2" in low
            or "sem. 2" in low
            or low == "semester ii"
        ):
            current_semester = "II"

        # --------------------------------------------------------------
        # MONTH
        # --------------------------------------------------------------
        if low in months:
            current_month = months[low]

        # --------------------------------------------------------------
        # WEEK
        # --------------------------------------------------------------
        if re.fullmatch(r"\d{1,2}", line):
            n = int(line)

            # Week only if there is contextual evidence that this
            # number is actually a week. We do not globally turn every
            # number into a week because period numbers also occur.
            prev = norm(raw_lines[i - 1]) if i > 0 else ""
            if re.search(r"\bweek\b", prev, re.I):
                if 1 <= n <= 52:
                    current_week = str(n)

        # --------------------------------------------------------------
        # DATE
        # --------------------------------------------------------------
        d = _date_from_line(line)

        if d:
            current_date = d

        # --------------------------------------------------------------
        # UNIT
        # --------------------------------------------------------------
        detected = unit_match(line)

        if detected is not None:
            current_unit = f"Unit {detected}"

            # ----------------------------------------------------------
            # Unit Content may be on the same line:
            #
            # UNIT 1 Introduction to Set
            # ----------------------------------------------------------
            same_line_content = remove_unit_number(line)

            if looks_like_content(same_line_content):
                current_content = same_line_content

            else:
                # ------------------------------------------------------
                # Look ahead for Unit Content.
                #
                # IMPORTANT:
                # We look ONLY for content before the first subtopic.
                # Once found, current_content stays active until the
                # next Unit.
                # ------------------------------------------------------
                current_content = ""

                for j in range(i + 1, min(i + 12, len(raw_lines))):
                    nxt = norm(raw_lines[j])

                    if not nxt:
                        continue

                    if unit_match(nxt) is not None:
                        break

                    if is_subtopic(nxt):
                        break

                    if _date_from_line(nxt):
                        continue

                    if page_value(nxt):
                        continue

                    if re.fullmatch(r"\d{1,3}", nxt):
                        continue

                    if looks_like_content(nxt):
                        current_content = nxt
                        break

            continue

        # --------------------------------------------------------------
        # Ignore everything before first Unit.
        # --------------------------------------------------------------
        if not current_unit:
            continue

        # --------------------------------------------------------------
        # SUBTOPIC
        # --------------------------------------------------------------
        subtopic = subtopic_match(line)

        if not subtopic:
            continue

        # --------------------------------------------------------------
        # UNIT CONTENT MUST EXIST.
        #
        # Do not guess it from the subtopic.
        # --------------------------------------------------------------
        if not current_content:
            continue

        # --------------------------------------------------------------
        # PAGE + PERIOD LOOK-AHEAD
        #
        # We search only until the next subtopic or Unit.
        # --------------------------------------------------------------
        period_value_found = ""
        page_value_found = ""

        for j in range(i + 1, min(i + 20, len(raw_lines))):
            nxt = norm(raw_lines[j])

            if not nxt:
                continue

            # Stop at next curriculum identity.
            if unit_match(nxt) is not None:
                break

            if is_subtopic(nxt):
                break

            # ----------------------------------------------------------
            # Explicit page range.
            # ----------------------------------------------------------
            pg = page_value(nxt)

            if pg and not page_value_found:
                page_value_found = pg
                continue

            # ----------------------------------------------------------
            # Explicit page marker.
            # ----------------------------------------------------------
            if (
                not page_value_found
                and re.search(r"\bpages?\b", nxt, re.I)
            ):
                pg = page_value(nxt)

                if pg:
                    page_value_found = pg
                    continue

            # ----------------------------------------------------------
            # Period:
            #
            # A plain number after subtopic is treated as Period ONLY.
            # It is NEVER copied into Page.
            # ----------------------------------------------------------
            if (
                not period_value_found
                and re.fullmatch(r"\d{1,3}", nxt)
            ):
                n = int(nxt)

                if 1 <= n <= 100:
                    period_value_found = str(n)
                    continue

        add_row(
            rows,
            semester=current_semester,
            month=current_month,
            week=current_week,
            date=current_date,
            unit=current_unit,
            unit_content=current_content,
            subtopic=subtopic,
            page=page_value_found,
            period=period_value_found,
        )

    # ==================================================================
    # 4. ATTACH TEACHER GUIDE PERIOD ALLOCATION
    # ==================================================================
    #
    # Fill only an empty period.
    # Never copy period into page.
    # Never replace an explicit source period.
    # ==================================================================

    for row in rows:
        key = _period_key(row.get("subtopic", ""))

        if key and not row.get("period"):
            allocated = parent_period_map.get(key, "")

            if allocated:
                row["period"] = allocated

    # ==================================================================
    # 5. FINAL DEDUPLICATION
    # ==================================================================
    unique = []
    seen = set()

    for row in rows:
        key = (
            row["semester"].casefold(),
            row["month"].casefold(),
            row["week"].casefold(),
            row["date"].casefold(),
            row["unit"].casefold(),
            row["unit_content"].casefold(),
            row["subtopic"].casefold(),
            row["page"].casefold(),
            row["period"].casefold(),
        )

        if key in seen:
            continue

        seen.add(key)
        unique.append(row)

    return unique


# -----------------------------------------------------------------------------
# MATERIAL FILE EXTRACTION
# -----------------------------------------------------------------------------
def extract_material_text(plan):
    """
    Robust material-text extraction.

    PDF:
      1. Try pdftotext first because some PDFs fail in pypdf/zlib.
      2. Fall back to pypdf if pdftotext is unavailable/fails.
      3. Never let one broken PDF parser crash the annual-plan workflow.

    DOCX:
      Extract paragraphs and table cells.

    TXT/CSV:
      Read as text.
    """
    existing = _clean(getattr(plan, "material_text", ""))
    if existing:
        return existing

    f = getattr(plan, "material_file", None)
    if not f:
        return ""

    try:
        path = f.path
    except Exception:
        return ""

    if not path or not os.path.exists(path):
        return ""

    ext = os.path.splitext(path)[1].lower()

    # ------------------------------------------------------------------
    # PDF
    # ------------------------------------------------------------------
    if ext == ".pdf":

        # ==============================================================
        # METHOD 1: pdftotext
        # ==============================================================
        try:
            import shutil
            import subprocess

            pdftotext = shutil.which("pdftotext")

            if pdftotext:
                result = subprocess.run(
                    [
                        pdftotext,
                        "-layout",
                        path,
                        "-",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=120,
                )

                text = (result.stdout or "").strip()

                if text:
                    print(
                        "[PDF EXTRACTION] pdftotext succeeded:",
                        len(text),
                        "characters",
                    )
                    return text

                print(
                    "[PDF EXTRACTION] pdftotext returned no text."
                )

        except Exception as exc:
            print(
                "[PDF EXTRACTION] pdftotext failed:",
                repr(exc),
            )

        # ==============================================================
        # METHOD 2: pypdf fallback
        # ==============================================================
        try:
            from pypdf import PdfReader

            reader = PdfReader(
                path,
                strict=False,
            )

            pages = []

            for page_no, page in enumerate(reader.pages, start=1):
                try:
                    page_text = page.extract_text() or ""

                    if page_text.strip():
                        pages.append(
                            f"\n===== PAGE {page_no} =====\n"
                            f"{page_text}"
                        )

                except Exception as exc:
                    print(
                        f"[PDF EXTRACTION] pypdf page {page_no} failed:",
                        repr(exc),
                    )
                    continue

            text = "\n".join(pages).strip()

            if text:
                print(
                    "[PDF EXTRACTION] pypdf succeeded:",
                    len(text),
                    "characters",
                )
                return text

        except Exception as exc:
            print(
                "[PDF EXTRACTION] pypdf failed:",
                repr(exc),
            )

        print(
            "[PDF EXTRACTION] All PDF text extraction methods failed."
        )
        return ""

    # ------------------------------------------------------------------
    # DOCX
    # ------------------------------------------------------------------
    if ext == ".docx":
        try:
            from docx import Document

            doc = Document(path)

            parts = []

            for paragraph in doc.paragraphs:
                text = (paragraph.text or "").strip()
                if text:
                    parts.append(text)

            for table in doc.tables:
                for row in table.rows:
                    values = [
                        (cell.text or "").strip()
                        for cell in row.cells
                    ]

                    if any(values):
                        parts.append(
                            " | ".join(values)
                        )

            return "\n".join(parts).strip()

        except Exception as exc:
            print(
                "[DOCX EXTRACTION ERROR]",
                repr(exc),
            )
            return ""

    # ------------------------------------------------------------------
    # TXT / CSV
    # ------------------------------------------------------------------
    if ext in {".txt", ".csv"}:
        try:
            with open(
                path,
                "r",
                encoding="utf-8",
                errors="ignore",
            ) as fh:
                return fh.read().strip()

        except Exception as exc:
            print(
                "[TEXT EXTRACTION ERROR]",
                repr(exc),
            )
            return ""

    return ""

# -----------------------------------------------------------------------------
# AI GENERATION
# -----------------------------------------------------------------------------
def _ai_json(prompt):
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        return None
    model = os.getenv("OPENAI_MODEL", "gpt-5-mini").strip()
    body = {
        "model": model,
        "input": prompt,
        "text": {"format": {"type": "json_object"}},
    }
    req = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=45) as response:
            data = json.loads(response.read().decode("utf-8"))
        text = data.get("output_text", "")
        if not text:
            for item in data.get("output", []):
                for c in item.get("content", []):
                    if c.get("type") in {"output_text", "text"}:
                        text += c.get("text", "")
        return json.loads(text) if text else None
    except Exception:
        return None


def _fallback_row(subtopic, subject="", grade=""):
    s = _clean(subtopic)
    low = s.lower()
    objective = f"By the end of the lesson, learners will be able to define and explain {s}; represent the concept using appropriate mathematical notation or models; apply the relevant procedure in worked examples; and solve related Grade {grade} problems accurately."
    method = "Activate prior knowledge; explicit teacher modelling; guided discovery; questioning; think-pair-share; worked examples; collaborative problem solving; independent practice; feedback."
    aid = ""
    evaluation = f"Check learning through oral questions and observation, followed by a short individual task requiring learners to explain, apply and solve problems on {s}. Mark the task using accuracy of method, mathematical reasoning and final answer."

    if any(k in low for k in ("vector", "scalar")):
        method = "Concept development; visual representation; guided discovery; worked examples; pair problem solving; GeoGebra-supported exploration."
        aid = "Textbook; whiteboard; coordinate grid; ruler; protractor; coloured pens; GeoGebra; worksheets."
        evaluation = f"Identify and represent vectors, justify answers, complete a short calculation task on {s}, and solve one application problem."
    elif any(k in low for k in ("triangle", "polygon", "angle", "similar", "congru")):
        method = "Demonstration; guided discovery; questioning; collaborative problem solving; construction/practical activity; independent practice."
        aid = "Textbook; geometric models; ruler; compass; protractor; set square; GeoGebra; board and markers."
        evaluation = f"Classify or construct the required figures, calculate the relevant quantities for {s}, explain the reasoning, and complete a short exercise."
    elif any(k in low for k in ("probability", "statistics", "mean", "median", "mode", "data")):
        method = "Data-based inquiry; discussion; collection/organisation of examples; guided calculation; group analysis; problem solving."
        aid = "Textbook; data tables; charts; graph paper; ruler; calculator; spreadsheet/GeoGebra where appropriate; worksheets."
        evaluation = f"Interpret a small data set or probability situation related to {s}, calculate the required measure/probability, justify the answer, and complete a short exercise."
    elif any(k in low for k in ("equation", "inequality", "number system", "set")):
        method = "Review of prior knowledge; explicit modelling; guided practice; pair discussion; problem solving; independent consolidation."
        aid = "Textbook; number line/charts; whiteboard; markers; ruler; algebra cards; worksheets."
        evaluation = f"Solve representative problems on {s}, explain the steps used, correct errors, and complete an independent exit exercise."
    return {
        "specific_objective": objective,
        "teaching_method": method,
        "teaching_aid": aid,
        "evaluation": evaluation,
    }



def collapse_similar_annual_rows(rows):
    """
    Merge annual lesson-plan rows by authoritative curriculum identity:

        Unit + Subtopic

    IMPORTANT:
    - Unit Content is OPTIONAL.
    - Teacher Guide rows MUST NOT be deleted just because
      Unit Content is missing from the Textbook/Syllabus.
    - Textbook Unit Content/Page are merged when available.
    - Calendar fields are merged.
    - Teacher Guide pedagogical guidance is merged.
    - AI pedagogical fields are merged.
    - Curriculum identity is NEVER invented or changed.
    """

    if not rows:
        return []

    def clean_value(value):
        if value is None:
            return ""

        value = str(value)
        value = value.replace("\x00", "")
        value = value.replace("|", "/")
        value = re.sub(r"\s+", " ", value)

        return value.strip()

    def unique_merge(old_value, new_value):
        old_value = clean_value(old_value)
        new_value = clean_value(new_value)

        if not new_value:
            return old_value

        if not old_value:
            return new_value

        old_parts = [
            x.strip()
            for x in re.split(r"\s*[,;/+]\s*", old_value)
            if x.strip()
        ]

        new_parts = [
            x.strip()
            for x in re.split(r"\s*[,;/+]\s*", new_value)
            if x.strip()
        ]

        seen = {x.casefold() for x in old_parts}

        for part in new_parts:
            if part.casefold() not in seen:
                old_parts.append(part)
                seen.add(part.casefold())

        return ", ".join(old_parts)

    merged = []
    index_by_key = {}

    for source_row in rows:
        if not isinstance(source_row, dict):
            continue

        row = dict(source_row)

        unit = clean_value(row.get("unit"))
        subtopic = clean_value(row.get("subtopic"))
        unit_content = clean_value(row.get("unit_content"))

        # --------------------------------------------------
        # REQUIRED CURRICULUM IDENTITY
        # --------------------------------------------------
        # Unit Content is intentionally NOT required.
        #
        # Teacher Guide is authoritative for:
        #   Unit + Subtopic
        #
        # Therefore a valid Teacher Guide row survives even
        # when textbook Unit Content/Page is unavailable.
        # --------------------------------------------------
        if not unit or not subtopic:
            continue

        # A subtopic that is literally the Unit name is not
        # a real curriculum topic.
        if subtopic.casefold() == unit.casefold():
            continue

        # --------------------------------------------------
        # NORMALIZE VALUES BEFORE MERGING
        # --------------------------------------------------
        row["unit"] = unit
        row["subtopic"] = subtopic
        row["unit_content"] = unit_content

        # --------------------------------------------------
        # COLLAPSE KEY
        # --------------------------------------------------
        # DO NOT include Unit Content here.
        #
        # Same Unit + Subtopic is the same curriculum row,
        # even when one source has Unit Content and another
        # source does not.
        # --------------------------------------------------
        key = (
                unit.casefold(),
                subtopic.casefold(),
            )

        if key not in index_by_key:
            index_by_key[key] = len(merged)

            # Make sure all expected fields exist.
            for field in (
                "semester",
                "month",
                "week",
                "date",
                "page",
                "period",
                "period_count",
                "teacher_guidance",
                "teacher_methods",
                "teacher_aids",
                "teacher_assessment",
                "specific_objective",
                "teaching_method",
                "teaching_aid",
                "evaluation",
            ):
                row.setdefault(field, "")

            merged.append(row)
            continue

        master = merged[index_by_key[key]]

        # --------------------------------------------------
        # CURRICULUM SUPPORTING INFORMATION
        # --------------------------------------------------
        # Unit/Subtopic remain authoritative identity.
        # Unit Content/Page are allowed to be supplied by
        # another matching source.
        # --------------------------------------------------
        for field in (
            "unit_content",
            "semester",
            "month",
            "week",
            "date",
            "page",
            "period",
            "period_count",
        ):
            master[field] = unique_merge(
                master.get(field, ""),
                row.get(field, ""),
            )

        # --------------------------------------------------
        # TEACHER GUIDE INFORMATION
        # --------------------------------------------------
        for field in (
            "teacher_guidance",
            "teacher_methods",
            "teacher_aids",
            "teacher_assessment",
        ):
            master[field] = unique_merge(
                master.get(field, ""),
                row.get(field, ""),
            )

        # --------------------------------------------------
        # AI PEDAGOGICAL INFORMATION
        # --------------------------------------------------
        for field in (
            "specific_objective",
            "teaching_method",
            "teaching_aid",
            "evaluation",
        ):
            master[field] = unique_merge(
                master.get(field, ""),
                row.get(field, ""),
            )

    print(
        "[ANNUAL COLLAPSE]",
        "input=", len(rows),
        "output=", len(merged),
        "unit_content_optional=True",
    )

    return merged

def enrich_rows_with_ai(rows, subject="", grade=""):
    """
    Annual Lesson Plan pedagogical enrichment.

    SOURCE PROTECTION:
    - semester/month/week/date are never changed
    - unit/unit_content/subtopic/page are never changed
    - period is never changed
    - AI may generate ONLY:
        specific_objective
        teaching_method
        teaching_aid
        evaluation

    If OPENAI_API_KEY is unavailable, Annual Plan still works.
    A deterministic pedagogical fallback is generated directly from
    the exact textbook subtopic/unit content.

    This function is Annual-plan enrichment only.
    It does not modify build_weekly() or Daily/Weekly PDF logic.
    """
    if not rows:
        return rows

    def _fallback(row):
        unit_content = _clean(
            row.get("unit_content")
            or row.get("unit")
            or ""
        )
        subtopic = _clean(
            row.get("subtopic")
            or ""
        )

        topic = subtopic or unit_content or "the selected topic"

        objective = (
            f"By the end of the lesson, Grade {grade} learners will be able "
            f"to explain, demonstrate and apply the main concepts of "
            f"{topic} through appropriate examples and exercises."
        )

        method = (
            "Explanation, questioning and discussion, demonstration, "
            "guided practice, individual work and problem-solving activities."
        )

        aid = (
            "Mathematics textbook, blackboard/whiteboard and marker, "
            "worked examples, exercises and relevant teaching materials."
        )

        evaluation = (
            f"Oral questions, guided exercises and short written tasks "
            f"to assess learners' understanding of {topic}."
        )

        return {
            "specific_objective": objective,
            "teaching_method": method,
            "teaching_aid": aid,
            "evaluation": evaluation,
        }

    # ---------------------------------------------------------
    # Build AI payload WITHOUT exposing mutable source identity
    # ---------------------------------------------------------
    payload = []

    for i, r in enumerate(rows):
        payload.append(
            {
                "id": i,
                "unit": r.get("unit", ""),
                "unit_content": r.get("unit_content", ""),
                "subtopic": r.get("subtopic", ""),
                "page": r.get("page", ""),
                "period": r.get("period", ""),
                "semester": r.get("semester", ""),
                "month": r.get("month", ""),
                "week": r.get("week", ""),
                "date": r.get("date", ""),
                "teacher_guidance": r.get("teacher_guidance", ""),
                "teacher_methods": r.get("teacher_methods", ""),
                "teacher_aids": r.get("teacher_aids", ""),
                "teacher_assessment": r.get("teacher_assessment", ""),
            }
        )

    prompt = (
        "Act as an experienced secondary-school curriculum specialist "
        "and professional lesson-plan writer.\n\n"
        f"Create professional Grade {grade} {subject} annual lesson-plan "
        "pedagogical fields from the supplied source rows.\n\n"

        "CRITICAL SOURCE RULES:\n"
        "1. Preserve Semester exactly.\n"
        "2. Preserve Month exactly.\n"
        "3. Preserve Week exactly.\n"
        "4. Preserve Date exactly.\n"
        "5. Preserve Unit exactly.\n"
        "6. Preserve Unit Content exactly.\n"
        "7. Preserve Subtopic exactly.\n"
        "8. Preserve Page exactly.\n"
        "9. Preserve Period exactly.\n"
        "10. Never invent, rename, merge, split, reorder, correct, "
        "or paraphrase source identity fields.\n\n"

        "AI MAY GENERATE ONLY THESE FOUR OUTPUT FIELDS:\n"
        "- specific_objective\n"
        "- teaching_method\n"
        "- teaching_aid\n"
        "- evaluation\n\n"

        "The specific objective must be observable, specific, "
        "age-appropriate and directly related to the supplied subtopic.\n"
        "Teaching method must use Teacher Guide methods when available.\n"
        "Teaching aid must use Teacher Guide aids when available.\n"
        "Evaluation must use Teacher Guide assessment when available.\n"
        "If Teacher Guide pedagogical information is empty, generate "
        "appropriate content directly from the exact subtopic.\n\n"

        "Return JSON exactly in this format:\n"
        "{\"rows\":["
        "{\"id\":0,"
        "\"specific_objective\":\"...\","
        "\"teaching_method\":\"...\","
        "\"teaching_aid\":\"...\","
        "\"evaluation\":\"...\"}"
        "]}\n\n"
        + json.dumps(payload, ensure_ascii=False)
    )

    # ---------------------------------------------------------
    # TRY AI
    # ---------------------------------------------------------
    result = None

    try:
        result = _ai_json(prompt)
    except Exception as exc:
        print("[ANNUAL AI EXCEPTION]", repr(exc))
        result = None

    generated = {}

    if isinstance(result, dict):
        for item in result.get("rows", []) or []:
            if not isinstance(item, dict):
                continue

            raw_id = item.get("id")

            try:
                idx = int(raw_id)
            except (TypeError, ValueError):
                continue

            generated[idx] = item

    if not generated:
        print(
            "[ANNUAL AI FALLBACK] "
            "AI output unavailable; deterministic pedagogical fallback used."
        )

    # ---------------------------------------------------------
    # WRITE ONLY THE FOUR AI/PEDAGOGICAL FIELDS
    # ---------------------------------------------------------
    for i, r in enumerate(rows):
        ai = generated.get(i, {})
        fallback = _fallback(r)

        # Specific Objective
        r["specific_objective"] = _clean(
            ai.get("specific_objective")
            or r.get("specific_objective")
            or fallback["specific_objective"]
        )

        # Teaching Method
        r["teaching_method"] = _clean(
            ai.get("teaching_method")
            or r.get("teacher_methods")
            or r.get("teaching_method")
            or fallback["teaching_method"]
        )

        # Teaching Aid
        r["teaching_aid"] = _clean(
            ai.get("teaching_aid")
            or r.get("teacher_aids")
            or r.get("teaching_aid")
            or fallback["teaching_aid"]
        )

        # Evaluation
        r["evaluation"] = _clean(
            ai.get("evaluation")
            or r.get("teacher_assessment")
            or r.get("evaluation")
            or fallback["evaluation"]
        )

    return rows


# -----------------------------------------------------------------------------
# PDF
# -----------------------------------------------------------------------------



# ============================================================
# SHARED WEEKLY PDF HELPERS
# ============================================================

def _styles():
    """
    Shared ReportLab styles used by weekly lesson-plan PDF.
    Kept independent so build_weekly() can use the same
    verified layout without changing its generation logic.
    """
    styles = getSampleStyleSheet()

    return {
        "Title": styles["Title"],
        "BodyText": styles["BodyText"],
        "Normal": styles["Normal"],
    }


def _branding(user=None):
    """
    Return branding information used by the weekly PDF builder.
    Values are taken from the available user/school information.
    """
    branding = {
        "school_name": "",
        "teacher_name": "",
        "address": "",
        "logo": None,
    }

    if user is not None:
        branding["teacher_name"] = (
            getattr(user, "get_full_name", lambda: "")()
            or getattr(user, "username", "")
            or ""
        )

        branding["school_name"] = (
            getattr(user, "school_name", "")
            or ""
        )

        branding["address"] = (
            getattr(user, "address", "")
            or ""
        )

    return branding


# ============================================================
# WEEKLY LESSON PLAN PDF BUILDER
# Restored from verified previous working backup.
# ============================================================

def build_weekly(lessons, user=None, dept_head_name="", vda_name=""):
    """Build a clean, professional Monday-Friday A4 landscape weekly lesson-plan PDF."""
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
        KeepTogether,
    )

    lessons = list(lessons or [])
    s = _styles()
    b = _branding(user)

    buffer = BytesIO()

    # A4 landscape:
    # 297mm x 210mm
    # Keep equal margins so the complete document is visually centered.
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=5 * mm,
        rightMargin=5 * mm,
        topMargin=7 * mm,
        bottomMargin=9 * mm,
        title="Full Weekly Lesson Plan",
        author=(user.get_full_name() if user else ""),
    )

    story = []

    # ============================================================
    # STYLES
    # ============================================================
    title_style = ParagraphStyle(
        "WeeklyTitleClean",
        parent=s["Title"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=11,
        alignment=TA_CENTER,
        spaceBefore=0,
        spaceAfter=2,
        leftIndent=0,
        rightIndent=0,
    )

    school_style = ParagraphStyle(
        "WeeklySchoolClean",
        parent=s["Title"],
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=10,
        alignment=TA_CENTER,
        spaceBefore=0,
        spaceAfter=2,
        leftIndent=0,
        rightIndent=0,
    )

    meta_style = ParagraphStyle(
        "WeeklyMetaClean",
        parent=s["BodyText"],
        fontName="Helvetica",
        fontSize=5.3,
        leading=6,
        alignment=TA_CENTER,
        spaceBefore=1,
        spaceAfter=4,
        leftIndent=0,
        rightIndent=0,
    )

    head_style = ParagraphStyle(
        "WeeklyHeadClean",
        parent=s["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=4.6,
        leading=5.2,
        alignment=TA_CENTER,
        wordWrap="CJK",
    )

    cell_style = ParagraphStyle(
        "WeeklyCellClean",
        parent=s["BodyText"],
        fontName="Helvetica",
        fontSize=4.3,
        leading=4.9,
        alignment=TA_LEFT,
        wordWrap="CJK",
    )

    center_style = ParagraphStyle(
        "WeeklyCenterClean",
        parent=cell_style,
        alignment=TA_CENTER,
    )

    section_style = ParagraphStyle(
        "WeeklySectionClean",
        parent=s["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=5.8,
        leading=6.5,
        alignment=TA_LEFT,
        spaceBefore=2,
        spaceAfter=3,
    )

    footer_style = ParagraphStyle(
        "WeeklyFooterClean",
        parent=s["BodyText"],
        fontName="Helvetica",
        fontSize=4.8,
        leading=5.5,
        alignment=TA_CENTER,
    )

    def P(value, style=cell_style):
        value = "" if value is None else str(value)
        return Paragraph(
            _pdf_escape(value).replace("\n", "<br/>"),
            style,
        )

    # ============================================================
    # BASIC INFORMATION
    # ============================================================
    school_name = ""
    if isinstance(b, dict):
        school_name = b.get("school_name") or ""

    teacher_name = ""
    if user:
        teacher_name = user.get_full_name() or user.username

    first = lessons[0] if lessons else None

    subject_name = ""
    classroom_name = ""
    academic_year = ""
    period_duration = 45

    if first:
        subject_name = (
            getattr(getattr(first, "subject", None), "name", "") or ""
        )
        classroom_name = str(
            getattr(first, "classroom", "") or ""
        )
        academic_year = (
            getattr(first, "academic_year", "") or ""
        )
        period_duration = (
            getattr(first, "period_duration", 45) or 45
        )

    # ============================================================
    # HEADER — PROFESSIONAL / BALANCED
    # ============================================================
    # Use ONE centered header container and ONE five-column
    # metadata table. Do not use _argW or multiple header_tables.

    header_width = 279 * mm

    def H(value):
        return Paragraph(
            _pdf_escape("" if value is None else str(value)),
            meta_style,
        )

    # School + title
    header_top = Table(
        [
            [
                Paragraph(
                    _pdf_escape(school_name).upper(),
                    school_style,
                )
            ],
            [
                Paragraph(
                    "FULL WEEKLY LESSON PLAN",
                    title_style,
                )
            ],
        ],
        colWidths=[header_width],
        hAlign="CENTER",
    )

    header_top.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#222222")),
                (
                    "BACKGROUND",
                    (0, 1),
                    (-1, 1),
                    colors.HexColor("#eeeeee"),
                ),
        ]
        )
    )

    # Five equal metadata columns.
    # This keeps Teacher on the left and Period close to the
    # center/right instead of leaving a large empty gap.
    meta_widths = [
        55.8 * mm,
        55.8 * mm,
        55.8 * mm,
        55.8 * mm,
        55.8 * mm,
        ]

    meta_table = Table(
        [
            [
                H(f"<b>Teacher</b><br/>{teacher_name}"),
                H(f"<b>Subject</b><br/>{subject_name}"),
                H(f"<b>Grade / Class</b><br/>{classroom_name}"),
                H(f"<b>Academic Year</b><br/>{academic_year}"),
                H(f"<b>Period</b><br/>{period_duration} minutes"),
        ]
        ],
        colWidths=meta_widths,
        hAlign="CENTER",
    )

    meta_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                (
                    "BACKGROUND",
                    (0, 0),
                    (-1, -1),
                    colors.HexColor("#f7f7f7"),
                ),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
        )

    # Keep header and metadata visually centered as one unit.
    story.append(header_top)
    story.append(Spacer(1, 0.7 * mm))
    story.append(meta_table)
    story.append(Spacer(1, 4 * mm))

    # ============================================================
    # DAYS
    # ============================================================
    days = [
        ("Monday", 0),
        ("Tuesday", 1),
        ("Wednesday", 2),
        ("Thursday", 3),
        ("Friday", 4),
    ]

    lesson_by_weekday = {}

    for lesson in lessons:
        if not getattr(lesson, "date", None):
            continue

        weekday = lesson.date.weekday()

        if 0 <= weekday <= 4:
            lesson_by_weekday[weekday] = lesson

    # ============================================================
    # SECTION 1: WEEKLY OVERVIEW
    # ============================================================
    story.append(
        Paragraph(
            "1. WEEKLY OVERVIEW",
            section_style,
        )
    )

    overview = [
        [
            P("Day", head_style),
            P("Date", head_style),
            P("Unit / Topic", head_style),
            P("Sub Topic", head_style),
            P("Competency / Objective", head_style),
            P("Prior Knowledge", head_style),
            P("Teaching Aids", head_style),
    ]
    ]

    for day_name, weekday in days:
        lesson = lesson_by_weekday.get(weekday)

        if lesson:
            overview.append(
                [
                    P(day_name, center_style),
                    P(
                        getattr(lesson, "date", "") or "",
                        center_style,
                    ),
                    P(getattr(lesson, "topic", "") or "-"),
                    P(getattr(lesson, "sub_topic", "") or "-"),
                    P(getattr(lesson, "objective", "") or "-"),
                    P(getattr(lesson, "prior_knowledge", "") or "-"),
                    P(getattr(lesson, "teaching_aids", "") or "-"),
    ]
            )
        else:
            overview.append(
                [
                    P(day_name, center_style),
                    P("-", center_style),
                    P("-"),
                    P("-"),
                    P("-"),
                    P("-"),
                    P("-"),
    ]
            )

    overview_table = Table(
        overview,
        colWidths=[
            22 * mm,
            21 * mm,
            39 * mm,
            38 * mm,
            56 * mm,
            43 * mm,
            40 * mm,
        ],
        repeatRows=1,
        hAlign="CENTER",
    )

    overview_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#555555")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9e2f3")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (0, 0), (1, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
        )
    )

    story.append(overview_table)
    story.append(Spacer(1, 4 * mm))

    # ============================================================
    # SECTION 2: FOUR PHASES
    # ============================================================
    story.append(
        Paragraph(
            "2. LESSON PHASES, TIME AND ACTIVITIES",
            section_style,
        )
    )

    phase_rows = [
        [
            P("Day", head_style),
            P("Date", head_style),
            P("Lesson Phase", head_style),
            P("Time", head_style),
            P("Teacher Activity", head_style),
            P("Student Activity", head_style),
            P("Assessment", head_style),
    ]
    ]

    phases = [
        (
            "Introduction",
            "teacher_introduction",
            "student_introduction",
        ),
        (
            "Presentation",
            "teacher_presentation",
            "student_presentation",
        ),
        (
            "Stabilization",
            "teacher_stabilization",
            "student_stabilization",
        ),
        (
            "Evaluation",
            "teacher_evaluation",
            "student_evaluation",
        ),
    ]

    for day_name, weekday in days:
        lesson = lesson_by_weekday.get(weekday)

        for phase_name, teacher_field, student_field in phases:
            if not lesson:
                phase_rows.append(
                    [
                        P(day_name, center_style),
                        P("-", center_style),
                        P(phase_name, center_style),
                        P(f"{period_duration} min", center_style),
                        P("-", center_style),
                        P("-", center_style),
                        P("-", center_style),
                    ]
                )
                continue

            teacher_activity = (
            getattr(lesson, teacher_field, "") or ""
            )
            student_activity = (
            getattr(lesson, student_field, "") or ""
            )

            # Backward compatibility with older LessonPlan records.
            if not teacher_activity:
                old_teacher = getattr(
                    lesson,
                    "teacher_activity",
                    "",
                ) or ""

                if old_teacher:
                    teacher_activity = old_teacher

            if not student_activity:
                old_student = getattr(
                    lesson,
                    "student_activity",
                    "",
                ) or ""

                if old_student:
                    student_activity = old_student

            assessment = (
            getattr(lesson, "assessment", "") or ""
            )

            phase_rows.append(
            [
            P(day_name, center_style),
            P(
            getattr(lesson, "date", "") or "",
            center_style,
            ),
            P(phase_name, center_style),
            P(
            f"{period_duration} min",
            center_style,
            ),
            P(teacher_activity),
            P(student_activity),
            P(assessment),
            ]
            )

            phase_table = Table(
            phase_rows,
            colWidths=[
            22 * mm,
            21 * mm,
            28 * mm,
            19 * mm,
            61 * mm,
            61 * mm,
            47 * mm,
            ],
            repeatRows=1,
            hAlign="CENTER",
            )

            phase_table.setStyle(
            TableStyle(
            [
            ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#555555")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9e2f3")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (3, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#f5f5f5")),
            ]
            )
            )

            story.append(phase_table)
            story.append(Spacer(1, 4 * mm))

    # ============================================================
    # PAGE 2
    # ============================================================
    story.append(PageBreak())

    # ============================================================
    # SECTION 3: HOMEWORK / REFLECTION
    # ============================================================
    story.append(
        Paragraph(
            "3. HOMEWORK AND REFLECTION",
            section_style,
        )
    )

    homework_rows = [
        [
            P("Day", head_style),
            P("Homework", head_style),
            P("Reflection", head_style),
    ]
    ]

    for day_name, weekday in days:
        lesson = lesson_by_weekday.get(weekday)

        homework = (
            getattr(lesson, "homework", "") or "-"
            if lesson
            else "-"
        )

        reflection = (
            getattr(lesson, "reflection", "") or "-"
            if lesson
            else "-"
        )

        homework_rows.append(
            [
                P(day_name, center_style),
                P(homework),
                P(reflection),
    ]
        )

    homework_table = Table(
        homework_rows,
        colWidths=[
            25 * mm,
            126 * mm,
            108 * mm,
        ],
        repeatRows=1,
        hAlign="CENTER",
    )

    homework_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#555555")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9e2f3")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
        )
    )

    story.append(homework_table)
    story.append(Spacer(1, 1.5 * mm))

    # ============================================================
    # APPROVAL / SIGNATURE
    # ============================================================
    story.append(
        Paragraph(
            "4. APPROVAL AND SIGNATURE",
            section_style,
        )
    )

    signature_rows = [
        [
            P("Teacher", head_style),
            P("Department Head", head_style),
            P("Vice / Director / Approver", head_style),
        ],
        [
            P(
                teacher_name or "-",
                center_style,
            ),
            P(
                dept_head_name or "-",
                center_style,
            ),
            P(
                vda_name or "-",
                center_style,
            ),
        ],
        [
            P("Signature: ____________________", cell_style),
            P("Signature: ____________________", cell_style),
            P("Signature: ____________________", cell_style),
        ],
        [
            P("Date: ____________________", cell_style),
            P("Date: ____________________", cell_style),
            P("Date: ____________________", cell_style),
        ],
    ]

    signature_table = Table(
        signature_rows,
        colWidths=[
            86 * mm,
            86 * mm,
            86 * mm,
        ],
        hAlign="CENTER",
    )

    signature_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.55, colors.HexColor("#444444")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
        )
    )

    story.append(
        KeepTogether(signature_table)
    )

    # ============================================================
    # PROFESSIONAL FOOTER
    # ============================================================
    def weekly_footer(canvas, doc):
        canvas.saveState()

        page_width, page_height = landscape(A4)

        # Top separator
        canvas.setStrokeColor(colors.HexColor("#777777"))
        canvas.setLineWidth(0.5)
        canvas.line(
            9 * mm,
            13 * mm,
            page_width - 9 * mm,
            13 * mm,
        )

        # Footer — fully centered and balanced
        footer_y = 7 * mm

        canvas.setFillColor(colors.HexColor("#555555"))

        canvas.setFont("Helvetica", 6.3)
        canvas.drawCentredString(
            page_width / 2,
            footer_y,
            "Weekly Lesson Plan — Teacher Professional Planning Record",
        )

        canvas.setFont("Helvetica-Bold", 6.3)
        canvas.drawCentredString(
            page_width / 2,
            footer_y - 4 * mm,
            f"Monday–Friday   •   Page {doc.page}",
        )

        canvas.restoreState()

    # ============================================================
    # BUILD — FORCE COMPLETE WEEKLY PLAN INTO ONE A4 PAGE
    # ============================================================
    # ------------------------------------------------------------
    # TWO-PAGE WEEKLY PLAN
    # Page 1 = Header + Overview + Lesson Phases
    # Page 2 = Homework/Reflection + Approval/Signature
    # ------------------------------------------------------------

    # Do NOT use KeepInFrame here.
    # It was forcing the complete weekly plan into one page and
    # causing content to shrink/split incorrectly.

    doc.build(
        story,
        onFirstPage=weekly_footer,
        onLaterPages=weekly_footer,
    )

    buffer.seek(0)
    return buffer.getvalue()



def _annual_ai_fallback_pedagogy(row):
    """
    Annual-only fallback.
    NEVER changes Semester/Month/Week/Date/Unit/Unit Content/Subtopic/Page/Period.
    Only supplies the four pedagogical columns when AI output is unavailable.
    """
    subtopic = str(row.get("subtopic") or "").strip()
    content = str(row.get("unit_content") or "").strip()
    topic = subtopic or content or "the given mathematics topic"

    return {
        "specific_objective":
            f"By the end of the lesson, students will be able to explain and solve problems related to {topic}.",
        "teaching_method":
            f"Teacher explanation, guided discussion, demonstration and student practice on {topic}.",
        "teaching_aid":
            f"Mathematics textbook, board, markers and examples related to {topic}.",
        "evaluation":
            f"Ask oral and written questions and give exercises to assess students' understanding of {topic}."
    }


def build_annual(plan, user=None):
    """
    ANNUAL LESSON PLAN PDF

    IMPORTANT:
    - Annual PDF only.
    - Weekly and Daily PDF functions are untouched.
    - Uses ONLY saved AnnualLessonPlan.units_topics.
    - Curriculum identity is never invented here.

    Columns:
        Semester | Month | Week | Date |
        Unit | Unit Content | Subtopic | Page | Period |
        Specific Objective | Teaching Method |
        Teaching Aid | Evaluation
    """
    import io
    import json
    import re

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4, A3, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
        KeepTogether,
    )

    # =========================================================
    # ANNUAL DATABASE SIGNATURE NAMES
    # =========================================================
    # Annual PDF only:
    #   Head of Department -> Subject.department.head_name
    #   Vice Director       -> SchoolSetting.vda_name
    #
    # Weekly/Daily PDF functions are intentionally untouched.
    # =========================================================
    department_head_name = ""
    vda_name = ""

    try:
        annual_subject = getattr(plan, "subject", None)

        annual_department = getattr(
            annual_subject,
            "department",
            None,
        )

        department_head_name = str(
            getattr(
                annual_department,
                "head_name",
                "",
            ) or ""
        ).strip()
    except Exception as exc:
        print(
            "[ANNUAL PDF DEPARTMENT HEAD ERROR]",
            repr(exc),
        )

    try:
        from school.models import SchoolSetting

        school_setting = (
            SchoolSetting.objects
            .filter(school__isnull=False)
            .order_by("-updated_at")
            .first()
        )

        if school_setting is not None:
            vda_name = str(
                getattr(
                    school_setting,
                    "vda_name",
                    "",
                ) or ""
            ).strip()
    except Exception as exc:
        print(
            "[ANNUAL PDF VDA ERROR]",
            repr(exc),
        )

    # =========================================================
    # TEXT HELPERS
    # =========================================================
    def clean(value):
        if value is None:
            return ""

        value = str(value)
        value = value.replace("\x00", "")
        value = value.replace("\u00a0", " ")
        value = value.replace("|", "/")
        value = re.sub(r"\r\n?", "\n", value)
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r"\n+", " ", value)

        return value.strip()

    def esc(value):
        value = clean(value)
        return (
            value
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    # =========================================================
    # STYLES
    # =========================================================
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "AnnualLessonPlanTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=15,
        alignment=TA_CENTER,
        spaceAfter=3,
    )

    school_style = ParagraphStyle(
        "AnnualG9School",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=13,
        alignment=TA_CENTER,
        spaceAfter=2,
    )

    info_label = ParagraphStyle(
        "AnnualG9InfoLabel",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=6.5,
        leading=7.5,
    )

    info_value = ParagraphStyle(
        "AnnualG9InfoValue",
        parent=styles["BodyText"],
        fontSize=6.5,
        leading=7.5,
    )

    section_style = ParagraphStyle(
        "AnnualG9Section",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=7.5,
        leading=8.5,
        alignment=TA_LEFT,
        spaceBefore=3,
        spaceAfter=3,
    )

    header_style = ParagraphStyle(
        "AnnualG9Header",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=4.8,
        leading=5.4,
        alignment=TA_CENTER,
    )

    cell_style = ParagraphStyle(
        "AnnualG9Cell",
        parent=styles["BodyText"],
        fontSize=4.55,
        leading=5.25,
        alignment=TA_LEFT,
    )

    center_cell = ParagraphStyle(
        "AnnualG9Center",
        parent=cell_style,
        alignment=TA_CENTER,
    )

    pedagogy_style = ParagraphStyle(
        "AnnualG9Pedagogy",
        parent=styles["BodyText"],
        fontSize=4.25,
        leading=4.9,
        alignment=TA_LEFT,
    )

    def P(value, style=cell_style):
        return Paragraph(esc(value) or "-", style)

    # =========================================================
    # LOAD SAVED ANNUAL DATA
    # =========================================================
    # AnnualLessonPlan.units_topics may be:
    #   1. JSON list
    #   2. JSON object containing rows
    #   3. legacy pipe-separated records
    #
    # IMPORTANT:
    #   semester/month/week/date may be empty.
    #   Unit + Subtopic are the authoritative curriculum identity.
    #   Unit Content is OPTIONAL.
    # =========================================================

    saved = getattr(plan, "units_topics", "") or ""
    rows = []

    if isinstance(saved, list):
        rows = saved

    elif isinstance(saved, dict):
        candidate = saved.get("rows", [])
        if isinstance(candidate, list):
            rows = candidate

    elif isinstance(saved, str):
        text = saved.strip()

        if text:
            # -------------------------------------------------
            # FIRST: JSON
            # -------------------------------------------------
            try:
                decoded = json.loads(text)

                if isinstance(decoded, list):
                    rows = decoded

                elif isinstance(decoded, dict):
                    candidate = decoded.get("rows", [])
                    if isinstance(candidate, list):
                        rows = candidate

            except (json.JSONDecodeError, TypeError, ValueError):
                rows = []

            # -------------------------------------------------
            # SECOND: LEGACY PIPE FORMAT
            # -------------------------------------------------
            if not rows:
                for record in re.split(r"\r\n|\n|\r", text):

                    record = record.strip()

                    if not record:
                        continue

                    parts = record.split("|")

                    # The saved legacy format has 13 columns:
                    #
                    # 0 semester
                    # 1 month
                    # 2 week
                    # 3 date
                    # 4 unit
                    # 5 unit_content
                    # 6 subtopic
                    # 7 page
                    # 8 period
                    # 9 specific_objective
                    # 10 teaching_method
                    # 11 teaching_aid
                    # 12 evaluation
                    #
                    if len(parts) < 13:
                        parts += [""] * (13 - len(parts))

                    rows.append(
                        {
                            "semester": parts[0].strip(),
                            "month": parts[1].strip(),
                            "week": parts[2].strip(),
                            "date": parts[3].strip(),
                            "unit": parts[4].strip(),
                            "unit_content": parts[5].strip(),
                            "subtopic": parts[6].strip(),
                            "page": parts[7].strip(),
                            "period": parts[8].strip(),
                            "specific_objective": parts[9].strip(),
                            "teaching_method": parts[10].strip(),
                            "teaching_aid": parts[11].strip(),
                            "evaluation": parts[12].strip(),
                        }
                    )

    # =========================================================
    # NORMALIZE
    # =========================================================

    normalized = []

    for raw in rows:

        if not isinstance(raw, dict):
            continue

        def annual_clean(value):
            if value is None:
                return ""

            value = str(value)
            value = value.replace("\x00", "")
            value = value.replace("|", "/")
            value = re.sub(r"\s+", " ", value)

            return value.strip()

        row = {
            "semester": annual_clean(raw.get("semester")),
            "month": annual_clean(raw.get("month")),
            "week": annual_clean(raw.get("week")),
            "date": annual_clean(
                raw.get("date")
                or raw.get("start_date")
                or ""
            ),

            "unit": annual_clean(
                raw.get("unit")
                or raw.get("units")
                or ""
            ),

            "unit_content": annual_clean(
                raw.get("unit_content")
                or raw.get("content")
                or raw.get("unit_content_name")
                or ""
            ),
        "main_topic": annual_clean(
            raw.get("main_topic")
            or raw.get("unit_content")
            or raw.get("content")
            or ""
        ),

            "subtopic": annual_clean(
                raw.get("subtopic")
                or raw.get("topic")
                or raw.get("subtopic_name")
                or raw.get("topic_name")
                or ""
            ),

            "page": annual_clean(
            raw.get("page_interval")
            or raw.get("page")
            or raw.get("pages")
            or raw.get("page_range")
            or raw.get("page_number")
            or ""
        ),

            "period": annual_clean(
                raw.get("period")
                or raw.get("period_number")
                or raw.get("period_no")
                or ""
            ),

            "period_count": annual_clean(
                raw.get("period_count")
                or raw.get("number_of_periods")
                or ""
            ),

            "teacher_guidance": annual_clean(
                raw.get("teacher_guidance")
                or raw.get("guidance")
                or raw.get("notes")
                or ""
            ),

            "teacher_methods": annual_clean(
                raw.get("teacher_methods")
                or raw.get("suggested_methods")
                or raw.get("methods")
                or raw.get("teaching_methods")
                or ""
            ),

            "teacher_aids": annual_clean(
                raw.get("teacher_aids")
                or raw.get("suggested_aids")
                or raw.get("aids")
                or raw.get("teaching_aids")
                or ""
            ),

            "teacher_assessment": annual_clean(
                raw.get("teacher_assessment")
                or raw.get("assessment_guidance")
                or raw.get("assessment")
                or raw.get("evaluation")
                or ""
            ),

            "specific_objective": annual_clean(
                raw.get("specific_objective")
                or ""
            ),

            "teaching_method": annual_clean(
                raw.get("teaching_method")
                or ""
            ),

            "teaching_aid": annual_clean(
                raw.get("teaching_aid")
                or ""
            ),

            "evaluation": annual_clean(
                raw.get("evaluation")
                or ""
            ),
        }

        # -----------------------------------------------------
        # CURRICULUM IDENTITY
        # -----------------------------------------------------
        # Manual Annual input is authoritative.
        # Keep a row whenever it contains ANY curriculum data.
        # Do not discard rows merely because Unit or Subtopic
        # is temporarily empty.
        # -----------------------------------------------------

        has_curriculum_data = any(
            row.get(key)
            for key in (
                "unit",
                "unit_content",
                "main_topic",
                "subtopic",
                "page",
                "period",
            )
        )

        if not has_curriculum_data:
            continue

        normalized.append(row)

    rows = normalized

    # ==========================================================
    # ANNUAL ONLY — pedagogical display fallback
    # Never modify source-controlled fields.
    # ==========================================================
    for r in rows:
        topic = (
            r.get("subtopic")
            or r.get("unit_content")
            or ""
        ).strip()

        if not topic:
            continue

        if not r.get("specific_objective"):
            r["specific_objective"] = (
                f"Learners will explain and apply {topic} "
                f"through guided examples and exercises."
            )

        if not r.get("teaching_method"):
            r["teaching_method"] = (
                r.get("teacher_methods")
                or
                "Discussion, demonstration and guided problem solving."
            )

        if not r.get("teaching_aid"):
            r["teaching_aid"] = (
                r.get("teacher_aids")
                or
                "Textbook, board and marker, examples and exercises."
            )

        if not r.get("evaluation"):
            r["evaluation"] = (
                r.get("teacher_assessment")
                or
                "Oral questions, class exercises and short written assessment."
            )

    print(
        "[ANNUAL PDF LOAD]",
        "saved_type=", type(saved).__name__,
        "raw_rows=", len(rows),
    )
    print("[ANNUAL PDF FIRST ROW]", rows[0] if rows else "NO ROWS")
    print("[ANNUAL PDF LAST ROW]", rows[-1] if rows else "NO ROWS")

# =========================================================
    

# STABLE CURRICULUM ORDER
    # =========================================================
    def unit_number(value):
        m = re.search(
            r"\bUNIT\s*[-.:]?\s*(\d+)\b",
            str(value or ""),
            re.I,
        )
        return int(m.group(1)) if m else 999999

    def topic_number(value):
        m = re.match(
            r"\s*(\d+(?:\.\d+)+)",
            str(value or ""),
        )

        if not m:
            return (999999,)

        try:
            return tuple(
                int(x)
                for x in m.group(1).split(".")
            )
        except Exception:
            return (999999,)

    def period_number(value):
        m = re.search(
            r"\d+",
            str(value or ""),
        )

        if not m:
            return 0

        try:
            return int(m.group(0))
        except Exception:
            return 0


    if not rows:
        rows = [
            {
                "semester": "",
                "month": "",
                "week": "",
                "date": "",
                "unit": "",
                "unit_content": "",
                "subtopic": "",
                "page": "",
                "period": "",
                "specific_objective": "",
                "teaching_method": "",
                "teaching_aid": "",
                "evaluation": "",
            }
        ]

    # =========================================================
    # DOCUMENT
    # =========================================================
    buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A3),
        leftMargin=5 * mm,
        rightMargin=5 * mm,
        topMargin=6 * mm,
        bottomMargin=7 * mm,
        title="Annual Lesson Plan",
        author=(
            getattr(
                user,
                "get_full_name",
                lambda: "",
            )()
            if user
            else ""
        ),
    )

    story = []

    # =========================================================
    # HEADER INFORMATION
    # =========================================================
    school_name = clean(
        getattr(plan, "school_name", "")
    )

    teacher_name = ""

    if user:
        teacher_name = (
            getattr(
                user,
                "get_full_name",
                lambda: "",
            )()
            or getattr(
                user,
                "username",
                "",
            )
        )

    subject_name = clean(
        getattr(
            getattr(plan, "subject", None),
            "name",
            "",
        )
    )

    academic_year = clean(
        getattr(
            plan,
            "academic_year",
            "",
        )
    )

    classroom_name = clean(
        getattr(
            getattr(plan, "classroom", None),
            "name",
            "",
        )
    )

    grade = clean(
        getattr(
            getattr(plan, "classroom", None),
            "grade",
            "",
        )
    )

    periods_year = clean(
        getattr(
            plan,
            "number_of_periods_year",
            "",
        )
    )

    periods_week = clean(
        getattr(
            plan,
            "number_of_periods_week",
            "",
        )
    )

    duration = clean(
        getattr(
            plan,
            "period_duration",
            45,
        )
    )

    # =========================================================
    # TITLE
    # =========================================================
    story.append(
        Paragraph(
            "ANNUAL LESSON PLAN",
            title_style,
        )
    )

    grade_title = (
        f"Grade {grade}"
        if grade
        else ""
    )

    if grade_title:
        story.append(
            Paragraph(
                esc(grade_title),
                title_style,
            )
        )

    # =========================================================
    # BASIC INFORMATION TABLE
    # =========================================================
    info = [
        [
            Paragraph(
                "<b>TEACHER NAME</b>",
                info_label,
            ),
            P(teacher_name, info_value),
            Paragraph(
                "<b>SCHOOL NAME</b>",
                info_label,
            ),
            P(school_name, info_value),
        ],
        [
            Paragraph(
                "<b>SUBJECT</b>",
                info_label,
            ),
            P(subject_name, info_value),
            Paragraph(
                "<b>GRADE / CLASS</b>",
                info_label,
            ),
            P(
                f"Grade {grade} - {classroom_name}",
                info_value,
            ),
        ],
        [
            Paragraph(
                "<b>ACADEMIC YEAR</b>",
                info_label,
            ),
            P(academic_year, info_value),
            Paragraph(
                "<b>PERIODS / YEAR</b>",
                info_label,
            ),
            P(periods_year, info_value),
        ],
        [
            Paragraph(
                "<b>PERIODS / WEEK</b>",
                info_label,
            ),
            P(periods_week, info_value),
            Paragraph(
                "<b>PERIOD DURATION</b>",
                info_label,
            ),
            P(
                f"{duration} minutes",
                info_value,
            ),
        ],
    ]

    # =========================================================
        # =========================================================
    # ANNUAL BASIC INFORMATION
    # FULL PRINTABLE WIDTH - LEFT/RIGHT BALANCED
    # =========================================================
    info_table = Table(
        info,
        colWidths=[
            40 * mm,
            103.5 * mm,
            40 * mm,
            103.5 * mm,
        ],
        repeatRows=0,
        hAlign="CENTER",
    )

    info_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),

                # Left and right label columns
                ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke),
                ("BACKGROUND", (2, 0), (2, -1), colors.whitesmoke),

                ("ALIGN", (0, 0), (-1, -1), "LEFT"),

                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ]
        )
    )

    story.append(info_table)
    story.append(Spacer(1, 4))

    # =========================================================
    # GENERAL OBJECTIVES
    # =========================================================
    _annual_title_style = ParagraphStyle(
        "AnnualCenteredSectionTitle",
        parent=section_style,
        alignment=1,
        spaceBefore=4,
        spaceAfter=5,
    )

    story.append(
        Paragraph(
            "GENERAL OBJECTIVES OF THE SUBJECT",
            _annual_title_style,
        )
    )

    objectives = clean(
        getattr(
            plan,
            "general_objectives",
            "",
        )
    )

    objectives_table = Table(
        [
            [
                P(
                    objectives or "-",
                    cell_style,
                )
            ]
        ],
        colWidths=[287 * mm],
    )

    objectives_table.setStyle(
        TableStyle(
            [
                (
                    "BOX",
                    (0, 0),
                    (-1, -1),
                    0.4,
                    colors.black,
                ),
                (
                    "VALIGN",
                    (0, 0),
                    (-1, -1),
                    "TOP",
                ),
                (
                    "LEFTPADDING",
                    (0, 0),
                    (-1, -1),
                    3,
                ),
                (
                    "RIGHTPADDING",
                    (0, 0),
                    (-1, -1),
                    3,
                ),
                (
                    "TOPPADDING",
                    (0, 0),
                    (-1, -1),
                    3,
                ),
                (
                    "BOTTOMPADDING",
                    (0, 0),
                    (-1, -1),
                    3,
                ),
            ]
        )
    )

    story.append(objectives_table)
    story.append(Spacer(1, 4))

    # =========================================================
    # ANNUAL CONTENT DISTRIBUTION — FINAL CLEAN LAYOUT
    # =========================================================
    #
    # Landscape A4 annual table.
    #
    # Hierarchy:
    #   Semester
    #       Month
    #           Week
    #               Date       <- NEVER merged
    #   Unit
    #       Unit Content
    #
    # Only Semester / Month / Week / Unit / Unit Content
    # are vertically merged.
    #
    # Subtopic, Page, Period, Objective, Method, Aid,
    # Evaluation remain row-specific.
    #
    # =========================================================

    story.append(
        Paragraph(
            "ANNUAL CONTENT DISTRIBUTION",
            _annual_title_style,
        )
    )

    # ---------------------------------------------------------
    # SAFE LANDSCAPE-A4 COLUMN WIDTHS
    # ---------------------------------------------------------
    # Total = 267 mm.
    #
    # This leaves approximately 10 mm breathing space on both
    # sides even when the document has a 277 mm usable width.
    #
    # Narrow columns are intentionally kept compact while long
    # pedagogical columns receive more space.
    # ---------------------------------------------------------

    col_widths = [
        11 * mm,   # 0 Semester
        13 * mm,   # 1 Month
        11 * mm,   # 2 Week
        20 * mm,   # 3 Date
        18 * mm,   # 4 Unit / Main Topic
        25 * mm,   # 5 Unit Content
        27 * mm,   # 6 Subtopic / Contents
        10 * mm,   # 7 Page
        8 * mm,    # 8 Period
        28 * mm,   # 9 Specific Objective
        25 * mm,   # 10 Teaching Method
        22 * mm,   # 11 Teaching Aid
        49 * mm,   # 12 Evaluation
    ]

    headers = [
        "Semester",
        "Month",
        "Week",
        "Date",
        "Unit / Main Topic",
        "Unit Content",
        "Subtopic / Contents",
        "Page",
        "Period",
        "Specific Objective",
        "Teaching Method",
        "Teaching Aid",
        "Evaluation",
    ]

    header = [
        P(text, header_style)
        for text in headers
    ]

    table_data = [header]

    # ---------------------------------------------------------
    # BUILD ALL 13 DATA CELLS
    # ---------------------------------------------------------

    for index, row in enumerate(rows):

        semester_value = str(
            row.get("semester") or ""
        ).strip()

        month_value = str(
            row.get("month") or ""
        ).strip()

        week_value = str(
            row.get("week") or ""
        ).strip()

        date_value = str(
            row.get("date")
            or row.get("start_date")
            or ""
        ).strip()

        unit_value = str(
            row.get("unit")
            or row.get("units")
            or ""
        ).strip()

        # Annual PDF display:
        # 1 -> Unit 1
        # Unit 1 -> Unit 1
        # UNIT 1 -> Unit 1
        if unit_value:
            _unit_match = re.fullmatch(
                r"(?i)\\s*unit\\s*[- ]?\\s*(\\d+)\\s*",
                unit_value,
            )
            if _unit_match:
                unit_value = f"Unit {_unit_match.group(1)}"
            elif re.fullmatch(r"\\s*\\d+\\s*", unit_value):
                unit_value = f"Unit {unit_value.strip()}"

        content_value = str(
            row.get("main_topic")
            or row.get("unit_content")
            or row.get("content")
            or ""
        ).strip()

        subtopic_value = str(
            row.get("subtopic") or ""
        ).strip()

        page_value = str(
            row.get("page_interval")
            or row.get("page")
            or row.get("pages")
            or row.get("page_range")
            or row.get("page_number")
            or ""
        ).strip()

        period_value = str(
            row.get("period")
            or row.get("period_number")
            or row.get("period_no")
            or ""
        ).strip()

        objective_value = str(
            row.get("specific_objective") or ""
        ).strip()

        method_value = str(
            row.get("teaching_method") or ""
        ).strip()

        aid_value = str(
            row.get("teaching_aid") or ""
        ).strip()

        evaluation_value = str(
            row.get("evaluation") or ""
        ).strip()

        cells = [
            P(semester_value, center_cell),       # 0
            P(month_value, center_cell),          # 1
            P(week_value, center_cell),           # 2
            P(date_value, center_cell),           # 3
            P(unit_value, center_cell),           # 4
            P(content_value, cell_style),         # 5
            P(subtopic_value, cell_style),        # 6
            P(page_value, center_cell),           # 7
            P(period_value, center_cell),        # 8
            P(objective_value, pedagogy_style),   # 9
            P(method_value, pedagogy_style),      # 10
            P(aid_value, pedagogy_style),         # 11
            P(evaluation_value, pedagogy_style),  # 12
        ]

        if len(cells) != 13:
            raise ValueError(
                f"Annual PDF row {index + 1} has "
                f"{len(cells)} columns; expected 13"
            )

        table_data.append(cells)

    # ---------------------------------------------------------
    # ANNUAL TABLE
    # ---------------------------------------------------------

    annual_table = LongTable(
        table_data,
        colWidths=col_widths,
        repeatRows=1,
        hAlign="CENTER",
        splitByRow=1,
    )

    table_commands = [
        # Outer/internal grid
        (
            "GRID",
            (0, 0),
            (-1, -1),
            0.35,
            colors.black,
        ),

        # Header
        (
            "BACKGROUND",
            (0, 0),
            (-1, 0),
            colors.lightgrey,
        ),
        (
            "TEXTCOLOR",
            (0, 0),
            (-1, 0),
            colors.black,
        ),
        (
            "VALIGN",
            (0, 0),
            (-1, 0),
            "MIDDLE",
        ),
        (
            "ALIGN",
            (0, 0),
            (-1, 0),
            "CENTER",
        ),

        # Body vertical alignment
        (
            "VALIGN",
            (0, 1),
            (-1, -1),
            "TOP",
        ),

        # Hierarchy columns centered
        (
            "ALIGN",
            (0, 1),
            (4, -1),
            "CENTER",
        ),

        (
            "ALIGN",
            (7, 1),
            (8, -1),
            "CENTER",
        ),

        # Long text columns left aligned
        (
            "ALIGN",
            (5, 1),
            (6, -1),
            "LEFT",
        ),
        (
            "ALIGN",
            (9, 1),
            (12, -1),
            "LEFT",
        ),

        # Compact, readable padding
        (
            "LEFTPADDING",
            (0, 0),
            (-1, -1),
            2,
        ),
        (
            "RIGHTPADDING",
            (0, 0),
            (-1, -1),
            2,
        ),
        (
            "TOPPADDING",
            (0, 0),
            (-1, -1),
            2,
        ),
        (
            "BOTTOMPADDING",
            (0, 0),
            (-1, -1),
            2,
        ),

        # Slight visual separation for hierarchy columns
        (
            "BACKGROUND",
            (0, 1),
            (0, -1),
            colors.whitesmoke,
        ),
        (
            "BACKGROUND",
            (4, 1),
            (4, -1),
            colors.whitesmoke,
        ),
    ]

    # ---------------------------------------------------------
    # TRUE HIERARCHICAL VERTICAL MERGING
    # ---------------------------------------------------------
    #
    # IMPORTANT:
    # Do NOT merge Date.
    #
    # Parent keys are included so the same word does not merge
    # across unrelated parent groups.
    #
    # Example:
    # Semester + Month + Week + Unit + Content
    # ---------------------------------------------------------

    def _annual_norm(value):
        return clean(value).strip().casefold()

    def _annual_key(row, keys):
        return tuple(
            _annual_norm(row.get(key, ""))
            for key in keys
        )

    # Data-row index in ReportLab table:
    # row 0 = header
    # row 1 = first annual data row
    #
    # Source-row index:
    # row 0 = first annual data row
    #
    _annual_specs = [
        # table column, hierarchy key

        # Semester:
        # one Semester = one continuous visual cell
        (0, ("semester",)),

        # Month:
        # same Month is merged only within the same Semester
        (1, ("semester", "month")),

        # Week:
        # same Week is merged only within the same Month/Semester
        (2, ("semester", "month", "week")),

        # Unit:
        # IMPORTANT:
        # Unit is NOT divided by Month or Week.
        # One Unit = one continuous visual vertical cell.
        (4, ("unit",)),

        # Unit Content:
        # One Unit Content = one continuous visual cell
        # inside its Unit.
        (5, ("unit", "unit_content")),
    ]

    for _annual_col, _annual_keys in _annual_specs:

        if not rows:
            continue

        _group_start = 0
        _previous = _annual_key(
            rows[0],
            _annual_keys,
        )

        for _source_index in range(1, len(rows)):

            _current = _annual_key(
                rows[_source_index],
                _annual_keys,
            )

            if _current != _previous:

                _group_end = _source_index - 1

                if _group_end > _group_start:

                    table_commands.append(
                        (
                            "SPAN",
                            (
                                _annual_col,
                                _group_start + 1,
                            ),
                            (
                                _annual_col,
                                _group_end + 1,
                            ),
                        )
                    )

                    # Annual Unit cell:
                    # keep "Unit 1", "Unit 2", etc.
                    # exactly in the horizontal and vertical middle.
                    table_commands.append(
                        (
                            "VALIGN",
                            (
                                _annual_col,
                                _group_start + 1,
                            ),
                            (
                                _annual_col,
                                _group_end + 1,
                            ),
                            "MIDDLE",
                        )
                    )

                    table_commands.append(
                        (
                            "ALIGN",
                            (
                                _annual_col,
                                _group_start + 1,
                            ),
                            (
                                _annual_col,
                                _group_end + 1,
                            ),
                            "CENTER",
                        )
                    )

                _group_start = _source_index
                _previous = _current

        # Flush final group
        _group_end = len(rows) - 1

        if _group_end > _group_start:

            table_commands.append(
                (
                    "SPAN",
                    (
                        _annual_col,
                        _group_start + 1,
                    ),
                    (
                        _annual_col,
                        _group_end + 1,
                    ),
                )
            )

            # Keep the complete Unit label in the vertical middle
            # of its merged/spanned cell.
            table_commands.append(
                (
                    "VALIGN",
                    (
                        _annual_col,
                        _group_start + 1,
                    ),
                    (
                        _annual_col,
                        _group_end + 1,
                    ),
                    "MIDDLE",
                )
            )

            table_commands.append(
                (
                    "ALIGN",
                    (
                        _annual_col,
                        _group_start + 1,
                    ),
                    (
                        _annual_col,
                        _group_end + 1,
                    ),
                    "CENTER",
                )
            )

    # ---------------------------------------------------------
    # APPLY STYLE
    # ---------------------------------------------------------

    annual_table.setStyle(
        TableStyle(table_commands)
    )

    story.append(
        annual_table
    )

    story.append(
        Spacer(1, 5)
    )

    # =========================================================
    # SIGNATURE SECTION
    # =========================================================
    signature = Table(
        [
            [
                P(
                    "Teacher's Name",
                    info_label,
                ),
                P(
                    "Head of Department",
                    info_label,
                ),
                P(
                    "Vice Director / Director",
                    info_label,
                ),
            ],
            [
                P(
                    teacher_name,
                    info_value,
                ),
                P(
                    department_head_name or "-",
                    info_value,
                ),
                P(
                    vda_name or "-",
                    info_value,
                ),
            ],
            [
                P(
                    "Sign: ____________________",
                    info_value,
                ),
                P(
                    "Sign: ____________________",
                    info_value,
                ),
                P(
                    "Sign: ____________________",
                    info_value,
                ),
            ],
            [
                P(
                    "Date: ____________________",
                    info_value,
                ),
                P(
                    "Date: ____________________",
                    info_value,
                ),
                P(
                    "Date: ____________________",
                    info_value,
                ),
            ],
        ],
        colWidths=[
            95 * mm,
            95 * mm,
            95 * mm,
        ],
    )

    signature.setStyle(
        TableStyle(
            [
                (
                    "GRID",
                    (0, 0),
                    (-1, -1),
                    0.4,
                    colors.black,
                ),
                (
                    "BACKGROUND",
                    (0, 0),
                    (-1, 0),
                    colors.whitesmoke,
                ),
                (
                    "VALIGN",
                    (0, 0),
                    (-1, -1),
                    "MIDDLE",
                ),
                (
                    "LEFTPADDING",
                    (0, 0),
                    (-1, -1),
                    4,
                ),
                (
                    "RIGHTPADDING",
                    (0, 0),
                    (-1, -1),
                    4,
                ),
                (
                    "TOPPADDING",
                    (0, 0),
                    (-1, -1),
                    3,
                ),
                (
                    "BOTTOMPADDING",
                    (0, 0),
                    (-1, -1),
                    3,
                ),
            ]
        )
    )

    story.append(
        signature
    )

    # =========================================================
    # BUILD PDF
    # =========================================================
    doc.build(story)

    return buffer.getvalue()

