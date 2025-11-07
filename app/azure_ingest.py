# azure_ingest.py

from __future__ import annotations
from typing import List, Tuple, Optional
from azure.storage.blob import BlobServiceClient

def _ext_ok(name: str) -> bool:
    low = name.lower()
    return low.endswith((".pdf", ".docx", ".doc", ".txt", ".rtf"))

def download_named_bytes_from_container(
    connection_string: str,
    container_name: str,
    prefix: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[Tuple[str, bytes]]:
    """
    Returns a list of (filename, content_bytes) for resume-like files in the container.
    """
    svc = BlobServiceClient.from_connection_string(connection_string)
    container = svc.get_container_client(container_name)
    results: List[Tuple[str, bytes]] = []
    blobs = container.list_blobs(name_starts_with=prefix or "")
    count = 0
    for blob in blobs:
        if limit and count >= limit:
            break
        if not _ext_ok(blob.name):
            continue
        stream = container.download_blob(blob.name)
        results.append((blob.name.split("/")[-1], stream.readall()))
        count += 1
    return results
