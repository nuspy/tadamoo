"""TaDaMoo Autonomous Agentic Harness.

Designed for Qwen3.8-Flash-Next on NVIDIA Blackwell sm_120.
"""
import serve  # noqa: F401  (leaves out a Hugging Face folder on a drive that is not connected)

from . import addon_path
from .client import TadamooClient, extract_reasoning_and_content

addon_path.add()

__all__ = ["TadamooClient", "extract_reasoning_and_content"]
