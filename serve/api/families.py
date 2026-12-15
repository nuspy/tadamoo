"""The OpenAI families this server has no route of at all. Any path in one - the family or anything under it - is refused as not implemented (501), the same way,
rather than as an unknown URL. A family it partly serves is not here (/v1/chat/completions, /v1/completions, /v1/responses, /v1/messages, /v1/models); their
unserved subpaths stay unknown URLs."""
from __future__ import annotations

NOT_IMPLEMENTED_FAMILIES = (
    "/v1/assistants", "/v1/audio", "/v1/batches", "/v1/chatkit", "/v1/containers", "/v1/conversations",
    "/v1/embeddings", "/v1/evals", "/v1/files", "/v1/fine-tunes", "/v1/fine_tuning", "/v1/images",
    "/v1/moderations", "/v1/organization", "/v1/realtime", "/v1/skills", "/v1/threads", "/v1/uploads",
    "/v1/vector_stores", "/v1/videos", "/v1/webhooks",
)


def unimplemented_family(path: str) -> str | None:
    """The OpenAI family `path` belongs to that this server does not implement, or None. Segment-wise: `/v1/files` answers for
    `/v1/files/file-1/content` and not for `/v1/filestore`."""
    return next((f for f in NOT_IMPLEMENTED_FAMILIES if path == f or path.startswith(f + "/")), None)
