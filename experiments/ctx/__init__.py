"""Experimental M1 shared-agent-context runner and shared event/adapter contracts."""

from __future__ import annotations

from experiments.ctx.adapters import (
    KNOWN_HARNESSES,
    AdapterError,
    AdapterNotImplementedError,
    AdapterPayloadError,
    BaseAdapter,
    HarnessAdapter,
    UnknownHarnessError,
    available_harnesses,
    encode_allow,
    encode_block,
    encode_rewrite,
    get_adapter,
    parse_hook_input,
    register_adapter,
    unregister_adapter,
)
from experiments.ctx.events import DecisionKind, Event, EventKind, HookOutput

__all__ = [
    "AdapterError",
    "AdapterNotImplementedError",
    "AdapterPayloadError",
    "BaseAdapter",
    "DecisionKind",
    "Event",
    "EventKind",
    "HarnessAdapter",
    "HookOutput",
    "KNOWN_HARNESSES",
    "UnknownHarnessError",
    "available_harnesses",
    "encode_allow",
    "encode_block",
    "encode_rewrite",
    "get_adapter",
    "parse_hook_input",
    "register_adapter",
    "unregister_adapter",
]
