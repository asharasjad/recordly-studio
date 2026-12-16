"""Read-only Agent Reach search for the Recordly runner."""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import time
import xpublic

ROOT = Path.home()/".local/share/recordly-reach"


def cli():
    """The server install first, then Agent Reach as installed on a laptop."""
    for path in (ROOT/"venv/bin/agent-reach", shutil.which("agent-reach"), Path.home()/".local/bin/agent-reach"):
        if path and Path(path).exists():
            return Path(path)
    return None
STOP = {"NEED_LOGIN", "NEED_SETUP", "PLATFORM_BLOCKED", "RATE_LIMITED", "BUSY",
        "UPSTREAM_BROKEN", "TIMEOUT", "INVALID_RESPONSE"}


def number(value):
    if type(value) is int and value>=0:
        return value
    if isinstance(value,str) and re.fullmatch("[0-9]{1,18}",value):
        return int(value)
    return None


def normalize(items, latest=False):
    now=time.time()
    posts={}
    for item in items:
        raw=item.get("raw") or {}
        link=xpublic.POST.fullmatch(str(raw.get("url") or item.get("url") or ""))
        if not link or not xpublic.fresh(link[2],now): continue
        pid=link[2]
        if str(raw.get("id",pid))!=pid: continue
        handle=str(raw.get("author") or item.get("author") or "").lstrip("@")
        if not re.fullmatch(r"[a-zA-Z0-9_]{1,15}",handle) or handle.lower()=="i": continue
        if link[1].lower() not in ("i",handle.lower()): continue
        body=str(raw.get("text") or item.get("text") or "").strip()
        if not body: continue
        likes=number(raw.get("likes"))
        reposts=number(raw.get("retweets",raw.get("reposts")))
        views=number(raw.get("views"))
        counts=", ".join(f"{n if n is not None else 'unknown'} {key}" for key,n in
                         (("likes",likes),("reposts",reposts),("views",views)))
        posts[pid]=dict(url=f"https://x.com/{handle}/status/{pid}",author="@"+handle,
            time=datetime.fromtimestamp(xpublic.timestamp(pid),timezone.utc).isoformat(),
            text=body[:1600],has_media=str(raw.get("has_media")).lower()=="true",
            views=views,
            stats="Agent Reach · "+counts,snapshot=(likes,reposts,now if likes or reposts else None))
    def key(pid):
        likes,reposts,_=posts[pid]["snapshot"]
        return (0 if latest else xpublic.weight(pid,now,likes or 0,reposts or 0),xpublic.timestamp(pid))
    return [posts[pid] for pid in sorted(posts,key=key,reverse=True)]


def search(query,latest=False,limit=25):
    """Logged-in X search through Agent Reach. Returns (posts, None) or ([], problem code)."""
    CLI=cli()
    if not CLI: return [],"NEED_SETUP"
    if query=="*":
        query="(AI OR LLM OR GPU OR GitHub OR cybersecurity) min_faves:100"
    since=datetime.fromtimestamp(time.time()-(86400 if latest else 172800),timezone.utc)
    query=f"{query} since:{since:%Y-%m-%d} -filter:retweets"+("" if "lang:" in query else " lang:en")
    env=os.environ.copy()
    env["PATH"]=str(CLI.parent)+":"+env.get("PATH","")
    libs=ROOT.parent/"recordly-x/libs/root/usr/lib/x86_64-linux-gnu"
    if libs.exists():
        env["LD_LIBRARY_PATH"]=str(ROOT/"libs/root/usr/lib/x86_64-linux-gnu")+":"+str(libs)+(":"+env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    try:
        res=subprocess.run([str(CLI),"twitter","search",query,"--limit",str(limit)],
                           env=env,text=True,capture_output=True,timeout=155)
        result=json.loads(res.stdout)
        if not result.get("ok"):
            code=(result.get("error") or {}).get("code")
            return [],code if code in STOP or code=="NOT_FOUND" else "UPSTREAM_BROKEN"
        if result.get("backend")!="opencli": return [],"NEED_SETUP"
        return normalize(result["items"],latest),None
    except subprocess.TimeoutExpired:
        return [],"TIMEOUT"
    except OSError:
        return [],"NEED_SETUP"
    except (ValueError,TypeError,KeyError,AttributeError):
        return [],"INVALID_RESPONSE"
