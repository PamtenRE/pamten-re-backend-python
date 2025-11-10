# matcher.py
# Algorithmic-only skill matching (no predefined synonyms/stopwords).
# Signals used:
#  1) Normalized containment equality/substring
#  2) Regex word-boundary hits in the normalized resume text
#  3) Fuzzy n-gram similarity (difflib), tunable thresholds
#
# Exports:
#   - match_resume_to_jds(resume_path, resume_name, jd_cache)

from __future__ import annotations

import re
import difflib
from typing import Dict, List, Tuple, Set, Any

import torch
from sentence_transformers import SentenceTransformer, util

from app.extractors import (
    extract_text,
    extract_resume_data,
)

# -------------------------------
# Lazy model loader
# -------------------------------
_SBER_MODEL: SentenceTransformer | None = None

def _lazy_models() -> SentenceTransformer:
    global _SBER_MODEL
    if _SBER_MODEL is None:
        _SBER_MODEL = SentenceTransformer("all-MiniLM-L6-v2")
    return _SBER_MODEL

# -------------------------------
# Normalization helpers
# -------------------------------
def _clean_token_for_norm(s: str) -> str:
    """Keep letters/digits/space and + # . - so C++, C#, Node.js survive."""
    return re.sub(r"[^\w+#.+\- ]", "", (s or "")).lower().strip()

def _norm_skill(s: str) -> str:
    """Algorithmic-only normalization: lowercase, strip, collapse spaces, light plural trim."""
    t = _clean_token_for_norm(s)
    t = " ".join(t.split())
    if len(t) > 3 and t.endswith("s"):
        t = t[:-1]
    return t

def _display_clean(s: str) -> str:
    """Final display cleaning (no stopword list; just remove odd chars & trivial tokens)."""
    tok = re.sub(r"[^\w+#.+\-]", "", (s or "")).lower()
    return tok if len(tok) > 1 and not tok.isdigit() else ""

# -------------------------------
# JD skill extraction / mapping
# -------------------------------
def _jd_skill_sets(jd_entry: Dict[str, Any]) -> Tuple[str, Set[str], Dict[str, str]]:
    if isinstance(jd_entry, dict):
        jd_text = jd_entry.get("text") or ""
        raw_skills = jd_entry.get("skills") or []
    elif isinstance(jd_entry, (tuple, list)) and len(jd_entry) >= 3:
        jd_text = str(jd_entry[2] or "")
        raw_skills = []
    else:
        jd_text = str(jd_entry or "")
        raw_skills = []

    jd_norm: Set[str] = set()
    jd_map: Dict[str, str] = {}
    for k in raw_skills:
        nk = _norm_skill(k)
        if nk:
            jd_norm.add(nk)
            jd_map[nk] = k
    return jd_text, jd_norm, jd_map

# -------------------------------
# Containment & fuzzy matching
# -------------------------------
def _containment_match(jd_norm: Set[str], res_norm: Set[str]) -> Tuple[Set[str], Set[str]]:
    res_clean = {_norm_skill(r) for r in res_norm}
    matched: Set[str] = set()

    for j in jd_norm:
        jn = _norm_skill(j)
        if not jn:
            continue
        hit = False
        for r in res_clean:
            if not r:
                continue
            if jn == r or jn in r or r in jn:
                hit = True
                break
            if difflib.SequenceMatcher(None, jn, r).ratio() >= 0.86:
                hit = True
                break
        if hit:
            matched.add(j)

    missing = jd_norm - matched
    return matched, missing

def _word_boundary_hit(text_norm: str, phrase_norm: str) -> bool:
    if not phrase_norm:
        return False
    if re.search(r"[A-Za-z0-9]", phrase_norm):
        pattern = r"(?<![A-Za-z0-9])" + re.escape(phrase_norm) + r"(?![A-Za-z0-9])"
    else:
        pattern = re.escape(phrase_norm)
    return re.search(pattern, text_norm) is not None

# -------------------------------
# JD location extraction (new)
# -------------------------------
US_STATE_ABBR = r"(AL|AK|AZ|AR|CA|CO|CT|DC|DE|FL|GA|HI|IA|ID|IL|IN|KS|KY|LA|MA|MD|ME|MI|MN|MO|MS|MT|NC|ND|NE|NH|NJ|NM|NV|NY|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VA|VT|WA|WI|WV)"
CITY_STATE = re.compile(r"\b([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*)\s*,\s*" + US_STATE_ABBR + r"\b")
LOC_LABEL = re.compile(r"(?i)\b(location|based in|onsite in|work location)\s*[:\-]\s*([^\n,]+(?:,\s*"+US_STATE_ABBR+r")?)")

def _extract_jd_location(jd_text: str) -> str | None:
    t = jd_text or ""
    m = LOC_LABEL.search(t)
    if m:
        return m.group(2).strip()
    m2 = CITY_STATE.search(t)
    if m2:
        return f"{m2.group(1)}, {m2.group(2)}"
    if re.search(r"(?i)\bremote\b", t):
        return "Remote"
    return None

