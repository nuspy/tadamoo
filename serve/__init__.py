"""TaDaMoo serve: the OpenAI- and Anthropic-compatible server in front of the engine."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from serve.hf_cache import drop_missing_drive

drop_missing_drive()
