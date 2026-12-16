"""Server-side discovery of public X posts when browser search is unavailable."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
import hashlib
import html
import json
import os
import re
import tempfile
import time
import urllib.request

CACHE = Path.home()/".cache/recordly/public-x"
FEED = "https://raw.githubusercontent.com/zarazhangrui/follow-builders/{}/feed-x.json"
HISTORY = "https://api.github.com/repos/zarazhangrui/follow-builders/commits?path=feed-x.json&per_page=8"
POST = re.compile(r"https://(?:www\.)?(?:twitter|x)\.com/(\w{1,15})/status/(\d{15,21})/?(?:[?#].*)?",re.ASCII|re.I)
WEEK = 7*86400


def read(url, ttl):
    CACHE.mkdir(mode=0o700,parents=True,exist_ok=True)
    key = CACHE/hashlib.sha256(url.encode()).hexdigest()
    try:
        if time.time()-key.stat().st_mtime < ttl:
            return json.loads(key.read_bytes())
    except (OSError,ValueError):
        pass
    with urllib.request.urlopen(url,timeout=6) as res:
        raw=res.read(2000001)
    if len(raw)>2000000:
        raise ValueError("oversize")
    obj=json.loads(raw)
    with tempfile.NamedTemporaryFile(dir=CACHE,delete=False) as f:
        f.write(raw)
    os.replace(f.name,key)
    return obj


def timestamp(pid):
    return ((int(pid)>>22)+1288834974657)/1000


def recent(pid):
    return -60 <= time.time()-timestamp(pid) <= WEEK


def verified(url):
    match=POST.fullmatch(url)
    if not match or not recent(match[2]):
        return None
    canonical="https://x.com/"+match[1]+"/status/"+match[2]
    try:
        result=read("https://publish.x.com/oembed?"+urlencode({"url":canonical,"omit_script":"true"}),1800)
        actual=POST.fullmatch(result["url"])
        if not actual or actual[2]!=match[2] or actual[1].lower()!=match[1].lower():
            return None
        body=re.search(r"<p\b[^>]*>(.*?)</p>",result["html"],re.S)
        if not body:
            return None
        text=html.unescape(re.sub("<[^>]*>"," ",body[1]))
        return dict(url=canonical,author=result["author_name"]+" @"+match[1],
                    time=datetime.fromtimestamp(timestamp(match[2]),timezone.utc).isoformat(),
                    text=" ".join(text.split())[:1600],stats="unknown",has_media="pic.twitter.com/" in text)
    except (ValueError,KeyError,TypeError,OSError):
        return None


def feed(ref):
    try:
        data=read(FEED.format(ref),1800 if ref=="main" else WEEK)
        return [(post,data.get("generatedAt","")) for author in data["x"] for post in author["tweets"]]
    except (OSError,ValueError,KeyError,TypeError):
        return []


def candidates():
    refs=["main"]
    try:
        shas=[c["sha"] for c in read(HISTORY,3600) if re.fullmatch("[a-f0-9]{40}",c["sha"])]
        refs.extend(shas[:8])
    except (OSError,KeyError,TypeError,ValueError):
        pass
    seen=set()
    with ThreadPoolExecutor(4) as pool:
        for rows in pool.map(feed,refs):
            for post,asof in rows:
                if not isinstance(post,dict): continue
                match=POST.fullmatch(str(post.get("url","")))
                if not match or match[2] in seen or not recent(match[2]): continue
                seen.add(match[2])
                yield post,match[2],asof


def matches(query,author,body):
    def norm(s):
        return " ".join(re.findall(r"\w+",s.casefold()))
    def contains(word,text):
        term=norm(word)
        return bool(term) and (" "+term+" " in " "+norm(text)+" " or
                               (len(term)>4 and term.replace(" ","") in norm(text).replace(" ","")))
    for group in re.split(r"\s+OR\s+",query,flags=re.I):
        if re.fullmatch(r"[\w ]+",group) and contains(group,author+" "+body): return True
        fields=re.findall(r'"[^"]+"|\S+',group)
        if not fields: continue
        for word in fields:
            if word=="*": continue
            if word.lower().startswith("from:"):
                if author.casefold()!=word[5:].lstrip("@").casefold(): break
            elif word.startswith("-"):
                if contains(word[1:],body): break
            elif not contains(word,author+" "+body): break
        else: return True
    return False


def search(query,latest=False,limit=12):
    if POST.fullmatch(query):
        row=verified(query)
        return [row] if row else []
    now=time.time()
    def score(item):
        post,pid,asof=item
        likes,reposts,_=snapshot(post,pid,asof,now)
        return timestamp(pid) if latest else (weight(pid,now,likes,reposts),timestamp(pid))
    def relevant(url,text):
        return matches(query,POST.fullmatch(url)[1],text)
    hits=[x for x in candidates() if fresh(x[1],now) and relevant(x[0]["url"],str(x[0].get("text","")))]
    def check(item):
        post,pid,asof=item
        row=verified(post["url"])
        if not row or not relevant(row["url"],row["text"]): return None
        row["snapshot"]=snapshot(post,pid,asof,now)
        if row["snapshot"][2]:
            row["stats"]=f"Follow Builders snapshot {asof}: {post['likes']} likes, {post['retweets']} reposts. Views unknown."
        return row
    with ThreadPoolExecutor(3) as pool:
        return [r for r in pool.map(check,sorted(hits,key=score,reverse=True)[:limit+3]) if r][:limit]


def cooling():
    try:
        return time.time()-(CACHE/"browser-offline").stat().st_mtime < 6*3600
    except OSError:
        return False


def cooldown():
    CACHE.mkdir(mode=0o700,parents=True,exist_ok=True)
    (CACHE/"browser-offline").touch()


def fresh(pid, now):
    return 0 <= now - timestamp(pid) <= 48*3600


def weight(pid, now, likes, reposts):
    hours = (now - timestamp(pid))/3600
    return (likes + 3*reposts)/(hours+8)**1.35 if fresh(pid, now) else 0


def snapshot(post, pid, asof, now):
    try:
        dt = datetime.fromisoformat(asof.replace("Z", "+00:00"))
        if dt.tzinfo and timestamp(pid) <= dt.timestamp() <= now and all(
                type(post.get(k)) is int and post[k]>=0 for k in ("likes","retweets")):
            return post["likes"], post["retweets"], dt.timestamp()
    except (ValueError, TypeError, AttributeError, OverflowError):
        pass
    return 0, 0, None


def receipts():
    return CACHE/"observations"/hashlib.sha256(str(Path.cwd()).encode()).hexdigest()


def remember(row, browser=False):
    match = POST.fullmatch(row["url"])
    now = time.time()
    if not match or not fresh(match[2],now):
        return False
    likes, reposts, seen = row.get("snapshot", (0,0,None))
    if browser:
        counts = {key.lower():int(n.replace(",","")) for n,key in re.findall(
            r"(?<![.\d])([0-9][0-9,]*)\s+(like|repost|retweet)s?\b", row.get("stats") or "",re.I)}
        if counts:
            likes, reposts, seen = counts.get("like",0), counts.get("repost",counts.get("retweet",0)), now
            # X can omit one counter. Never display an omitted count as measured.
            if "like" not in counts: likes = None
            if not {"retweet","repost"} & counts.keys(): reposts = None
    folder = receipts()
    folder.mkdir(parents=True,exist_ok=True)
    path = folder/match[2]
    if path.exists():
        previous=json.loads(path.read_text())
        if previous[0]!=match[1].lower(): return False
        if (previous[-1] or 0)>=(seen or 0) or (previous[2] is not None and previous[-1] and reposts is None):
            return True
    with tempfile.NamedTemporaryFile(mode="w",dir=folder,delete=False) as tmp:
        json.dump([match[1].lower(),likes,reposts,seen],tmp)
    os.replace(tmp.name,path)
    return True


def rank(stories):
    now = time.time()
    folder = receipts()
    used = {}
    groups = {}
    coverage = []
    measured = today = 0
    def label(t):
        return datetime.fromtimestamp(t,timezone.utc).strftime("%d %b %H:%M UTC")
    for i,story in enumerate(stories):
        authors = {}
        ids = set()
        for src in story["sources"]:
            match = POST.fullmatch(src["url"])
            if not match or not fresh(match[2],now): continue
            author,pid = match[1].lower(),match[2]
            path = folder/pid
            if not path.exists(): continue
            handle,likes,reposts,seen = json.loads(path.read_text())
            if handle != author: continue
            if used.setdefault(pid,i) != i:
                raise SystemExit("Replace the repeated X post across stories: "+src["url"])
            ids.add(pid)
            if not seen or not timestamp(pid)<=seen<=now: continue
            score = weight(pid, now, likes or 0, reposts or 0)
            if score > authors.get(author,(0,))[0]:
                authors[author] = (score,pid,likes,reposts,seen,author)
        coverage.append(len(ids))
        signals = sorted(authors.values(),reverse=True)
        score = 0
        if signals:
            measured += 1
            today += any(now-timestamp(s[1])<=86400 for s in signals)
            score,pid,likes,reposts,seen,author = signals[0]
            score += .25*sum(s[0] for s in signals[1:3])
            story["traction"] = (f"X @{author} · posted {label(timestamp(pid))} · "
                f"{'≈' if reposts is None else ''}{likes if likes is not None else '?'} likes, {reposts if reposts is not None else '?'} reposts "
                f"as of {label(seen)} · {len(signals)} account{'s' if len(signals)!=1 else ''} with engagement")
        else:
            flags = story.setdefault("flags",[])
            if "THIN" not in flags: flags.append("THIN")
            story["traction"] = "No positive X engagement verified on posts from the last 48h."
        groups.setdefault(story["category"],[]).append((score,story))
    def order(pair):
        score, story = pair
        return (not score, bool(story.get("flags")), -score)
    stories[:] = [story for group in groups.values() for _,story in sorted(group,key=order)]
    return coverage,measured,today


def like_count(value):
    match = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?([KMB]?)", value.strip().upper())
    if not match or (match[2] and not match[3]):
        return None
    return round(float(match[1].replace(",","")+(match[2] or ""))*1000**{"":0,"K":1,"M":2,"B":3}[match[3]])


def public_links(urls):
    """Check the public author and post first. Only read like labels for recent posts."""
    with ThreadPoolExecutor(3) as pool:
        rows=[row for row in pool.map(verified,dict.fromkeys(urls)) if row]
    current=[row for row in rows if fresh(POST.fullmatch(row["url"])[2],time.time())]
    if not current: return rows
    try:
        import asyncio
        from playwright.async_api import async_playwright
        async def read_label(ctx,row):
            pid=POST.fullmatch(row["url"])[2]
            page=await ctx.new_page()
            try:
                await page.goto(f"https://platform.twitter.com/embed/Tweet.html?id={pid}&theme=dark&dnt=true&lang=en",
                                wait_until="domcontentloaded",timeout=12000)
                article=page.locator("article").first
                href=await article.locator("a:has(time)").first.get_attribute("href",timeout=6000)
                target=POST.fullmatch(href or "")
                if not target or target[2]!=pid: return
                label=await article.locator('a[href*="/intent/like"]').first.inner_text(timeout=3000)
                count=like_count(label)
                if count is None: return
                row["snapshot"]=(count,None,time.time())
                row["stats"]=f"Public X embed · {label} likes (displayed), reposts unknown"
            except Exception:
                pass  # A missing counter is unknown, never a fabricated zero.
            finally:
                await page.close()
        async def collect():
            async with async_playwright() as p:
                browser=await p.chromium.launch()
                ctx=await browser.new_context(locale="en-US")
                for i in range(0,len(current),3):
                    await asyncio.gather(*(read_label(ctx,row) for row in current[i:i+3]))
                await browser.close()
        asyncio.run(collect())
    except Exception:
        pass
    return rows


if __name__=="__main__":
    import sys
    print(json.dumps(public_links(sys.argv[1:])))
