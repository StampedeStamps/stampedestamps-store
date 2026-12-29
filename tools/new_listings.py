"""Find listings with no story, fact box or photo, and add checked drafts for them.

    python tools/new_listings.py find                 # JSON list of listings missing something; stderr says what it
                                                      # read and proves the check works (exit 1: do not believe it)
    python tools/new_listings.py check drafts.json    # lint only; exit 1 and write nothing if any draft fails
    python tools/new_listings.py apply drafts.json    # lint, then append to data/stories.csv and data/about.csv
    python tools/new_listings.py photo ITEM URL       # save an i.ebayimg.com photo and record it

drafts.json is a list of {"title", "headline", "story", "sources": [url], "about": [[label, value]],
"about_sources": [url]}. "title" is the exact listing title. Leave out the story keys or the about keys for a
listing that already has that part. Standard library only; run python build.py after apply or photo.
"""
import csv
import datetime
import io
import json
import os
import re
import sys
import urllib.request
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import build  # noqa: E402

BANNED = re.compile(r"\$|\b(price[sd]?|pricing|value[sd]?|valuable|valuation|worth|rare|rarely|rarer|rarest|rarity|"
                    r"scarce|scarcer|scarcity|invest\w*|condition\w*|grade[sd]?|grading)\b", re.I)
# Official, museum, university and encyclopedia hosts only: no dealer or marketplace can match.
HOSTS = ("wikipedia.org", "si.edu", "usps.com", "uspostalbulletins.com", ".gov", ".edu")
PHOTO_HOST = "i.ebayimg.com"


def data(name):
    return os.path.join(HERE, "data", name)


def find(stories=None):
    listings, imgs = build.load()[:2]
    issues, about = build.load_issues(), build.load_about()
    stories = build.load_stories() if stories is None else stories
    out, seen = [], set()
    for r in listings:
        title = r["title"]
        need = []
        if title not in seen:
            if not build.story_box(title, stories):
                need.append("story")
            if not (build.issue_box(title, issues) or build.about_box(title, about)):
                need.append("about")
        if r["item"] not in imgs:
            need.append("photo")
        seen.add(title)
        if need:
            out.append({"item": r["item"], "title": title, "category": r["category"], "url": r["ebay_url"], "need": need})
    return out


def self_check(today=None):
    """(ok, lines): what find() read, and proof that it can find. With every story hidden in memory it must name each
    distinct title; an empty or unreadable listings file would otherwise look the same as nothing to do."""
    listings, imgs, meta = build.load()
    titles = {r["title"] for r in listings}
    named = {r["title"] for r in find(stories={}) if "story" in r["need"]}
    ok = bool(titles) and named == titles
    as_of = meta.get("as_of") or "unknown"
    lines = [f"READ: {len(listings)} listings, {sum(r['item'] in imgs for r in listings)} with a photo, report date {as_of}",
             f"SELF-TEST {'PASS' if ok else 'FAIL'}: with every story hidden, {len(named)} of {len(titles)} titles named"]
    yesterday = (today or datetime.date.today()) - datetime.timedelta(days=1)
    if as_of < yesterday.isoformat() or as_of == "unknown":
        lines.append(f"INPUT STALE: data/feed_meta.json is from {as_of}")
    return ok, lines


def allowed_source(url):
    u = urlparse(url)
    host = (u.hostname or "").lower()
    return u.scheme in ("http", "https") and any(
        host.endswith(h) if h.startswith(".") else host == h or host.endswith("." + h) for h in HOSTS)


