"""Batch feedback: how posted batches did, and what to change in the next ones.

The runner copies reel results here daily and, every few days, asks Claude to look at the finished batches. This
file does everything that must not depend on Claude: matching reels to scripts, comparing them at the same age,
deciding which batches are ready, checking what may be suggested, and applying what the owner approves.

  /data/feedback.json          reel results (kept after a reel is deleted), kinds, the review clock
  /data/feedback-reviews.json  every review with its notes, suggestions and decisions
Approved rules live in the brain ("playbook"), approved mix changes in news.desk_mix, so every runner reads them.
"""
from __future__ import annotations

import random
import re
import statistics
import uuid
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any

from .brain import BrainStore
from .store import Store, channel_of

KINDS = ("hardware", "tool", "flaw", "game", "wildcard", "news")
AREAS = ("story", "hook", "script")
HOURS = (6, 24, 72)
READY_H = 72            # a batch is reviewed once its newest video is this old
RECENT_DAYS = 12        # older batches only count as background
MAX_BATCHES = 6         # per review; the rest wait for the next one
MIN_BATCH = 5           # matched videos; fewer is not a batch
POOL = 6                # batches that suggestions rest on
KIND_VIDEOS, KIND_BATCHES = 12, 3
MAX_SUGGESTIONS, MAX_SLOTS, KEEP_SLOTS, MAX_RULES = 3, 2, 2, 5
HIT = 10_000
LEASE_H = 3             # a review nobody has touched for this long can be picked up again
MAX_TRIES = 5


class Refused(ValueError):
    """The request can't be done; the text is for the owner."""


