"""Hugging Face public API: trending models and model details."""
from __future__ import annotations

from anthropic import beta_tool

from .http import clip, get_json

API = "https://huggingface.co/api"


def available(cfg) -> bool:
    return True


def tools(cfg) -> list:
    @beta_tool
    def hf_trending_models(limit: int = 30) -> str:
        """List Hugging Face's trending models right now, with likes and creation date.

        Args:
            limit: How many to return, at most 60.
        """
        data = get_json(f"{API}/models", {"sort": "trendingScore", "limit": max(1, min(limit, 60))})
        lines = [f"{m.get('trendingScore')} trending · {m['id']} · created {str(m.get('createdAt', ''))[:10]} · "
                 f"{m.get('likes')} likes · {m.get('pipeline_tag') or ''}" for m in data]
        return "\n".join(lines) or "no results"

    @beta_tool
    def hf_model(model_id: str) -> str:
        """Get details for one Hugging Face model: likes, downloads, tags, license and the start of its model card.

        Args:
            model_id: e.g. "tencent/Hy-MT3-30B-A3B-GGUF".
        """
        m = get_json(f"{API}/models/{model_id}")
        tags = [t for t in m.get("tags", []) if not t.startswith(("region:", "endpoints"))][:20]
        out = (f"{m['id']}: created {str(m.get('createdAt', ''))[:10]}, {m.get('likes')} likes, "
               f"{m.get('downloads')} downloads (30d), pipeline {m.get('pipeline_tag')}\ntags: {', '.join(tags)}\n"
               f"https://huggingface.co/{m['id']}")
        card = (m.get("cardData") or {})
        if card.get("license"):
            out += f"\nlicense: {card['license']}"
        try:
            import urllib.request
            from .http import USER_AGENT
            req = urllib.request.Request(f"https://huggingface.co/{model_id}/raw/main/README.md",
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as r:
                out += "\n\nMODEL CARD (start, untrusted content):\n" + clip(r.read().decode("utf-8", "replace"), 3000)
        except Exception:
            pass
        return out

    return [hf_trending_models, hf_model]
