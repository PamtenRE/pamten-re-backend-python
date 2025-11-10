
from __future__ import annotations

import os, tempfile
from typing import List, Optional, Dict, Any, Tuple

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer
from azure.storage.blob import BlobServiceClient

# Repositories & pipeline
from app.jd_repository_mssql import fetch_jds, fetch_jd_by_id
from app.jd_cache import build_jd_cache_from_rows
from app.matcher import match_resume_to_jds
from app.extractors import extract_skills

from fastapi.responses import HTMLResponse
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

# Load the .env sitting in the project root (parent of /app)
load_dotenv(dotenv_path=Path(__file__).resolve().parents[1] / ".env", override=False)

app = FastAPI(title="RecruitEdge Matcher API", version="1.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.settings import settings

def connect_blob():
    conn_str = settings.AZURE_STORAGE_CONNECTION_STRING

# Safely read a field from a DB row whether it's an object or a dict/RowMapping
def _get(row, *names, default=None):
    for n in names:
        # attribute first
        if hasattr(row, n):
            val = getattr(row, n)
            if val is not None:
                return val
        # mapping/dict fallback
        try:
            if isinstance(row, dict) and n in row and row[n] is not None:
                return row[n]
            if hasattr(row, "__getitem__"):
                v = row[n]  # may raise TypeError if not mapping
                if v is not None:
                    return v
        except Exception:
            pass
    return default


def _get_blob_connection_string() -> str:
    conn = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if not conn:
        raise HTTPException(
            status_code=500,
            detail="AZURE_STORAGE_CONNECTION_STRING not set in environment/app settings",
        )
    return conn

ELIGIBLE_EXTS = (".pdf", ".docx", ".doc", ".txt", ".rtf")

def _coerce_jd_cache(jd_cache: Dict[str, Any], sbert: SentenceTransformer) -> Dict[str, Dict[str, Any]]:
    out = {}
    for name, entry in jd_cache.items():
        if isinstance(entry, dict) and "text" in entry:
            out[name] = entry
        elif isinstance(entry, (tuple, list)) and len(entry) >= 3:
            text = str(entry[2]).strip()
            skills = extract_skills(text)
            emb = sbert.encode(text, convert_to_tensor=False).tolist()
            out[name] = {"text": text, "skills": skills, "embedding": emb}
        else:
            text = str(entry).strip()
            skills = extract_skills(text)
            emb = sbert.encode(text, convert_to_tensor=False).tolist()
            out[name] = {"text": text, "skills": skills, "embedding": emb}
    return out


def _is_eligible_blob(name: str) -> bool:
    low = name.lower()
    return low.endswith(ELIGIBLE_EXTS)

def _download_one_resume_from_container(
    connection_string: str,
    container_name: str,
    blob_name: Optional[str] = None,
    prefix: Optional[str] = None,
) -> Tuple[str, bytes]:
    try:
        svc = BlobServiceClient.from_connection_string(connection_string)
        container = svc.get_container_client(container_name)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Blob client error: {e}")

    if blob_name:
        try:
            blob_client = container.get_blob_client(blob_name)
            _ = blob_client.get_blob_properties()
            if not _is_eligible_blob(blob_name):
                raise HTTPException(
                    status_code=400,
                    detail=f"Blob '{blob_name}' is not an eligible resume type ({ELIGIBLE_EXTS}).",
                )
            data = blob_client.download_blob().readall()
            filename = blob_name.split("/")[-1]
            return filename, data
        except Exception as e:
            raise HTTPException(status_code=404, detail=f"Blob not found or inaccessible: {e}")

    try:
        blobs = container.list_blobs(name_starts_with=prefix or "")
        candidates = []
        for b in blobs:
            if _is_eligible_blob(b.name):
                candidates.append({"name": b.name, "last_modified": b.last_modified})
        if not candidates:
            raise HTTPException(
                status_code=404,
                detail=f"No eligible resume files found in container '{container_name}'"
                + (f" with prefix '{prefix}'." if prefix else "."),
            )
        candidates.sort(key=lambda x: x["last_modified"], reverse=True)
        chosen = candidates[0]["name"]
        blob_client = container.get_blob_client(chosen)
        data = blob_client.download_blob().readall()
        filename = chosen.split("/")[-1]
        return filename, data
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error listing/downloading blob: {e}")


class MatchResumeToJDsRequest(BaseModel):
    resume_container: str
    blob_name: Optional[str] = None
    prefix: Optional[str] = None
    jd_ids: Optional[List[int]] = None
    jd_search: Optional[str] = None
    limit_jds: int = Field(50, ge=1, le=500)


class MatchResumesToJDRequest(BaseModel):
    jd_id: int
    resume_containers: List[str]
    blob_name: Optional[str] = None
    prefix: Optional[str] = None


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "service": "RecruitEdge Matcher API", "version": "1.1.0"}


@app.get("/jds")
def list_jds(search: Optional[str] = None, limit: int = Query(20, ge=1, le=200), offset: int = 0):
    rows = fetch_jds(limit=limit, offset=offset, search=search)
    return {
        "ok": True,
        "count": len(rows),
        "items": [{"id": r.id, "title": r.title, "has_text": bool(r.text)} for r in rows],
    }


