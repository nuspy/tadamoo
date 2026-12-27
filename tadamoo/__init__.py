"""TaDaMoo Autonomous Agentic Harness.

Designed for Qwen3.8-Flash-Next on NVIDIA Blackwell sm_120.
"""
from . import addon_path
from .client import TadamooClient, extract_reasoning_and_content

addon_path.add()

__all__ = ["TadamooClient", "extract_reasoning_and_content"]
