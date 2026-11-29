from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
import re
import unicodedata


MONTHS_ES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date
    label: str


def resolve_date_range(text: str, today: date | None = None) -> DateRange:
    today = today or date.today()
    normalized = normalize_text(text)

    iso_range = _find_iso_date_range(normalized)
    if iso_range:
        return iso_range

    explicit = _find_iso_date(normalized)
    if explicit:
        return DateRange(explicit, explicit, str(explicit))

    spanish_day_range = _find_spanish_day_range(normalized, today)
    if spanish_day_range:
        return spanish_day_range

    rolling_days = re.search(r"\bultim(?:o|os|a|as)\s+(\d{1,3})\s+dias?\b", normalized)
    if rolling_days:
        days = max(1, min(int(rolling_days.group(1)), 365))
        start = today - timedelta(days=days - 1)
        return DateRange(start, today, f"ultimos {days} dias")

    rolling_weeks = re.search(r"\bultim(?:o|os|a|as)\s+(\d{1,2})\s+semanas?\b", normalized)
    if rolling_weeks:
        weeks = max(1, min(int(rolling_weeks.group(1)), 52))
        start = today - timedelta(days=weeks * 7 - 1)
        return DateRange(start, today, f"ultimas {weeks} semanas")

    if "fin de semana pasado" in normalized or "ultimo fin de semana" in normalized:
        days_since_sunday = (today.weekday() + 1) % 7
        last_sunday = today - timedelta(days=days_since_sunday or 7)
        last_saturday = last_sunday - timedelta(days=1)
        return DateRange(last_saturday, last_sunday, "fin de semana pasado")

    if "semana pasada" in normalized or "semana anterior" in normalized:
        this_monday = today - timedelta(days=today.weekday())
        start = this_monday - timedelta(days=7)
        end = this_monday - timedelta(days=1)
        return DateRange(start, end, "semana pasada")

    if "esta semana" in normalized or "semana actual" in normalized:
        this_monday = today - timedelta(days=today.weekday())
        return DateRange(this_monday, today, "semana actual")

    if "anteayer" in normalized or "antier" in normalized:
        day = today - timedelta(days=2)
        return DateRange(day, day, "anteayer")

    if "ayer" in normalized:
        day = today - timedelta(days=1)
        return DateRange(day, day, "ayer")

    if "quincena pasada" in normalized or "quincena anterior" in normalized:
        if today.day <= 15:
            prev_month_end = today.replace(day=1) - timedelta(days=1)
            start = prev_month_end.replace(day=16)
            return DateRange(start, prev_month_end, "quincena pasada")
        return DateRange(today.replace(day=1), today.replace(day=15), "quincena pasada")

    if "primera quincena" in normalized:
        end_day = min(today.day, 15) if today.month == today.month else 15
        return DateRange(today.replace(day=1), today.replace(day=end_day), "primera quincena")

    if "segunda quincena" in normalized or "quincena actual" in normalized or "esta quincena" in normalized:
        if today.day >= 16:
            return DateRange(today.replace(day=16), today, "quincena actual")
        return DateRange(today.replace(day=1), today, "quincena actual")

    if "mes pasado" in normalized or "mes anterior" in normalized:
        first_this_month = today.replace(day=1)
        last_prev_month = first_this_month - timedelta(days=1)
        first_prev_month = last_prev_month.replace(day=1)
        return DateRange(first_prev_month, last_prev_month, "mes pasado")

    named_month = _find_named_month(normalized, today)
    if named_month:
        return named_month

    if "mes" in normalized:
        return DateRange(today.replace(day=1), today, "mes actual")

    if "ano pasado" in normalized or "ano anterior" in normalized:
        prev_year = today.year - 1
        return DateRange(date(prev_year, 1, 1), date(prev_year, 12, 31), f"ano {prev_year}")

    if "ano" in normalized or "year" in normalized:
        return DateRange(date(today.year, 1, 1), today, "ano actual")

    return DateRange(today, today, "hoy")


def _find_iso_date_range(text: str) -> DateRange | None:
    match = re.search(
        r"(\d{4}-\d{2}-\d{2})\s*(?:a|al|hasta|-|y)\s*(\d{4}-\d{2}-\d{2})",
        text,
    )
    if not match:
        return None
    try:
        d1 = date.fromisoformat(match.group(1))
        d2 = date.fromisoformat(match.group(2))
        start, end = (d1, d2) if d1 <= d2 else (d2, d1)
        return DateRange(start, end, f"{start} a {end}")
    except ValueError:
        return None


def _find_iso_date(text: str) -> date | None:
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _find_spanish_day_range(text: str, today: date) -> DateRange | None:
    match = re.search(
        r"\bdel?\s+(\d{1,2})\s+al\s+(\d{1,2})(?:\s+de\s+([a-z]+))?(?:\s+de?\s*(\d{4}))?\b",
        text,
    )
    if not match:
        return None
    day1 = int(match.group(1))
    day2 = int(match.group(2))
    month_name = match.group(3)
    year_str = match.group(4)

    year = int(year_str) if year_str else today.year
    month = MONTHS_ES.get(month_name, today.month) if month_name else today.month
    max_day = calendar.monthrange(year, month)[1]
    d1 = max(1, min(day1, max_day))
    d2 = max(1, min(day2, max_day))
    start = date(year, month, min(d1, d2))
    end = date(year, month, max(d1, d2))
    return DateRange(start, end, f"del {start} al {end}")


def _find_named_month(text: str, today: date) -> DateRange | None:
    for month_name, month_num in MONTHS_ES.items():
        match = re.search(rf"\b{month_name}(?:\s+(?:de\s+)?(\d{{4}}))?\b", text)
        if not match:
            continue
        year = int(match.group(1)) if match.group(1) else today.year
        start = date(year, month_num, 1)
        if year == today.year and month_num == today.month:
            end = today
        else:
            last_day = calendar.monthrange(year, month_num)[1]
            end = date(year, month_num, last_day)
        label = f"{month_name} {year}" if match.group(1) else month_name
        return DateRange(start, end, label)
    return None


def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    without_accents = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return without_accents.lower().strip()
