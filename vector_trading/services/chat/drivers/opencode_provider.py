"""The custom provider of an ``opencode`` turn (Spec 29 section 2.4).

A model ``<name>/<id>`` of the harness's custom provider runs with ``--standalone``: the provider
block goes in ``OPENCODE_CONFIG_CONTENT`` and the key in ``VT_PROVIDER_API_KEY``, both only in the
environment of that run's own private server, which ends with the run. A run without
``--standalone`` goes to opencode's shared background service, which keeps the environment of the
process that started it and never reads this run's variables.
"""

from __future__ import annotations

import json
import re
from typing import Any

from vector_trading.services.chat.drivers.base import ProviderEndpoint, SendRequest

__all__ = [
    "ERROR_TYPE",
    "PROVIDER_CONFIG_VARIABLE",
    "PROVIDER_KEY_VARIABLE",
    "provider_config",
    "run_env",
    "uses_provider",
]

#: The variable opencode reads an inline configuration from.
PROVIDER_CONFIG_VARIABLE = "OPENCODE_CONFIG_CONTENT"
#: The variable that holds the provider key; the configuration names it, never its value.
PROVIDER_KEY_VARIABLE = "VT_PROVIDER_API_KEY"
#: The error types of an opencode ``retry`` event that are safe to repeat in an error.
ERROR_TYPE = re.compile(r"[a-z][a-z0-9._-]{0,39}")


def provider_config(endpoint: ProviderEndpoint, model: str) -> str:
    """The ``OPENCODE_CONFIG_CONTENT`` of a turn on ``model`` (``<name>/<id>[#variant]``).

    One OpenAI-compatible provider named ``endpoint.name`` at ``endpoint.base_url`` that offers
    the one model id. The key is ``{env:VT_PROVIDER_API_KEY}``: opencode reads it from its own
    environment, so the value is in no file and no argument.
    """
    model_id = model.split("#", 1)[0].split("/", 1)[1]
    options: dict[str, Any] = {"baseURL": endpoint.base_url}
    if endpoint.key:
        options["apiKey"] = "{env:" + PROVIDER_KEY_VARIABLE + "}"
    block = {
        "npm": "@ai-sdk/openai-compatible",
        "name": endpoint.name,
        "options": options,
        "models": {model_id: {"name": model_id}},
    }
    return json.dumps({"provider": {endpoint.name: block}}, sort_keys=True)


def uses_provider(request: SendRequest) -> bool:
    """True when the turn's model is one of the custom provider's (``<name>/<id>``)."""
    endpoint = request.provider
    if endpoint is None or not request.model:
        return False
    name, _, model_id = request.model.partition("/")
    return name == endpoint.name and model_id.split("#", 1)[0] != ""


def run_env(
    request: SendRequest, endpoint: ProviderEndpoint | None, model: str
) -> dict[str, str] | None:
    """The variables of the run: the request's, plus the provider block and key, if any."""
    if endpoint is None:
        return dict(request.env) if request.env is not None else None
    added = {PROVIDER_CONFIG_VARIABLE: provider_config(endpoint, model)}
    if endpoint.key:
        added[PROVIDER_KEY_VARIABLE] = endpoint.key
    return {**(request.env or {}), **added}
