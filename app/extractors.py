from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import List, Tuple, Dict, Any, Optional, Set

import fitz  # PyMuPDF
import docx
from dateutil import parser as dparser

# -------------------------------
# File text extraction
# -------------------------------
def extract_text(path: str) -> str:
    # Normalize path for safety
    p = (path or "").lower()
    if p.endswith(".pdf"):
        doc = fitz.open(path)
        try:
            return "\n".join(page.get_text("text") for page in doc)
        finally:
            doc.close()
    if p.endswith(".docx"):
        d = docx.Document(path)
        return "\n".join(par.text for par in d.paragraphs)
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


# -------------------------------
# Lightweight skill extractor
# -------------------------------
def extract_skills(text: str) -> List[str]:
    tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9+#.\-]{1,30}\b", text or "")
    skills = set()
    for tok in tokens:
        if tok.isupper() or re.search(r"[+#.\-]", tok) or tok[0].isupper():
            skills.add(tok)
    return sorted(skills, key=str.casefold)


# -------------------------------
# Sections & org/institution helpers
# -------------------------------
def split_sections(text: str) -> Dict[str, List[str]]:
    lines = [unicodedata.normalize("NFKC", (ln or "")).strip() for ln in (text or "").splitlines()]
    sections: Dict[str, List[str]] = {}
    current = "misc"
    sections[current] = []
    for ln in lines:
        low = ln.lower()
        if low in [
            "education", "experience", "work experience", "professional experience",
            "projects", "skills", "employment history"
        ]:
            current = low
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(ln)
    return sections


ORG_KEYWORDS = r"(inc\.?|llc|ltd\.?|corporation|corp\.?|company|technologies|solutions|systems|labs|software|services|consulting|hospital|clinic|health|medical|bank|finance|analytics|university|college|institute|school|academy)"
ORG_LINE = re.compile(rf"(?i)\b([A-Za-z][A-Za-z0-9&., \-']*?\b{ORG_KEYWORDS}\b[ A-Za-z0-9&.,\-']*)")
INLINE_ROLE_ORG = re.compile(
    r"(?i)^(?P<role>[A-Za-z][A-Za-z0-9&., \-'/]{2,})\s+[-–@]\s+(?P<org>[A-Za-z][A-Za-z0-9&., \-']*?\b"
    + ORG_KEYWORDS + r"\b[ A-Za-z0-9&.,\-']*)"
)

def is_education_institution(s: str) -> bool:
    return bool(re.search(r"(?i)\b(university|college|institute|school|academy)\b", s or ""))


def _nearby_org_label(lines: List[str], i: int) -> Optional[str]:
    """
    Try to find an organization/institution name for the period at index i
    by checking the same line (inline 'Role - Org') or a few lines above.
    """
    line = lines[i].strip() if 0 <= i < len(lines) else ""
    m_inline = INLINE_ROLE_ORG.search(line)
    if m_inline:
        return m_inline.group("org").strip()

    # same line company-only pattern
    m_org_same = ORG_LINE.search(line)
    if m_org_same:
        return m_org_same.group(0).strip()

    # look back up to 3 lines for an org/institution anchor
    for j in range(i - 1, max(i - 4, -1), -1):
        prev = lines[j].strip()
        if not prev:
            continue
        m_org_prev = ORG_LINE.search(prev)
        if m_org_prev:
            return m_org_prev.group(0).strip()
        if is_education_institution(prev):
            return prev
    return None


# -------------------------------
# Labels / dates cleanup helpers
# -------------------------------
DATE_SPAN = re.compile(r"([A-Za-z]{3,9}\s+\d{4})\s*[-–]\s*([A-Za-z]{3,9}\s+\d{4}|Present)", re.I)

DATE_RANGE_STRIP = re.compile(
    r"(?i)\s*(?:\(?\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)\b\.?\s+\d{4}|\b\d{4}\b)\s*[-–]\s*(?:\b(?:present|\d{4})\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)\b\.?\s+\d{4})\)?\s*$"
)

COMMON_VERBS = re.compile(
    r"(?i)\b(designed|developed|built|managed|implemented|optimized|created|led|mentored|owned|delivered|integrated|modeled|loaded|configured|reviewed|deployed|orchestrated|automated)\b"
)

