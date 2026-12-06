from __future__ import annotations


def pii_object_key(doc_id: str, version: int) -> str:
    return f"pii/{doc_id}/{version}/chunks.json"