def when(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def median(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


# ---------- numbers ----------
def views_at(reel: dict, hours: float) -> int | None:
    """Views at an age, or None when no readings are close enough to tell."""
    born = when(reel["publishedAt"])
    points = [(0.0, 0.0)]
    for p in reel.get("early") or []:
        if p.get("views") is not None:
            points.append(((when(p["at"]) - born).total_seconds() / 3600, float(p["views"])))
    m, read = reel.get("metrics") or {}, reel.get("insightsAt") or reel.get("syncedAt")
    if m.get("views") is not None and read:
        points.append(((when(read) - born).total_seconds() / 3600, float(m["views"])))
    points.sort()
    before = [p for p in points if p[0] <= hours]
    after = [p for p in points if p[0] > hours]
    a = before[-1]
    if a[0] >= hours * 0.85:
        return round(a[1])
    if not after or after[0][0] > hours * 1.6 or a[0] < hours * 0.4:
        return None
    b = after[0]
    return round(a[1] + (b[1] - a[1]) * (hours - a[0]) / (b[0] - a[0]))


def gone_early(reel: dict) -> bool:
    return bool(reel.get("removedAt")) and when(reel["removedAt"]) - when(reel["publishedAt"]) < timedelta(hours=READY_H)


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def match(title: str, published: datetime, packs: list[dict], on_screen: str = "") -> tuple[str, dict] | None:
    """The pack and video a reel was made from: same caption (Scheduly keeps the first 100 characters), or the same
    text on screen when the caption was rewritten."""
    want, best = _words(title), (0.0, None)
    if len(want) < 15:
        return None
    for pack in packs:
        day = when(pack["date"][:10])
        if not -timedelta(days=1) <= published - day <= timedelta(days=10):
            continue
        for v in pack["videos"]:
            if not v.get("approved", True):
                continue
            have = _words(v.get("caption"))[: len(want)]
            score = 1.0 if have == want else SequenceMatcher(None, want, have, autojunk=False).ratio()
            hook = _words(v.get("hook"))
            if score < 0.8 and len(hook) >= 15 and hook in _words(on_screen):
                score = 0.8
            if score > best[0]:
                best = (score, (pack["date"], v))
    return best[1] if best[0] >= 0.8 else None


def usual_range(values: list[int], n: int) -> list[int] | None:
    """Where the median of n average videos lands 9 times out of 10: anything inside it can be luck."""
    if len(values) < 20 or not n:
        return None
    rnd = random.Random(7)
    got = sorted(statistics.median(rnd.choices(values, k=n)) for _ in range(1000))
    return [round(got[50]), round(got[949])]


def split_of(mix: dict[str, int]) -> dict[str, int]:
    """Story kinds as the categories the iPhone app shows."""
    n = {k: int(mix.get(k) or 0) for k in KINDS}
    return {"top": n["game"] + n["wildcard"], "hacks": n["flaw"], "repos": n["tool"], "models": 0, "workstation": n["hardware"]}


class Feedback:
    def __init__(self, store: Store, brain: BrainStore, now=lambda: datetime.now(timezone.utc)):
        self.store, self.brain, self.now = store, brain, now

    # ---------- storage ----------
    def data(self) -> dict[str, Any]:
        d = self.store._read("feedback.json", {})
        return {"reels": {}, "synced_at": None, "requested_at": None, "last_review_at": None, **d}

    def _save(self, d: dict) -> None:
        self.store._write(self.store.root / "feedback.json", d)

    def reviews(self) -> list[dict]:
        return self.store._read("feedback-reviews.json", [])

    def _save_review(self, review: dict) -> dict:
        review["touched_at"] = iso(self.now())
        rest = [r for r in self.reviews() if r["id"] != review["id"]]
        self.store._write(self.store.root / "feedback-reviews.json", sorted([review] + rest, key=lambda r: r["started_at"], reverse=True)[:200])
        return review

    def review(self, rid: str) -> dict:
        got = next((r for r in self.reviews() if r["id"] == rid), None)
        if not got:
            raise KeyError("No such review.")
        return got

    # ---------- daily copy ----------
    def sync(self, reels: list[dict]) -> dict:
        """Merges fresh numbers in. Reels that Scheduly no longer lists stay as they were last seen."""
        with self.store.lock:
            d = self.data()
            packs = [p for k in self.store.list_packs() if channel_of(k) == "ai" and (p := self.store.pack(k))]
            for r in reels:
                old = d["reels"].get(r["id"]) or {}
                new = {**old, **{k: v for k, v in r.items() if v is not None}}
                if len(old.get("early") or []) > len(r.get("early") or []):
                    new["early"] = old["early"]
                if not new.get("batch") and (hit := match(new.get("title", ""), when(new["publishedAt"]), packs, (new.get("looked") or {}).get("text_on_screen") or "")):
                    pack, v = hit
                    new.update(batch=pack, number=v["number"], headline=v.get("title") or "", hook=v.get("hook") or "",
                               lines=[b.get("say", "") for b in v.get("beats") or []])
                    if v.get("kind") in KINDS:
                        new["kind"] = v["kind"]
                d["reels"][r["id"]] = new
            d["synced_at"] = iso(self.now())
            self._save(d)
        return {"reels": len(d["reels"]), "matched": sum(bool(r.get("batch")) for r in d["reels"].values())}

    def _batches(self, d: dict) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in d["reels"].values():
            if r.get("batch"):
                out.setdefault(r["batch"], []).append(r)
        return {k: sorted(v, key=lambda r: r["publishedAt"]) for k, v in out.items() if len(v) >= MIN_BATCH}

    def _finished(self, batches: dict[str, list[dict]]) -> list[str]:
        """Batches whose newest video is old enough, oldest first."""
        limit = iso(self.now() - timedelta(hours=READY_H))
        ready = [(max(iso(when(r["publishedAt"])) for r in v), k) for k, v in batches.items()]
        return [k for last, k in sorted(ready) if last <= limit]

    def waiting(self) -> list[str]:
        d = self.data()
        batches = self._batches(d)
        seen = {b["name"] for r in self.reviews() if r["status"] != "failed" for b in r["batches"]}
        recent = self.now() - timedelta(days=RECENT_DAYS)
        return [k for k in self._finished(batches) if k not in seen and when(batches[k][-1]["publishedAt"]) >= recent][:MAX_BATCHES]

    # ---------- the clock ----------
    def settings(self) -> dict:
        s = self.brain.get_brain()["feedback"]
        return {"enabled": bool(s.get("enabled")), "every_days": max(1, min(int(s.get("every_days") or 3), 14))}

    def _open(self) -> dict | None:
        return next((r for r in self.reviews() if r["status"] == "working"), None)

    def status(self) -> dict:
        d, s, open_, waiting = self.data(), self.settings(), self._open(), self.waiting()
        last = d["last_review_at"]
        next_at = (when(last) + timedelta(days=s["every_days"])) if last else self.now()
        due = bool(d["requested_at"]) or (s["enabled"] and next_at <= self.now())
        return {**s, "synced_at": d["synced_at"], "requested": bool(d["requested_at"]), "last_review_at": last,
                "next_at": iso(next_at) if s["enabled"] else None, "waiting": waiting, "working": bool(open_),
                "due": bool(open_) and self._free(open_) or (not open_ and due and bool(waiting))}

    def _free(self, review: dict) -> bool:
        return self.now() >= when(review.get("retry_at") or iso(when(review["touched_at"]) + timedelta(hours=LEASE_H)))

    def request(self) -> dict:
        if self._open():
            raise Refused("A review is already being made.")
        if self.data()["synced_at"] and not self.waiting():
            raise Refused("No new batch is three days old yet, so there is nothing to review.")
        with self.store.lock:
            self._save({**self.data(), "requested_at": iso(self.now())})
        return self.status()

    # ---------- one review ----------
    def start(self) -> dict | None:
        """The next piece of review work for the runner, or None. A review that stopped halfway is handed out again."""
        with self.store.lock:
            open_ = self._open()
            if open_:
                if not self._free(open_):
                    return None
                open_.pop("retry_at", None)
                self._save_review(open_)
                return self.work(open_["id"])
            if not self.status()["due"]:
                return None
            names = self.waiting()
            now = iso(self.now())
            review = {"id": uuid.uuid4().hex[:10], "started_at": now, "touched_at": now, "status": "working", "tries": 0,
                      "batches": [{"name": n} for n in names], "notes": {}, "suggestions": []}
            self._save({**self.data(), "requested_at": None, "last_review_at": now})
            self._save_review(review)
            return self.work(review["id"])

    def _numbers(self, r: dict, usual: dict) -> dict:
        m = r.get("metrics") or {}
        at = {f"views_{h}h": views_at(r, h) for h in HOURS}
        views = m.get("views") or 0
        v72, u72 = at["views_72h"], usual.get("views_72h")
        return {**at, "views_now": m.get("views"), "vs_usual": round(v72 / u72, 2) if v72 is not None and u72 else None,
                "stayed_past_start": m.get("hookRate"), "watch_seconds": m.get("avgViewSec"), "length_seconds": r.get("durationSec"),
                "saves": m.get("saves"), "sends": m.get("shares"),
                "saves_per_1000": round(1000 * (m.get("saves") or 0) / views, 1) if views else None,
                "sends_per_1000": round(1000 * (m.get("shares") or 0) / views, 1) if views else None}

    def _usual(self, d: dict, names: list[str]) -> tuple[dict, list[int]]:
        """What an ordinary video got at the same age: the reels of the three weeks before these batches."""
        first = min((when(r["publishedAt"]) for r in d["reels"].values() if r.get("batch") in names), default=self.now())
        others = [r for r in d["reels"].values() if r.get("batch") not in names]
        old = [r for r in others if first - timedelta(days=21) <= when(r["publishedAt"]) < first]
        if sum(views_at(r, 72) is not None for r in old) < 20:
            old = others
        v72 = [v for r in old if (v := views_at(r, 72)) is not None]
        out = {f"views_{h}h": median([views_at(r, h) for r in old]) for h in HOURS}
        nums = [self._numbers(r, {}) for r in old]
        for k in ("stayed_past_start", "watch_seconds", "saves_per_1000", "sends_per_1000"):
            out[k] = median([n[k] for n in nums])
        return {**out, "videos": len(v72)}, v72

    def _kinds(self, d: dict, pool: list[str]) -> dict[str, dict]:
        out = {}
        for kind in KINDS:
            rs = [r for r in d["reels"].values() if r.get("batch") in pool and r.get("kind") == kind and not gone_early(r)]
            got = [(r, v) for r in rs if (v := views_at(r, 72)) is not None]
            if got:
                out[kind] = {"videos": len(got), "batches": len({r["batch"] for r, _ in got}), "median_views_72h": round(median([v for _, v in got])),
                             "share_over_10k": round(sum(v > HIT for _, v in got) / len(got), 2)}
        return out

    def _swaps(self, kinds: dict, mix: dict) -> list[dict]:
        """Mix changes the numbers allow: enough videos of both kinds, and both measures point the same way."""
        ok = {k: s for k, s in kinds.items() if k in mix and k != "wildcard" and s["videos"] >= KIND_VIDEOS and s["batches"] >= KIND_BATCHES}
        return [{"from": a, "to": b, "max_slots": min(MAX_SLOTS, int(mix[a]) - KEEP_SLOTS)} for a in ok for b in ok
                if ok[b]["median_views_72h"] > 1.15 * ok[a]["median_views_72h"] and ok[b]["share_over_10k"] > ok[a]["share_over_10k"]
                and int(mix[a]) > KEEP_SLOTS]

    def _rules(self, d: dict, finished: list[str], batches: dict) -> list[dict]:
        """How batches made after each approved rule did."""
        out = []
        for rule in self.active_rules():
            after = [n for n in finished if n[:10] > rule["approved_at"][:10]]
            views = [v for n in after for r in batches[n] if (v := views_at(r, 72)) is not None]
            before = [v for n in finished if n not in after for r in batches[n] if (v := views_at(r, 72)) is not None]
            out.append({**{k: rule[k] for k in ("id", "area", "text", "approved_at")}, "batches_since": len(after),
                        "can_judge": len(after) >= 2, "median_since": median(views), "median_before": median(before[-100:])})
        return out

    def work(self, rid: str) -> dict:
        """Everything a review is made from. The runner passes it to Claude; the page shows the same numbers."""
        review, d = self.review(rid), self.data()
        batches = self._batches(d)
        names = [b["name"] for b in review["batches"] if b["name"] in batches]
        finished = self._finished(batches)
        last = max((finished.index(n) for n in names if n in finished), default=len(finished) - 1)
        pool = finished[: last + 1][-max(POOL, len(names)):]
        usual, v72 = self._usual(d, names)
        mix = {k: int(n) for k, n in self.brain.get_brain()["news"]["desk_mix"].items()}
        kinds = self._kinds(d, pool)
        out = []
        for n in names:
            videos = []
            for r in batches[n]:
                early = gone_early(r)
                videos.append({"id": r["id"], "number": r.get("number"), "title": r.get("headline") or r["title"], "hook": r.get("hook"),
                               "lines": r.get("lines") or [], "kind": r.get("kind"), "published_at": r["publishedAt"], "link": r.get("permalink"),
                               "looked": r.get("looked"), "removed_early": early, **self._numbers(r, usual)})
            scored = [v["views_72h"] for v in videos if v["views_72h"] is not None and not v["removed_early"]]
            med, span = median(scored), usual_range(v72, len(scored))
            out.append({"name": n, "videos": videos, "scored": len(scored), "median_views_72h": med, "over_10k": sum(v > HIT for v in scored),
                        "usual_range": span, "verdict": None if med is None or not span else "better" if med > span[1] else "worse" if med < span[0] else "usual"})
        unlabelled = [{"id": r["id"], "title": r.get("headline") or r["title"], "lines": (r.get("lines") or [])[:2]}
                      for n in pool for r in batches[n] if not r.get("kind")]
        return {"review": {k: review[k] for k in ("id", "status", "notes", "started_at")}, "usual": usual, "batches": out, "pool": pool, "kinds": kinds,
                "mix": mix, "allowed_swaps": self._swaps(kinds, mix), "rules": self._rules(d, finished, batches), "unlabelled": unlabelled}

    def _working(self, rid: str) -> dict:
        review = self.review(rid)
        if review["status"] != "working":
            raise Refused("This review is already finished.")
        return review

    def label(self, rid: str, kinds: dict[str, str]) -> dict:
        with self.store.lock:
            self._save_review(self._working(rid))
            d = self.data()
            for i, kind in kinds.items():
                if i in d["reels"] and kind in KINDS and not d["reels"][i].get("kind"):
                    d["reels"][i]["kind"] = kind
            self._save(d)
        return self.work(rid)

    def note(self, rid: str, notes: dict[str, dict]) -> dict:
        with self.store.lock:
            review = self._working(rid)
            known = {v["id"] for b in self.work(rid)["batches"] for v in b["videos"]}
            for i, n in notes.items():
                worked, didnt = str(n.get("worked") or "").strip()[:400], str(n.get("didnt") or "").strip()[:400]
                if i in known and (worked or didnt):
                    review["notes"][i] = {"worked": worked, "didnt": didnt}
            self._save_review(review)
        return {"notes": len(review["notes"])}

    def _missing(self, work: dict) -> list[str]:
        return [v["title"] for b in work["batches"] for v in b["videos"] if not v["removed_early"] and v["id"] not in work["review"]["notes"]]

    def _check(self, s: dict, work: dict, seen: set[str]) -> dict:
        """One suggestion from Claude, made safe. Raises Refused when the numbers or the limits don't allow it."""
        kind = s.get("type")
        if kind in seen:
            raise Refused(f"only one {kind} suggestion per review")
        out = {"type": kind, "why": str(s.get("why") or "").strip()[:600], "status": "open"}
        if not out["why"]:
            raise Refused("no reason given")
        if kind == "mix":
            swap = next((x for x in work["allowed_swaps"] if (x["from"], x["to"]) == (s.get("from"), s.get("to"))), None)
            slots = int(s.get("slots") or 0)
            if not swap or not 1 <= slots <= swap["max_slots"]:
                raise Refused("the numbers don't support this mix change")
            k = work["kinds"]
            return {**out, "from": swap["from"], "to": swap["to"], "slots": slots, "evidence": {swap["from"]: k[swap["from"]], swap["to"]: k[swap["to"]]}}
        if kind == "drop_rule":
            rule = next((r for r in work["rules"] if r["id"] == s.get("rule_id")), None)
            if not rule or not rule["can_judge"]:
                raise Refused("this rule can't be judged yet")
            return {**out, "rule_id": rule["id"], "text": rule["text"], "area": rule["area"]}
        if kind not in AREAS:
            raise Refused(f"unknown type {kind!r}")
        text = " ".join(str(s.get("rule") or "").split())
        if not 15 <= len(text) <= 300:
            raise Refused("a rule needs 15 to 300 characters")
        if sum(r["area"] == kind for r in work["rules"]) >= MAX_RULES:
            raise Refused(f"there are already {MAX_RULES} {kind} rules")
        where = {v["id"]: (b["name"], v) for b in work["batches"] for v in b["videos"] if v["views_72h"] is not None and not v["removed_early"]}
        proof = list(dict.fromkeys(i for i in s.get("videos") or [] if i in where))
        if len(proof) < 4 or (len(work["batches"]) > 1 and len({where[i][0] for i in proof}) < 2):
            raise Refused("a rule needs at least 4 videos from 2 batches behind it")
        return {**out, "text": text, "area": kind, "evidence": [{"batch": where[i][0], "id": i, "title": where[i][1]["title"], "views_72h": where[i][1]["views_72h"]} for i in proof[:12]]}

    def finish(self, rid: str, result: dict) -> dict:
        """Stores Claude's conclusions. Suggestions that break a limit are left out and listed under "refused"."""
        with self.store.lock:
            review = self._working(rid)
            work = self.work(rid)
            if missing := self._missing(work):
                raise Refused(f"{len(missing)} videos have no note yet: " + "; ".join(missing[:3]))
            clean = lambda key: [str(x).strip()[:400] for x in result.get(key) or [] if str(x).strip()][:5]   # noqa: E731
            good, refused, seen = [], [], set()
            for s in result.get("suggestions") or []:
                try:
                    if len(good) >= MAX_SUGGESTIONS:
                        raise Refused("only three suggestions per review")
                    s = self._check(s, work, seen)
                    seen.add(s["type"])
                    good.append({"id": f"s{len(good) + 1}", **s})
                except (Refused, TypeError, ValueError) as e:
                    refused.append(str(e))
            review.update(status="done", finished_at=iso(self.now()), summary=str(result.get("summary") or "").strip()[:800], worked=clean("worked"),
                          didnt=clean("didnt"), suggestions=good, refused=refused, usual=work["usual"], kinds=work["kinds"], pool=work["pool"],
                          rules=work["rules"], batches=[{**b, "videos": [{k: v for k, v in x.items() if k not in ("lines", "looked")} for x in b["videos"]]} for b in work["batches"]])
            return self._save_review(review)

    def fail(self, rid: str, error: str) -> dict:
        with self.store.lock:
            review = self._working(rid)
            review["tries"] += 1
            review["error"] = error[:300]
            if review["tries"] >= MAX_TRIES:
                review["status"] = "failed"
            else:
                review["retry_at"] = iso(self.now() + timedelta(hours=1))
            return self._save_review(review)

    # ---------- the owner's decisions ----------
    def active_rules(self) -> list[dict]:
        return self.brain.get_brain()["playbook"]["rules"]

    def _set_rules(self, rules: list[dict]) -> None:
        self.brain.save_brain({"playbook": {"rules": rules}})

    def _move(self, a: str, b: str, slots: int) -> None:
        news = self.brain.get_brain()["news"]
        mix = {k: int(n) for k, n in news["desk_mix"].items()}
        if mix.get(a, 0) - slots < (KEEP_SLOTS if a != "wildcard" else 1):
            raise Refused(f"The mix has only {mix.get(a, 0)} {a} stories now, so this change no longer fits.")
        # Numbers the phone may still have saved from before this change keep meaning "the standard mix".
        past = [list(split_of(mix).values())] + [p for p in news.get("past_splits") or [] if p != list(split_of(mix).values())]
        mix[a] -= slots
        mix[b] = mix.get(b, 0) + slots
        self.brain.save_brain({"news": {"desk_mix": mix, "ai_split": split_of(mix), "past_splits": past[:30]}})

    def decide(self, rid: str, sid: str, action: str, text: str = "") -> dict:
        with self.store.lock:
            review = self.review(rid)
            s = next((x for x in review["suggestions"] if x["id"] == sid), None)
            if not s:
                raise KeyError("No such suggestion.")
            if action == "skip" and s["status"] == "open":
                s["status"] = "skipped"
            elif action == "approve" and s["status"] in ("open", "skipped", "undone"):
                if s["type"] == "mix":
                    self._move(s["from"], s["to"], s["slots"])
                elif s["type"] == "drop_rule":
                    rules = self.active_rules()
                    s["dropped"] = next((r for r in rules if r["id"] == s["rule_id"]), None)
                    self._set_rules([r for r in rules if r["id"] != s["rule_id"]])
                else:
                    text = " ".join((text or s["text"]).split())
                    if not 5 <= len(text) <= 300:
                        raise Refused("A rule needs 5 to 300 characters.")
                    if text != s["text"]:
                        s.setdefault("suggested_text", s["text"])
                        s["text"] = text
                    s["rule_id"] = uuid.uuid4().hex[:8]
                    self._set_rules(self.active_rules() + [{"id": s["rule_id"], "area": s["area"], "text": text, "approved_at": iso(self.now()), "review": rid, "suggestion": sid}])
                s["status"] = "approved"
            elif action == "undo" and s["status"] in ("approved", "skipped"):
                if s["status"] == "approved":
                    if s["type"] == "mix":
                        self._move(s["to"], s["from"], s["slots"])
                    elif s["type"] == "drop_rule":
                        if s.get("dropped"):
                            self._set_rules(self.active_rules() + [s["dropped"]])
                    else:
                        self._set_rules([r for r in self.active_rules() if r["id"] != s["rule_id"]])
                s["status"] = "undone" if s["status"] == "approved" else "open"
            else:
                raise Refused(f"This suggestion is already {s['status']}.")
            s["decided_at"] = iso(self.now())
            self._save_review(review)
            return self.page()

    def page(self) -> dict:
        news = self.brain.get_brain()["news"]
        return {"status": self.status(), "reviews": self.reviews(), "rules": self.active_rules(), "mix": news["desk_mix"]}