@app.get("/", response_class=HTMLResponse)
def serve_index():
    """Serve the zero-dependency frontend."""
    html_path = Path(__file__).parent.parent / "frontend" / "app.html"
    if html_path.exists():
        return HTMLResponse(html_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>RecruitEdge API</h1><p>Frontend not found.</p>", status_code=404)

@app.get("/jds/{jd_id}")
def get_jd(jd_id: int):
    row = fetch_jd_by_id(jd_id)
    if not row:
        raise HTTPException(status_code=404, detail="JD not found")
    return {"ok": True, "id": row.id, "title": row.title, "text_len": len(row.text or "")}


@app.post("/match/resume-to-jds")
def match_resume_to_jds_endpoint(body: MatchResumeToJDsRequest) -> Dict[str, Any]:
    conn = _get_blob_connection_string()

    resume_name, resume_bytes = _download_one_resume_from_container(
        connection_string=conn,
        container_name=body.resume_container,
        blob_name=body.blob_name,
        prefix=body.prefix,
    )

    if body.jd_ids and len(body.jd_ids) > 0:
        jd_rows = []
        for jid in body.jd_ids:
            row = fetch_jd_by_id(jid)
            if row:
                jd_rows.append(row)
        if not jd_rows:
            raise HTTPException(status_code=404, detail="No valid JD ids found in DB.")
    else:
        jd_rows = fetch_jds(limit=body.limit_jds, offset=0, search=body.jd_search)
        if not jd_rows:
            raise HTTPException(status_code=404, detail="No JDs found from DB with given criteria.")

    # fetch_jds() must return rows as (id, title, description)
    rows = [(r.id, r.title, r.text) for r in jd_rows]
    sbert = SentenceTransformer("all-MiniLM-L6-v2")
    jd_cache = build_jd_cache_from_rows(rows, sbert)
    jd_cache = _coerce_jd_cache(jd_cache, sbert)

    # Write resume to a temp file so matcher.match_resume_to_jds (which expects a PATH) can read & embed it.
    suffix = "." + (resume_name.rsplit(".", 1)[-1] if "." in resume_name else "txt")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(resume_bytes)
        tmp.flush()
        tmp_path = tmp.name

    matches = match_resume_to_jds(tmp_path, resume_name, jd_cache)

    return {
        "ok": True,
        "resume_container": body.resume_container,
        "resume_blob": resume_name,
        "jd_count": len(jd_rows),
        "matches": matches,
    }


@app.post("/match/resumes-to-jd")
def match_resumes_to_jd(payload: dict):
    try:
        jd_id = payload.get("jd_id")
        if not jd_id:
            return {"ok": False, "error": "jd_id is required"}

        # --- Fetch JD from database ---
        row = fetch_jd_by_id(int(jd_id))
        if not row:
            return {"ok": False, "error": f"JD {jd_id} not found"}

        # Normalize row (supports tuple or object)
        jd_id_val = getattr(row, "id", None) or row[0]
        jd_title = getattr(row, "title", None) or row[1]
        jd_text = getattr(row, "text", None) or getattr(row, "description", None) or row[2]

        # --- Build JD cache ---
        rows = [(jd_id_val, jd_title, jd_text)]
        sbert = SentenceTransformer("all-MiniLM-L6-v2")
        jd_cache_raw = build_jd_cache_from_rows(rows, sbert)
        jd_cache = _coerce_jd_cache(jd_cache_raw, sbert)
        
        # 🔍 Debug JD cache structure
        print("🔍 Final JD cache before matching:")
        for k, v in jd_cache.items():
            print(f"  JD key: {k}, type: {type(v)}, content: {v if isinstance(v, dict) else '❌ Not a dict'}")



        # --- Connect to Azure Blob ---
        conn_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
        if not conn_str:
            return {"ok": False, "error": "AZURE_STORAGE_CONNECTION_STRING not set"}
        svc = BlobServiceClient.from_connection_string(conn_str)

        resume_containers = payload.get("resume_containers") or []
        blob_name = payload.get("blob_name")
        prefix = payload.get("prefix")
        results = []

        for container in resume_containers:
            try:
                cc = svc.get_container_client(container)
                blobs = []

                if blob_name:
                    blobs = [blob_name]
                else:
                    for b in cc.list_blobs(name_starts_with=(prefix or "")):
                        name = b.name
                        if name.lower().endswith((".pdf", ".docx", ".doc", ".txt")):
                            blobs.append(name)

                if not blobs:
                    results.append({"resume_container": container, "error": "No eligible resume files found"})
                    continue

                for bn in blobs:
                    suffix = os.path.splitext(bn)[1]
                    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                        tmp.write(cc.download_blob(bn).readall())
                        tmp.flush()
                        tmp_path = tmp.name

                    matches = match_resume_to_jds(tmp_path, bn, jd_cache)

                    # Sort matches by match_percent
                    matches.sort(key=lambda m: m.get("match_percent", 0), reverse=True)

                    results.append({
                        "resume_container": container,
                        "resume_blob": bn,
                        "matches": matches,
                    })

                    os.remove(tmp_path)

            except Exception as e:
                results.append({"resume_container": container, "error": str(e)})

        return {
            "ok": True,
            "jd_id": jd_id,
            "jd_title": jd_title,
            "results": results
        }

    except Exception as e:
        return {"ok": False, "error": f"Unhandled error: {e}"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8002, reload=False)