def check(drafts):
    """A list of problems; empty means every draft may be written."""
    titles = {r["title"] for r in build.load()[0]}
    have_story, have_about = build.load_stories(), build.load_about()
    bad, seen = [], set()
    for d in drafts:
        t = d.get("title", "")
        say = lambda m: bad.append(f"{t!r}: {m}")
        if t not in titles:
            say("title is not an exact title in data/listings.csv")
        if t in seen:
            say("title drafted twice")
        seen.add(t)
        story = any(k in d for k in ("headline", "story", "sources"))
        box = any(k in d for k in ("about", "about_sources"))
        if not (story or box):
            say("draft has neither a story nor a fact box")
        parts = []
        if story:
            parts.append(("story", d.get("sources"), [d.get("headline", ""), d.get("story", "")], have_story))
        if box:
            rows = d.get("about") or []
            if not all(isinstance(x, list) and len(x) == 2 for x in rows):
                say("about must be a list of [label, value] pairs")
                continue
            parts.append(("about", d.get("about_sources"), [s for x in rows for s in x], have_about))
        for kind, sources, texts, have in parts:
            if t in have:
                say(f"{kind} already written; this tool only adds")
            if not texts or not all(isinstance(s, str) and s.strip() for s in texts):
                say(f"{kind} has an empty field")
                continue
            for s in texts:
                m = BANNED.search(s)
                if m:
                    say(f"{kind} uses the banned word {m.group(0)!r}")
            if not sources:
                say(f"{kind} has no source")
            for url in sources or []:
                if not allowed_source(url):
                    say(f"{kind} source not allowed: {url}")
    return bad


def append(name, fields, rows):
    """Add rows at the end, keeping the file's own line endings and leaving every existing byte alone."""
    with open(data(name), "rb") as f:
        old = f.read()
    eol = b"\r\n" if b"\r\n" in old else b"\n"
    with open(data(name), "r", encoding="utf-8-sig", newline="") as f:
        header = next(csv.reader(f))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=header, restval="", lineterminator=eol.decode())
    w.writerows({k: row.get(k, "") for k in fields} for row in rows)
    with open(data(name), "wb") as f:
        f.write(old + (b"" if old.endswith(b"\n") else eol) + buf.getvalue().encode("utf-8"))


def apply(drafts):
    bad = check(drafts)
    if bad:
        return bad
    stories = [{"title": d["title"], "headline": d["headline"], "story": d["story"],
                "sources": " ".join(d["sources"])} for d in drafts if "story" in d]
    boxes = [{"title": d["title"], "rows": json.dumps(d["about"], ensure_ascii=False),
              "sources": " ".join(d["about_sources"])} for d in drafts if "about" in d]
    if stories:
        append("stories.csv", ("title", "headline", "story", "sources"), stories)
    if boxes:
        append("about.csv", ("title", "rows", "sources"), boxes)
    return []


def photo(item, url, fetch=None):
    if item not in {r["item"] for r in build.load()[0]}:
        raise SystemExit(f"STOP: {item} is not in data/listings.csv")
    if item in build.load()[1]:
        print("ALREADY DONE: the listing has a photo")
        return
    u = urlparse(url)
    if u.scheme != "https" or u.hostname != PHOTO_HOST:
        raise SystemExit(f"STOP: photos come from https://{PHOTO_HOST} only")
    fetch = fetch or (lambda a: urllib.request.urlopen(a, timeout=30).read())
    blob = fetch(url)
    if not blob.startswith(b"\xff\xd8"):
        raise SystemExit("STOP: that address did not return a JPEG")
    rel = f"images/catalog/{item}-e.jpg"
    with open(os.path.join(HERE, *rel.split("/")), "wb") as f:
        f.write(blob)
    append("ebay_photos.csv", ("item", "image"), [{"item": item, "image": rel}])
    print("DONE:", rel)


def main(argv):
    if argv[:1] == ["find"]:
        print(json.dumps(find(), indent=1))
        ok, lines = self_check()
        print("\n".join(lines), file=sys.stderr)
        return 0 if ok else 1
    elif len(argv) == 2 and argv[0] in ("check", "apply"):
        with open(argv[1], encoding="utf-8-sig") as f:
            drafts = json.load(f)
        bad = (check if argv[0] == "check" else apply)(drafts)
        for line in bad:
            print("STOP:", line)
        if bad:
            return 1
        print(f"DONE: {len(drafts)} draft(s) " + ("pass" if argv[0] == "check" else "written"))
    elif len(argv) == 3 and argv[0] == "photo":
        photo(argv[1], argv[2])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
