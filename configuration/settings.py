"""Validated source-controlled defaults and environment overrides."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from cayu import AgentSpec
from cayu.runtime import (
    PublicAuthorityAliasCodec,
    public_authority_alias_codec_from_environment,
)

_PROJECT_ROOT = Path(__file__).parents[1]
_LOCAL_MEMORY_KEY = _PROJECT_ROOT / "data" / "memory-evidence.key"
_SCAFFOLDED_PROVIDER = None
_SUPPORTED_PROVIDERS = {
    "openai",
    "anthropic",
    "openrouter",
    "cayu-gateway",
    "openai-subscription",
}
_PROVIDER_NAMES = {
    "openai": "openai",
    "anthropic": "anthropic",
    "openrouter": "openrouter",
    "cayu-gateway": "cayu_gateway",
    "openai-subscription": "openai_subscription",
}
_DEFAULT_MODELS = {
    "openai": "gpt-5.6-luna",
    "anthropic": "claude-sonnet-4-6",
    "openai-subscription": "gpt-6-luna",
    # A Cloud model binding takes precedence when the agent declares a slot.
    "cayu-gateway": "openai/gpt-6-luna",
}


def configured_provider_choice() -> str | None:
    """Return explicit project or environment selection, never credential inference."""

    selected = os.environ.get("CAYU_PROVIDER", _SCAFFOLDED_PROVIDER)
    if selected is None:
        return None
    if selected not in _SUPPORTED_PROVIDERS:
        choices = ", ".join(sorted(_SUPPORTED_PROVIDERS))
        raise RuntimeError(f"CAYU_PROVIDER must be one of: {choices}")
    return selected


def configured_provider_name() -> str | None:
    selected = configured_provider_choice()
    return None if selected is None else _PROVIDER_NAMES[selected]


def configured_model() -> str:
    override = configured_model_override()
    if override:
        return override
    selected = configured_provider_choice()
    if selected == "openrouter":
        return f"{selected}-model-unconfigured"
    if selected is None:
        return "provider-model-unconfigured"
    return _DEFAULT_MODELS[selected]


_UNCONFIGURED_MODELS = (
    "provider-model-unconfigured",
    "openrouter-model-unconfigured",
)


def resolve_configured_agent(agent: AgentSpec) -> AgentSpec:
    """Apply provider and model settings that were set after the agent was imported.

    Agent modules are imported before the application is built. An agent declared
    while no provider was selected carries a placeholder model; resolving it again
    at build time makes CAYU_PROVIDER and CAYU_MODEL set before build_app() apply.
    """

    if agent.model not in _UNCONFIGURED_MODELS:
        return agent
    return agent.model_copy(
        update={
            "model": configured_model(),
            "provider_name": configured_provider_name(),
        }
    )


def configured_model_override() -> str:
    """Return CAYU_MODEL, a fallback default kept until the model slots replace it.

    A Cayu Cloud binding overrides this default for agents that use a model slot.
    Agents without a slot use the configured model directly.
    """

    return (os.environ.get("CAYU_MODEL") or "").strip()


def configured_openai_api_key() -> str | None:
    return os.environ.get("OPENAI_API_KEY")


def configured_openai_base_url() -> str | None:
    """Return OPENAI_BASE_URL, which the OpenAI SDK also reads (with or without /v1)."""

    return os.environ.get("OPENAI_BASE_URL") or None


def openai_base_url_is_local(base_url: str) -> bool:
    """Plain http is accepted only for a server on this machine, such as a local proxy."""

    return urlsplit(base_url).hostname in {"localhost", "127.0.0.1", "::1"}


def configured_anthropic_api_key() -> str | None:
    return os.environ.get("ANTHROPIC_API_KEY")


def configured_gateway_api_key() -> str | None:
    return os.environ.get("CAYU_GATEWAY_API_KEY")


def configured_gateway_base_url() -> str | None:
    return os.environ.get("CAYU_GATEWAY_BASE_URL")


def configured_openrouter_api_key() -> str | None:
    return os.environ.get("OPENROUTER_API_KEY")


def configured_openrouter_http_referer() -> str | None:
    return os.environ.get("OPENROUTER_HTTP_REFERER")


def configured_openrouter_app_title() -> str | None:
    return os.environ.get("OPENROUTER_APP_TITLE")


def configured_openrouter_router_metadata_enabled() -> bool:
    value = os.environ.get("OPENROUTER_ROUTER_METADATA")
    if value is None or value.lower() == "disabled":
        return False
    if value.lower() == "enabled":
        return True
    message = "OPENROUTER_ROUTER_METADATA must be 'enabled' or 'disabled' when set"
    raise RuntimeError(message)


def configured_public_authority_alias_codec() -> PublicAuthorityAliasCodec | None:
    return public_authority_alias_codec_from_environment()


def configured_data_volume() -> Path | None:
    """Return the persistent directory the host gives this application, if any.

    Cayu Cloud sets CAYU_DATA_VOLUME to /data in the web process, the worker and every
    schedule run. Files kept in the project folder are lost at the next deploy.
    """

    volume = os.environ.get("CAYU_DATA_VOLUME", "").strip()
    return Path(volume) if volume else None


def configured_memory_evidence_key() -> str:
    """Resolve private memory-key material at the configuration boundary.

    A deployment needs CAYU_MEMORY_EVIDENCE_KEY, because the local key file is
    git-ignored and never reaches a deployed copy of the project. Cayu Cloud sets it
    for each deployed Agent; any other deployment must set it to a stable secret.
    """

    key = os.environ.get("CAYU_MEMORY_EVIDENCE_KEY")
    if key is not None:
        return key
    try:
        return _LOCAL_MEMORY_KEY.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(
            "automatic memory requires CAYU_MEMORY_EVIDENCE_KEY or the private "
            "data/memory-evidence.key created by `cayu new`. That file is git-ignored, so "
            "a fresh checkout such as a CI job has none: there, set CAYU_MEMORY_EVIDENCE_KEY "
            "to a throwaway value of at least 32 bytes, for example the output of "
            "`python -c 'import secrets; print(secrets.token_urlsafe(48))'`. A deployment "
            "needs its own stable key; Cayu Cloud sets it for a deployed Agent"
        ) from exc
