"""Data sources. Each source is a set of read-only functions the research agent can call.

Add a source by writing a module with `available(cfg) -> bool` and `tools(cfg) -> list`
(functions decorated with anthropic.beta_tool), then list it in SOURCES.
Web research (search and fetch) is built into Claude and needs no module here.
"""
from __future__ import annotations

from . import github, huggingface, x

SOURCES = {
    "github": github,
    "huggingface": huggingface,
    "x": x,
}


def enabled(cfg) -> dict[str, bool]:
    return {name: mod.available(cfg) for name, mod in SOURCES.items()}


def tools(cfg) -> list:
    out: list = []
    for mod in SOURCES.values():
        if mod.available(cfg):
            out.extend(mod.tools(cfg))
    return out
