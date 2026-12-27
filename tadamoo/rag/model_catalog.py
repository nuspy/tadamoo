"""The models of the semantic search TaDaMoo can download: the Qwen3 embedding and reranker families (Apache-2.0), in the two sizes that were measured (docs/rag-embeddings.md).

They go in `rag/embedding` of a models folder, where the embedding service looks for them. `download_entry` gives one in the shape serve/downloads.py plans from: the files and their
hashes are the ones Hugging Face gives for the repository's current commit, and every file is checked against them."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

MODELS: Dict[str, Dict[str, Any]] = {
    "rag-embed-0.6b": {"repo": "Qwen/Qwen3-Embedding-0.6B", "mb": 1200},
    "rag-embed-4b": {"repo": "Qwen/Qwen3-Embedding-4B", "mb": 8100},
    "rag-rerank-4b": {"repo": "Qwen/Qwen3-Reranker-4B", "mb": 8100},
}
# What a person chooses. The 0.6B reranker is not offered: measured, it is worse than none.
QUALITY: Dict[str, List[str]] = {"light": ["rag-embed-0.6b"], "best": ["rag-embed-4b", "rag-rerank-4b"]}


def folder_of(model_id: str) -> str:
    return MODELS[model_id]["repo"].split("/")[1]


def download_entry(model_id: str) -> Optional[Dict[str, Any]]:
    m = MODELS.get(model_id)
    if m is None:
        return None
    return {"id": model_id, "name": folder_of(model_id), "kind": "embedding", "convert": "ok", "gated": False, "uncensored": False, "repo": m["repo"], "revision": "main", "files": ["*"],
            "folder": folder_of(model_id), "noncommercial": False, "marker": True, "why_not": None,
            "license_info": {"id": "apache-2.0", "name": "Apache 2.0", "url": f"https://huggingface.co/{m['repo']}"},
            "sources": [{"type": "hf", "repo": m["repo"], "revision": "main", "files": [], "subdir": "", "strip": "", "pins": {}}]}
