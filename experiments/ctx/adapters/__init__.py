"""Harness adapter interface and lazy per-harness registry for ``experiments.ctx``.

Each harness implementation lives in its own submodule under
``experiments.ctx.adapters.<harness>`` (for example ``claude.py`` and
``codex.py``) and exposes either an ``ADAPTER`` instance or a zero-argument
``get_adapter()`` factory satisfying :class:`HarnessAdapter`.
"""

from __future__ import annotations

import importlib
import json
import pkgutil
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

from experiments.ctx.events import DecisionKind, Event, HookOutput

KNOWN_HARNESSES: tuple[str, ...] = ("claude", "codex")

_HARNESS_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_REGISTRY: dict[str, HarnessAdapter] = {}


class AdapterError(Exception):
    """Base error for harness adapter resolution and payload handling."""


class UnknownHarnessError(AdapterError, KeyError):
    """Raised when a harness name is invalid or has no adapter."""


class AdapterNotImplementedError(AdapterError, NotImplementedError):
    """Raised when a known harness adapter module is not yet present."""


class AdapterPayloadError(AdapterError, ValueError):
    """Raised when raw hook input cannot be parsed as a JSON object."""


@runtime_checkable
class HarnessAdapter(Protocol):
    """Contract every harness adapter must satisfy."""

    name: str

    def parse_event(self, payload: Mapping[str, Any]) -> Event:
        """Normalize a parsed harness hook JSON object into an :class:`Event`."""
        ...

    def encode_allow(self) -> HookOutput:
        """Encode an allow decision (empty output, exit 0)."""
        ...

    def encode_block(self, reason: str) -> HookOutput:
        """Encode a Stop-hook block decision with a continuation reason."""
        ...

    def encode_rewrite(
        self,
        original_input: Mapping[str, Any],
        rewritten_command: str,
    ) -> HookOutput:
        """Encode a PreToolUse command rewrite for capability injection."""
        ...


class BaseAdapter(ABC):
    """Convenience base class implementing shared allow/block encoding."""

    name: str

    @abstractmethod
    def parse_event(self, payload: Mapping[str, Any]) -> Event:
        """Normalize a parsed harness hook JSON object into an :class:`Event`."""

    def encode_allow(self) -> HookOutput:
        """Return empty stdout with exit 0 so normal harness permissions apply."""
        return HookOutput(decision=DecisionKind.ALLOW, stdout="", exit_code=0)

    def encode_block(self, reason: str) -> HookOutput:
        """Encode ``{"decision":"block","reason":"..."}`` with exit 0."""
        if not reason or not reason.strip():
            raise ValueError("Block reason must be a non-empty string")
        payload = {"decision": "block", "reason": reason}
        return HookOutput(
            decision=DecisionKind.BLOCK,
            stdout=json.dumps(payload, separators=(",", ":")),
            exit_code=0,
        )

    @abstractmethod
    def encode_rewrite(
        self,
        original_input: Mapping[str, Any],
        rewritten_command: str,
    ) -> HookOutput:
        """Encode a harness-specific PreToolUse command rewrite."""


def _normalize_name(name: str) -> str:
    return name.strip().lower()


def register_adapter(adapter: HarnessAdapter, *, overwrite: bool = False) -> None:
    """Register an adapter instance under its normalized ``name``."""
    if not isinstance(adapter, HarnessAdapter):
        raise TypeError(f"Adapter {adapter!r} does not implement HarnessAdapter")
    key = _normalize_name(adapter.name)
    if not _HARNESS_NAME_RE.match(key):
        raise ValueError(f"Invalid harness name: {adapter.name!r}")
    if key in _REGISTRY and not overwrite:
        raise ValueError(f"Adapter already registered for harness {key!r}")
    _REGISTRY[key] = adapter


def unregister_adapter(name: str) -> None:
    """Remove a registered adapter if present."""
    _REGISTRY.pop(_normalize_name(name), None)


def clear_adapters() -> None:
    """Clear the in-memory adapter registry (intended for tests)."""
    _REGISTRY.clear()


def _load_adapter_module(key: str) -> HarnessAdapter:
    module_name = f"{__name__}.{key}"
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            if key in KNOWN_HARNESSES:
                raise AdapterNotImplementedError(
                    f"Adapter for harness {key!r} is not implemented yet "
                    f"(missing module {module_name!r})"
                ) from exc
            raise UnknownHarnessError(f"Unknown harness: {key!r}") from exc
        raise

    adapter = getattr(module, "ADAPTER", None)
    if adapter is None:
        factory = getattr(module, "get_adapter", None)
        if callable(factory):
            adapter = factory()

    if not isinstance(adapter, HarnessAdapter):
        raise AdapterError(
            f"Adapter module {module_name!r} must expose ADAPTER or get_adapter() "
            "satisfying HarnessAdapter"
        )
    return adapter


def get_adapter(harness: str) -> HarnessAdapter:
    """Return the adapter for ``harness``, lazily importing its submodule if needed."""
    key = _normalize_name(harness)
    if not _HARNESS_NAME_RE.match(key):
        raise UnknownHarnessError(f"Unknown harness: {harness!r}")
    cached = _REGISTRY.get(key)
    if cached is not None:
        return cached
    adapter = _load_adapter_module(key)
    _REGISTRY[key] = adapter
    return adapter


def available_harnesses() -> tuple[str, ...]:
    """Return sorted harness names that are registered or have adapter submodules."""
    discovered = set(_REGISTRY)
    for module_info in pkgutil.iter_modules(__path__):
        if not module_info.name.startswith("_"):
            discovered.add(module_info.name)
    return tuple(sorted(discovered))


def parse_hook_input(harness: str, raw: str | bytes | Mapping[str, Any]) -> Event:
    """Parse raw JSON text/bytes or a mapping into a normalized :class:`Event`."""
    if isinstance(raw, (str, bytes)):
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AdapterPayloadError(f"Invalid hook JSON payload: {exc}") from exc
        if not isinstance(decoded, dict):
            raise AdapterPayloadError("Hook JSON payload must be an object")
        payload: Mapping[str, Any] = decoded
    elif isinstance(raw, Mapping):
        payload = raw
    else:
        raise AdapterPayloadError(f"Unsupported hook payload type: {type(raw).__name__}")
    return get_adapter(harness).parse_event(payload)


def encode_allow(harness: str) -> HookOutput:
    """Encode an allow decision using the adapter for ``harness``."""
    return get_adapter(harness).encode_allow()


def encode_block(harness: str, reason: str) -> HookOutput:
    """Encode a block decision using the adapter for ``harness``."""
    return get_adapter(harness).encode_block(reason)


def encode_rewrite(
    harness: str,
    original_input: Mapping[str, Any],
    rewritten_command: str,
) -> HookOutput:
    """Encode a PreToolUse command rewrite using the adapter for ``harness``."""
    return get_adapter(harness).encode_rewrite(original_input, rewritten_command)


__all__ = [
    "AdapterError",
    "AdapterNotImplementedError",
    "AdapterPayloadError",
    "BaseAdapter",
    "HarnessAdapter",
    "KNOWN_HARNESSES",
    "available_harnesses",
    "clear_adapters",
    "encode_allow",
    "encode_block",
    "encode_rewrite",
    "get_adapter",
    "parse_hook_input",
    "register_adapter",
    "unregister_adapter",
    "UnknownHarnessError",
]