def _titlecase_ratio(s: str) -> float:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'.-]{1,}", s)]
    if not words:
        return 0.0
    tc = sum(1 for w in words if w[0].isupper())
    return tc / max(1, len(words))

def _clean_label_tail_dates(s: str) -> str:
    return DATE_RANGE_STRIP.sub("", s or "").strip()


# -------------------------------
# Resume location extraction (new)
# -------------------------------
US_STATE_ABBR = r"(AL|AK|AZ|AR|CA|CO|CT|DC|DE|FL|GA|HI|IA|ID|IL|IN|KS|KY|LA|MA|MD|ME|MI|MN|MO|MS|MT|NC|ND|NE|NH|NJ|NM|NV|NY|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VA|VT|WA|WI|WV)"
CITY_STATE = re.compile(r"\b([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*)\s*,\s*" + US_STATE_ABBR + r"(?:\s*\d{5})?\b")
COUNTRY_WORD = r"(USA|U\.S\.A\.|United States|Canada|UK|United Kingdom|India|Australia|Germany|France|Italy|Spain|Netherlands|Singapore|UAE|United Arab Emirates)"
CITY_COUNTRY = re.compile(r"\b([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*)\s*,\s*" + COUNTRY_WORD + r"\b", re.I)
LOC_LABEL = re.compile(r"(?i)\b(location|based in|residing in|current location)\s*[:\-]\s*([^\n,]+(?:,\s*"+US_STATE_ABBR+r")?)")
REMOTE_WORDS = re.compile(r"(?i)\b(remote|hybrid|relocation|open to relocate|willing to relocate)\b")

def _extract_resume_location(text: str) -> Optional[str]:
    """
    Heuristic: scan the top of the resume (header/contact block) for City, ST / City, Country / label lines.
    We also accept 'Remote'/'Hybrid' hints. Returns a short string or None.
    """
    if not text:
        return None

    # Focus on the first ~40 non-empty lines (header & contact)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    head = lines[:40]

    # 1) Direct label like "Location: Atlanta, GA"
    for ln in head:
        m = LOC_LABEL.search(ln)
        if m:
            return m.group(2).strip()

    # 2) City, ST (US) pattern
    for ln in head:
        m = CITY_STATE.search(ln)
        if m:
            return f"{m.group(1)}, {m.group(2)}"

    # 3) City, Country pattern
    for ln in head:
        m = CITY_COUNTRY.search(ln)
        if m:
            # m.group(2) is the country word (case-insensitive)
            country = re.sub(r"\.$", "", m.group(2), flags=re.I)
            return f"{m.group(1)}, {country}"

    # 4) Remote/Hybrid hints
    for ln in head:
        if REMOTE_WORDS.search(ln):
            # Prefer "Remote" or "Hybrid"; else "Open to Relocation"
            if re.search(r"(?i)\bremote\b", ln):
                return "Remote"
            if re.search(r"(?i)\bhybrid\b", ln):
                return "Hybrid"
            if re.search(r"(?i)\b(open to relocate|willing to relocate|relocation)\b", ln):
                return "Open to Relocation"

    return None


# -------------------------------
# Period extraction / gaps
# -------------------------------
def extract_periods(lines: List[str], mode: str = "generic") -> List[Tuple[str, datetime, datetime]]:
    periods: List[Tuple[str, datetime, datetime]] = []
    for i, line in enumerate(lines):
        m = DATE_SPAN.search(line)
        if not m:
            continue
        start_str, end_str = m.groups()
        try:
            start = dparser.parse(start_str, fuzzy=True, default=datetime(1900, 1, 1))
            end = datetime.now() if re.search(r"(?i)present", end_str) else dparser.parse(end_str, fuzzy=True, default=datetime(1900, 1, 1))

            # Swap if reversed like "2010 - 2006"
            if end != datetime.now() and start > end:
                start, end = end, start

            # Prefer nearby org/institution; fallback to previous non-empty line; else "Unknown"
            label = _nearby_org_label(lines, i)
            if not label and i > 0:
                prev = lines[i - 1].strip()
                label = prev if prev else "Unknown"
            label = _clean_label_tail_dates(unicodedata.normalize("NFKC", label or "Unknown"))

            periods.append((label, start, end))
        except Exception:
            continue
    return periods


