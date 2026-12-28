from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Completion:
    text: str
    model: str  # exact version reported by the provider
    input_tokens: int
    output_tokens: int


class LLMClient(Protocol):
    def complete(self, prompt: str, *, temperature: float, max_tokens: int) -> Completion: ...