# -------------------------------
# Core comparison
# -------------------------------
def _compare(
    resume_embed: torch.Tensor | None,
    res_norm: Set[str],
    resume_loc: str | None,
    jd_name: str,
    jd_entry: Dict[str, Any],
    resume_name: str,
    resume_text: str,
) -> Dict[str, Any] | None:
    if not jd_entry:
        return None

    jd_text, jd_keys_raw, jd_map_raw = _jd_skill_sets(jd_entry)

    jd_norm: Set[str] = set()
    jd_map: Dict[str, str] = {}
    for k, v in jd_map_raw.items():
        nk = _norm_skill(k)
        if nk:
            jd_norm.add(nk)
            jd_map[nk] = v

    res_norm = {_norm_skill(r) for r in (res_norm or set()) if _norm_skill(r)}

    matched_keys_set, _ = _containment_match(jd_norm, res_norm)

    norm_text = _clean_token_for_norm(resume_text or "")
    padded = f" {norm_text} "
    matched_text_keys = {k for k in jd_norm if _word_boundary_hit(padded, k)}

    resume_tokens = [t for t in norm_text.split() if t]
    grams: Set[str] = set()
    for n in (1, 2, 3):
        for i in range(len(resume_tokens) - n + 1):
            grams.add(" ".join(resume_tokens[i : i + n]))

    fuzzy_text_keys: Set[str] = set()
    for k in jd_norm:
        if k in matched_text_keys:
            continue
        for g in grams:
            if difflib.SequenceMatcher(None, k, g).ratio() >= 0.90:
                fuzzy_text_keys.add(k)
                break

    matched_keys = matched_keys_set | matched_text_keys | fuzzy_text_keys
    missing_keys = jd_norm - matched_keys

    matched_clean = sorted({_display_clean(jd_map.get(k, k)) for k in matched_keys if _display_clean(jd_map.get(k, k))})
    missing_clean = sorted({_display_clean(jd_map.get(k, k)) for k in missing_keys if _display_clean(jd_map.get(k, k))})

    similarity_score_percent = None
    if resume_embed is not None and isinstance(jd_entry.get("embedding"), (list, tuple)):
        jd_embed = torch.tensor(jd_entry["embedding"])
        try:
            sim = util.pytorch_cos_sim(resume_embed, jd_embed)[0][0].item() * 100.0
            similarity_score_percent = round(sim, 2)
        except Exception:
            similarity_score_percent = None

    match_percent = round(len(matched_keys) / max(len(jd_norm), 1) * 100, 2)

    result: Dict[str, Any] = {
        "resume_file": resume_name,
        "jd_file": jd_name,
        "matched_skills": matched_clean,
        "missing_skills": missing_clean,
        "match_percent": match_percent,
        "resume_location": resume_loc,
        "jd_location": _extract_jd_location(jd_text) or "Not Mentioned",
    }
    if similarity_score_percent is not None:
        result["similarity_score_percent"] = similarity_score_percent
    return result

# -------------------------------
# Public API
# -------------------------------
def match_resume_to_jds(
    resume_path: str,
    resume_name: str,
    jd_cache: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Compare a single resume to all JDs in jd_cache.
    Returns a list of result dicts (one per JD).
    """
    text = extract_text(resume_path)
    resume_info = extract_resume_data(text) or {}
    resume_loc = resume_info.get("location") or resume_info.get("resume_location")

    # Build resume skills (normalized set)
    res_skills_list = list(resume_info.get("skills") or [])
    # (No debug injection)

    res_norm: Set[str] = {_norm_skill(s) for s in res_skills_list if _norm_skill(s)}

    sbert = _lazy_models()
    resume_embed = sbert.encode(text or "", convert_to_tensor=True) if text else None

    results: List[Dict[str, Any]] = []
    for jd_name, jd_entry in jd_cache.items():
        _jd_text, _jd_keys_raw, _jd_map_raw = _jd_skill_sets(jd_entry)

        row = _compare(
            resume_embed=resume_embed,
            res_norm=res_norm,
            resume_loc=resume_loc,
            jd_name=jd_name,
            jd_entry=jd_entry,
            resume_name=resume_name,
            resume_text=text or "",
        )
        if not row:
            continue

        # Pass through structured extras (includes institutions/companies)
        for k in (
            "education_periods",
            "experience_periods",
            "education_gaps",
            "experience_gaps",
            "education_to_first_job_gap_months",
            "education_institutions",
            "companies",
        ):
            if k in resume_info and resume_info[k] is not None:
                row.setdefault(k, resume_info[k])

        results.append(row)

    def _score_key(r: Dict[str, Any]):
        sim = r.get("similarity_score_percent")
        return (sim if isinstance(sim, (int, float)) else -1, r.get("match_percent", 0.0))

    return sorted(results, key=_score_key, reverse=True)
