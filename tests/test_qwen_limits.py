"""Qwen Cloud lists its models by name only: the context comes from its documentation, and a number the list gives wins."""
from tadamoo.llm import probe


def test_the_context_of_a_qwen_model_comes_from_the_documentation(monkeypatch):
    rows = [{"id": "qwen3.7-plus-2026-05-26", "label": "a"}, {"id": "glm-5.1", "label": "b"}, {"id": "qwen3.70", "label": "c"},
            {"id": "qwen3.7-max", "label": "d", "context": 5}]
    monkeypatch.setattr(probe._p, "_openai_models", lambda base, key: [dict(r) for r in rows])
    out = probe.list_models({"type": "qwen_plan", "api_key": "k"})
    assert (out[0]["context"], out[0]["max_output"], out[0]["from"]) == (1_000_000, 64_000, "docs")
    assert out[1]["context"] == 198_000 and "max_output" not in out[1]
    assert out[2] == rows[2] and out[3] == rows[3]
    assert probe.list_models({"type": "deepseek", "api_key": "k"}) == rows