def calculate_gaps(periods: List[Tuple[str, datetime, datetime]]) -> List[Dict[str, Any]]:
    gaps: List[Dict[str, Any]] = []
    periods = sorted(periods, key=lambda x: x[1])
    for i in range(len(periods) - 1):
        gap = (periods[i + 1][1] - periods[i][2]).days // 30
        if gap > 0:
            gaps.append({"between": f"{periods[i][0]} -> {periods[i + 1][0]}", "gap_months": gap})
    return gaps


def education_to_first_job_gap(edu: List[Tuple[str, datetime, datetime]], exp: List[Tuple[str, datetime, datetime]]) -> Optional[int]:
    if not edu or not exp:
        return None
    first_job_start = min(e[1] for e in exp)
    edu_before_jobs = [e for e in edu if e[2] <= first_job_start]
    if not edu_before_jobs:
        return None
    last_edu_end = max(e[2] for e in edu_before_jobs)
    return max(0, (first_job_start.year - last_edu_end.year) * 12 + (first_job_start.month - last_edu_end.month))


def _collect_education_institutions(lines: List[str]) -> List[str]:
    out: List[str] = []
    for ln in lines:
        if is_education_institution(ln):
            out.append(_clean_label_tail_dates(ln.strip()))
    # Dedup while preserving order and keep tidy
    seen: Set[str] = set()
    deduped = []
    for x in out:
        k = x.lower()
        if k not in seen and len(x) <= 120:
            seen.add(k)
            deduped.append(x)
    return deduped


def _collect_companies(lines: List[str]) -> List[str]:
    out: List[str] = []
    for ln in lines:
        raw = ln.strip()

        # Fast rejects: long sentences, obvious bullet content, verbs, too many commas
        if len(raw) > 120:
            continue
        if COMMON_VERBS.search(raw):
            continue
        if raw.endswith(".") or raw.count(",") > 2:
            continue

        # Strong signals: explicit org keyword or "Role - Org" pattern
        m_inline = INLINE_ROLE_ORG.search(raw)
        if m_inline:
            cand = _clean_label_tail_dates(m_inline.group("org").strip())
            if not is_education_institution(cand) and _titlecase_ratio(cand) >= 0.5:
                out.append(cand)
                continue

        m_org = ORG_LINE.search(raw)
        if m_org:
            cand = _clean_label_tail_dates(m_org.group(0).strip())
            if not is_education_institution(cand) and _titlecase_ratio(cand) >= 0.5:
                out.append(cand)

    # Dedup while preserving order
    seen: Set[str] = set()
    deduped = []
    for x in out:
        k = x.lower()
        if k not in seen:
            seen.add(k)
            deduped.append(x)

    # Keep it tidy
    return deduped[:10]


def extract_resume_data(text: str) -> Dict[str, Any]:
    """
    High-level parser: splits sections, extracts skills, education & experience periods,
    computes gaps, education-to-first-job gap, and collects institution/company names.
    """
    text = unicodedata.normalize("NFKC", text or "")
    sections = split_sections(text)
    skills = extract_skills(text)

    # Resume location (header/contact block)
    location = _extract_resume_location(text)

    edu_lines = list(sections.get("education", []))
    # Any institutions mentioned elsewhere
    edu_lines += [ln for ln in sections.get("misc", []) if is_education_institution(ln)]
    edu = extract_periods(edu_lines, mode="edu")

    exp_lines = (
        sections.get("experience", [])
        + sections.get("work experience", [])
        + sections.get("professional experience", [])
        + sections.get("employment history", [])
    )
    if not exp_lines:
        all_lines = [ln for ln in text.splitlines() if ln.strip()]
        exp_lines = [ln for ln in all_lines if ln not in edu_lines]
    exp = extract_periods(exp_lines, mode="exp")

    gaps_edu = calculate_gaps(edu)
    gaps_exp = calculate_gaps(exp)
    edu_to_exp = education_to_first_job_gap(edu, exp)

    education_institutions = _collect_education_institutions(edu_lines)
    companies = _collect_companies(exp_lines)

    return {
        "skills": skills,
        "location": location,
        "education_periods": [(label, start.date(), end.date()) for label, start, end in edu],
        "experience_periods": [(label, start.date(), end.date()) for label, start, end in exp],
        "education_gaps": gaps_edu,
        "experience_gaps": gaps_exp,
        "education_to_first_job_gap_months": edu_to_exp,
        "education_institutions": education_institutions,
        "companies": companies,
    }
