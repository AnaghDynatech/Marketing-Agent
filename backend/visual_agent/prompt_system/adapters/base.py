"""What every image-model adapter provides. One adapter = one file in this folder (see adapters/__init__.py).

An adapter turns the builder's model-neutral prompt sections into that model's prompt text, picks a size the
model accepts, describes the request (for the stored spec, without secrets), and makes the one paid call.
`render`, `choose_size` and `describe_request` are pure; only `generate` touches the network.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..errors import PromptSystemError


@dataclass(frozen=True)
class SizeChoice:
    width: int
    height: int
    adjusted: bool  # True when the layout's size was not valid for this model and a near size was chosen
    note: str


class ImageModelError(Exception):
    """A real model or service failure (the caller turns it into an HTTP 502, like the classic path)."""


class ModelAdapter:
    name = ""
    version = ""
    max_references = 0
    # How the negative prompt reaches the model: "inline" = appended to the prompt text (no model here has a
    # separate negative-prompt parameter).
    negative_mode = "inline"

    def choose_size(self, width: int, height: int) -> SizeChoice:
        raise NotImplementedError

    def render(self, sections: dict) -> str:
        raise NotImplementedError

    def describe_request(self, size: SizeChoice, reference_count: int) -> dict:
        raise NotImplementedError

    def generate(self, prompt_text: str, size: SizeChoice, reference_files: list[Path]) -> bytes:
        raise NotImplementedError

    def check_references(self, count: int) -> None:
        if count > self.max_references:
            raise PromptSystemError(f"{self.name} accepts at most {self.max_references} reference images; "
                                    f"this request has {count}")


def bullet_list(lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)
