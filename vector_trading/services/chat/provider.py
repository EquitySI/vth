"""The custom provider of a harness: an OpenAI-compatible endpoint (Spec 29 section 2.4).

``harnesses.json`` keeps the provider name, its base URL and the name of its key in the bot
secret store, never the key. The key is read here for one turn and handed to the driver only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import ProviderEndpoint

__all__ = [
    "CustomProvider",
    "check_base_url",
    "check_provider_name",
    "check_secret_ref",
    "provider_endpoint",
    "set_harness_provider",
    "updated_provider",
]

_PROVIDER_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
_SECRET_REF = re.compile(r"(?:(?P<bot>[a-z0-9][a-z0-9-]{1,31})/)?(?P<name>[A-Z][A-Z0-9_]{0,63})")
_URL_MAX = 2048


def check_provider_name(value: str) -> str:
    """A custom provider name: the part of a model id before ``/`` (``ollama``)."""
    if _PROVIDER_NAME.fullmatch(value) is None:
        raise ConfigError(
            "the provider name must be 1 to 40 lower-case letters, digits, '.', '_' or '-', "
            "starting with a letter or digit"
        )
    return value


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def check_base_url(value: str) -> str:
    """A provider base URL: https, or http to this computer only; no user, query or fragment.

    The message never repeats the value, which a person may have pasted with a key in it.
    """
    if len(value) > _URL_MAX or any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise ConfigError("the provider URL must be one line of at most 2048 characters")
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - a bad port raises here
    except ValueError:
        raise ConfigError("the provider URL is not a valid URL") from None
    if parts.scheme not in ("https", "http") or not host:
        raise ConfigError("the provider URL must start with https:// and name a host")
    if parts.scheme == "http" and not _loopback(host):
        raise ConfigError(
            "the provider URL must use https; plain http is taken only for this computer "
            "(localhost, 127.0.0.1 or ::1)"
        )
    if "@" in parts.netloc:
        raise ConfigError(
            "the provider URL must not hold a user or a password; store the key in the secret "
            "store and give --provider-key-secret"
        )
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise ConfigError("the provider URL must not have a query or a fragment")
    return value


def check_secret_ref(value: str) -> str:
    """A secret-store reference: ``NAME`` (a secret of the father bot) or ``BOT/NAME``."""
    if _SECRET_REF.fullmatch(value) is None:
        raise ConfigError(
            "--provider-key-secret names a secret of the store, not a key: NAME or BOT/NAME, "
            "such as OLLAMA_API_KEY (stored with: vth bots secrets set father OLLAMA_API_KEY)"
        )
    return value


@dataclass(frozen=True)
class CustomProvider:
    """The OpenAI-compatible endpoint a harness uses for the models ``<name>/<id>``.

    ``key_secret`` names a secret of the bot secret store (``NAME`` or ``BOT/NAME``); the key
    itself is never in ``harnesses.json``.
    """

    name: str
    base_url: str
    key_secret: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "base_url": self.base_url, "key_secret": self.key_secret}

    @classmethod
    def parse(cls, data: Any) -> CustomProvider | None:
        """The provider of a ``harnesses.json`` entry; None when there is none."""
        if data is None:
            return None
        if not isinstance(data, dict):
            raise ConfigError("custom_provider must be a JSON object")
        name, url, ref = data.get("name"), data.get("base_url"), data.get("key_secret")
        if not isinstance(name, str) or not isinstance(url, str):
            raise ConfigError("custom_provider needs a name and a base_url")
        if ref is not None and not isinstance(ref, str):
            raise ConfigError("custom_provider key_secret must be text")
        return cls(
            check_provider_name(name),
            check_base_url(url),
            check_secret_ref(ref) if ref else None,
        )


def provider_endpoint(
    home: Path, provider: CustomProvider | None, model: str | None, environ: Mapping[str, str]
) -> ProviderEndpoint | None:
    """The custom provider of a turn on ``model``, its key read from the secret store.

    None unless there is a provider and ``model`` is one of its (``<name>/<id>``), so a turn on
    another model reads no secret. A missing secret, or one that does not decrypt, is
    ``SECRET_MISSING`` before the harness runs. ``environ`` gives ``VT_BOT_SECRETS_KEY`` when the
    key is not in its file.
    """
    if provider is None or not (model or "").startswith(f"{provider.name}/"):
        return None
    if provider.key_secret is None:
        return ProviderEndpoint(provider.name, provider.base_url)
    from vector_trading.services.bots.model import FATHER_ID
    from vector_trading.services.bots.secrets import BotSecrets

    bot, _, name = provider.key_secret.rpartition("/")
    secrets = BotSecrets(home, lambda: datetime.now(UTC), env=environ)
    key = secrets.get(bot or FATHER_ID, name)
    return ProviderEndpoint(provider.name, provider.base_url, key)


def set_harness_provider(
    config_path: Path,
    harness: str,
    name: str | None,
    url: str | None,
    key_secret: str | None,
) -> None:
    """Store the custom provider of ``harness`` in ``harnesses.json`` (:func:`updated_provider`).

    A harness whose driver does not accept a provider is ``CONFIG_ERROR``; nothing is written.
    """
    from vector_trading.services.chat import harness_registry
    from vector_trading.services.chat.harnesses import (
        KNOWN_DRIVERS,
        HarnessConfig,
        get_driver,
        load_config,
        save_config,
    )

    if not get_driver(harness).accepts_provider:
        names = {*KNOWN_DRIVERS, *harness_registry.installed_names()}
        takers = sorted(n for n in names if _takes_provider(n))
        raise ConfigError(f"harness '{harness}' takes no custom provider; {', '.join(takers)} does")
    cfg = load_config(config_path)
    h_cfg = cfg.harnesses.get(harness, HarnessConfig())
    h_cfg.custom_provider = updated_provider(h_cfg.custom_provider, name, url, key_secret)
    cfg.harnesses[harness] = h_cfg
    save_config(config_path, cfg)


def _takes_provider(harness: str) -> bool:
    from vector_trading.services.chat.harnesses import get_driver

    try:
        return get_driver(harness).accepts_provider
    except ConfigError:  # a package that does not run
        return False


def updated_provider(
    current: CustomProvider | None,
    name: str | None,
    url: str | None,
    key_secret: str | None,
) -> CustomProvider | None:
    """The provider after ``--provider-name``, ``--provider-url`` and ``--provider-key-secret``.

    An empty name removes the provider; an empty key secret removes the reference.
    """
    if name is not None and not name.strip():
        if url or key_secret:
            raise ConfigError("an empty --provider-name removes the provider; give no URL or key")
        return None
    new_name = name.strip() if name is not None else (current.name if current else None)
    new_url = url.strip() if url is not None else (current.base_url if current else None)
    if key_secret is not None:
        new_ref: str | None = key_secret.strip() or None
    else:
        new_ref = current.key_secret if current else None
    if not new_name or not new_url:
        raise ConfigError(
            "a custom provider needs both --provider-name NAME and --provider-url URL"
        )
    return CustomProvider(
        check_provider_name(new_name),
        check_base_url(new_url),
        check_secret_ref(new_ref) if new_ref else None,
    )
