from pathlib import Path
from typing import Dict, List, Tuple, Any, Iterable
import os, tempfile

import fitz  # PyMuPDF
import docx2txt
from sentence_transformers import SentenceTransformer
from app.extractors import extract_text, extract_skills
from functools import lru_cache

@lru_cache(maxsize=1)
def _sbert():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer("all-MiniLM-L6-v2")

def build_jd_cache_from_rows(
    rows: Iterable[Tuple[int, str, str]],
    sbert: SentenceTransformer
) -> Dict[str, Dict[str, Any]]:
    cache: Dict[str, Dict[str, Any]] = {}
    for jd_id, title, desc in rows:
        text = str(desc or "").strip()
        skills = [s for s in extract_skills(text) if len(s) > 2 and s.isalpha()]
        emb = sbert.encode(text, convert_to_tensor=False).tolist()
        name = f"JD-{jd_id}.txt"
        cache[name] = {
            "text": text,
            "skills": skills,
            "embedding": emb,
            "title": title
        }
    return cache



def load_or_build_jd_cache(jd_dir: str, cache_path: str) -> Dict[str, dict]:
    return build_jd_cache(jd_dir, cache_path)

def _text_from_bytes(name: str, raw: bytes) -> str:
    ext = name.lower().rsplit(".", 1)[-1]
    if ext == "pdf":
        with fitz.open(stream=raw, filetype="pdf") as doc:
            return "\n".join(page.get_text("text") for page in doc)
    if ext == "docx":
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
            tmp.write(raw); tmp.flush(); path = tmp.name
        try:
            return docx2txt.process(path) or ""
        finally:
            try: os.remove(path)
            except Exception: pass
    return raw.decode("utf-8", errors="ignore")

def build_jd_cache_from_uploads(
    uploads: List[Tuple[str, bytes]],
    sbert: SentenceTransformer
) -> Dict[str, Dict]:
    """
    uploads: list of (filename, bytes)
    """
    from extractors import extract_text, extract_skills
    cache: Dict[str, Dict] = {}
    for name, data in uploads:
        text = extract_text(name, data) or ""
        raw_skills = extract_skills(text)
        skills = [s for s in raw_skills if len(s) > 2 and s.isalpha()]
        emb = sbert.encode(text, convert_to_tensor=False).tolist()
        cache[name] = {"text": text, "skills": skills, "embedding": emb}
    return cache

