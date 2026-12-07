"""LLM clients, one per agent.

Each agent can use a different provider and model:

    agent         default                     override env var
    supervisor    openai:gpt-6-astra          SUPERVISOR_MODEL
    order_query   openai:gpt-4.1              ORDER_QUERY_MODEL
    refund        openai:gpt-6-astra          REFUND_MODEL
    complaint     gemini:gemini-pro-latest    COMPLAINT_MODEL

Override values use "provider:model" (e.g. "openai:gpt-6-luna"). A bare model name also
works; names starting with "gemini" go to Gemini, everything else to OpenAI.

API keys come from OPENAI_API_KEY and GEMINI_API_KEY. An agent whose provider key is missing
gets no LLM and runs rule-based. Gemini is called through Google's OpenAI-compatible endpoint,
so only the `openai` package is needed.

The supervisor uses its LLM to classify intents; workers use theirs to reword replies.
Business decisions (refund eligibility, amounts, ticket priority) always stay in code.
"""

import logging
import os
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

PROVIDERS = {
    # provider: (API key env var, base URL or None for the provider's default)
    "openai": ("OPENAI_API_KEY", None),
    "gemini": ("GEMINI_API_KEY", GEMINI_BASE_URL),
}

DEFAULT_MODELS = {
    "supervisor": "openai:gpt-6-astra",
    "order_query": "openai:gpt-4.1",  # shuts down in the OpenAI API on 2027-01-14
    "refund": "openai:gpt-6-astra",
    "complaint": "gemini:gemini-pro-latest",
}


class LLMClient(Protocol):
    name: str  # "provider:model", shown in traces

    def complete(self, system: str, user: str, json_mode: bool = False) -> str: ...


class OpenAICompatibleClient:
    """Chat Completions client for OpenAI and OpenAI-compatible APIs (e.g. Gemini)."""

    def __init__(self, provider: str, model: str, api_key: str,
                 base_url: str | None = None) -> None:
        from openai import OpenAI  # imported lazily so the dependency stays optional

        self.name = f"{provider}:{model}"
        self._model = model
        self._client = OpenAI(api_key=api_key, base_url=base_url)

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        # No temperature: reasoning models such as gpt-6-astra may reject it.
        kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            **kwargs,
        )
        return response.choices[0].message.content or ""


@dataclass
class AgentLLMs:
    """The LLM assigned to each agent. None means that agent runs rule-based."""

    supervisor: LLMClient | None = None
    order_query: LLMClient | None = None
    refund: LLMClient | None = None
    complaint: LLMClient | None = None

    @classmethod
    def same(cls, llm: LLMClient | None) -> "AgentLLMs":
        """Use one client for every agent (handy for tests)."""
        return cls(llm, llm, llm, llm)

    def describe(self) -> dict[str, str]:
        return {agent: (getattr(self, agent).name if getattr(self, agent) else "rule-based")
                for agent in DEFAULT_MODELS}


def parse_model_spec(spec: str) -> tuple[str, str]:
    """'gemini:gemini-pro-latest' -> ('gemini', 'gemini-pro-latest')."""
    spec = spec.strip()
    if ":" in spec:
        provider, model = spec.split(":", 1)
        provider, model = provider.strip().lower(), model.strip()
    else:
        provider = "gemini" if spec.lower().startswith("gemini") else "openai"
        model = spec
    if provider not in PROVIDERS:
        raise ValueError(f"unknown LLM provider '{provider}' in '{spec}'; "
                         f"use one of {sorted(PROVIDERS)}")
    if not model:
        raise ValueError(f"missing model name in '{spec}'")
    return provider, model


def _build_one(agent: str) -> LLMClient | None:
    spec = os.getenv(f"{agent.upper()}_MODEL") or DEFAULT_MODELS[agent]
    provider, model = parse_model_spec(spec)
    key_var, base_url = PROVIDERS[provider]
    api_key = os.getenv(key_var)
    if not api_key:
        return None
    try:
        return OpenAICompatibleClient(provider, model, api_key, base_url)
    except ImportError:
        logger.warning("%s is set but the 'openai' package is not installed; %s agent "
                       "runs rule-based.", key_var, agent)
        return None


def build_llms() -> AgentLLMs:
    return AgentLLMs(**{agent: _build_one(agent) for agent in DEFAULT_MODELS})
