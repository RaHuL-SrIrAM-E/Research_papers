"""Provider-neutral interface for language models. Add provider adapters when a paper needs one."""

from .base import Completion, LLMClient

__all__ = ["Completion", "LLMClient"]
