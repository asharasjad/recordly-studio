"""X (Twitter) through the official X API v2. Turned on only when X_BEARER_TOKEN is set.

No scraping and no logged-in sessions: those break X's terms. Until a token is configured,
the research agent works from GitHub, Hugging Face and web search, and says so in the pack.
"""
from __future__ import annotations

from anthropic import beta_tool

from .http import clip, get_json

API = "https://api.x.com/2"


def available(cfg) -> bool:
    return bool(cfg.x_bearer_token)


def tools(cfg) -> list:
    headers = {"Authorization": f"Bearer {cfg.x_bearer_token}"}

    @beta_tool
    def x_search(query: str, min_likes: int = 500, max_results: int = 50) -> str:
        """Search recent X posts (last 7 days) and return the most-liked ones with their links.

        Args:
            query: X search query, e.g. "(hacked OR breach) lang:en -is:retweet".
            min_likes: Drop posts with fewer likes than this.
            max_results: Posts to fetch before filtering, 10 to 100.
        """
        data = get_json(f"{API}/tweets/search/recent", {
            "query": query, "max_results": max(10, min(max_results, 100)), "sort_order": "relevancy",
            "tweet.fields": "created_at,public_metrics,author_id,entities",
            "expansions": "author_id", "user.fields": "username",
        }, headers)
        users = {u["id"]: u["username"] for u in data.get("includes", {}).get("users", [])}
        rows = []
        for t in data.get("data", []):
            pm = t.get("public_metrics", {})
            if pm.get("like_count", 0) < min_likes:
                continue
            user = users.get(t.get("author_id"), "unknown")
            links = [u.get("expanded_url") for u in t.get("entities", {}).get("urls", []) if u.get("expanded_url")]
            rows.append((pm.get("like_count", 0),
                         f"{pm.get('like_count', 0)} likes · {pm.get('impression_count', '?')} views · @{user} · "
                         f"{t.get('created_at', '')[:16]} · {clip(t.get('text'), 240)} · "
                         f"https://x.com/{user}/status/{t['id']}" + (f" · links: {', '.join(links[:3])}" if links else "")))
        rows.sort(reverse=True)
        return "\n".join(r for _, r in rows) or "no posts above the like threshold"

    return [x_search]
