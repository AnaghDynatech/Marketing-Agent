"""Configuration for the Image Prompt and Visual agents.

These two steps deliberately use DIFFERENT Foundry resources:
- Image Prompt only writes text (the image brief), so it reuses the same
  resource/deployment Research and Content already use (e.g. gpt-5-mini) -
  no need for a second text deployment anywhere else.
- Visual actually generates pixels, which needs a real image-generation
  deployment (e.g. "gpt-image-2") on a separate Foundry resource, since
  that's what's available.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from research_agent.config import AzureOpenAIConfig, BACKEND_DIR  # noqa: F401 (keeps load_dotenv side effect)


@dataclass(frozen=True)
class ImagePromptConfig:
    azure: AzureOpenAIConfig


@dataclass(frozen=True)
class VisualConfig:
    endpoint: str
    api_key: str
    # Image-generation deployment, e.g. "gpt-image-2" - must support the
    # OpenAI SDK's images.generate() call, not just responses.create().
    image_deployment: str
    image_size: str
    # Fill mode (VisualAgent.fill_region): how many variations to generate
    # by default, and the hard cap a caller may ask for.
    fill_n_default: int
    fill_n_max: int
    # input_fidelity="high" asks the model to preserve more of the original
    # image's detail outside the edited area - behind its own flag because
    # not every deployment/api-version accepts it (see fill_region's retry).
    fill_input_fidelity: bool


def load_image_prompt_config() -> ImagePromptConfig:
    # Falls back to the Research deployment (gpt-5-mini) so this works out
    # of the box without a dedicated Image Prompt deployment.
    deployment = os.getenv("AZURE_OPENAI_IMAGE_PROMPT_DEPLOYMENT") or os.getenv(
        "AZURE_OPENAI_RESEARCH_DEPLOYMENT", ""
    )
    azure = AzureOpenAIConfig(
        endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
        api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
        deployment=deployment,
        fallback_deployment=None,
        reasoning_effort="low",
    )
    return ImagePromptConfig(azure=azure)


def load_visual_config() -> VisualConfig:
    return VisualConfig(
        endpoint=os.getenv("AZURE_OPENAI_IMAGE_ENDPOINT", ""),
        api_key=os.getenv("AZURE_OPENAI_IMAGE_API_KEY", ""),
        image_deployment=os.getenv("AZURE_OPENAI_IMAGE_DEPLOYMENT", ""),
        image_size=os.getenv("AZURE_OPENAI_IMAGE_SIZE", "1024x1024"),
        fill_n_default=int(os.getenv("AZURE_OPENAI_IMAGE_FILL_N", "2")),
        fill_n_max=int(os.getenv("AZURE_OPENAI_IMAGE_FILL_N_MAX", "3")),
        fill_input_fidelity=(os.getenv("AZURE_OPENAI_IMAGE_FILL_INPUT_FIDELITY", "") or "").strip().lower()
        == "high",
    )
