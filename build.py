#!/usr/bin/env python3
"""Build the listing catalog for www.stampedestamps.store (standard library only).

Douglas, 2026-10-11: one catalog on the store's own domain, NO prices, photos where we have scans, checkout on eBay.
Inputs (written on OMEN every morning from the eBay export; never edited by hand):
  data/listings.csv        item,title,category,condition,format,ebay_url,ends   (public-safe: no prices, no SKUs;
                           ends = the listing's end time in UTC, used only to pick and order "ending soonest")
  data/catalog_images.csv  item,image                                       (web-sized scans; items without one get a text card)
  data/feed_meta.json      {"source", "as_of", "listings"}
  data/sale_items.csv      item,sale_ends   (the one hand-kept input: items marked down on eBay and the markdown's
                           last day; the export carries no markdown signal. Header only = no markdown running.)
  data/issue_facts.csv     scott,issue,purpose,issued,first_day,face,color,design,inscribed,designer,printing,perf,format,
                           quantity,source,source_url      (hand-checked; changed only by a pull request)
  data/issue_titles.csv    title,scotts      (rebuilt every morning from listings.csv: see ISSUE_FIELDS below)
  data/moved_items.csv     item,title,removed   (every item page that has left the catalog; this build adds the ones
                           that left today. A row is never edited by hand: see MOVED_CSV below)
Outputs (committed; GitHub Pages and later AWS Amplify serve them as plain files):
  catalog/index.html, catalog/item/<item>.html, the moved pages catalog/item/<old item>.html (see MOVED_CSV),
  the issue pages catalog/issue/index.html and catalog/issue/scott-<number>.html (one per checked Scott number, listed
  or not: see ISSUE_DIR),
  sitemap.xml, robots.txt, and the marker blocks inside the hand-written pages: Shop's category list, Home's category
  sheet and Newly listed, the Sale page, About's "What you'll find" and Feedback's "Fresh on the shelf".

The catalog build is deterministic: the same inputs give byte-identical output (tests/test_build.py checks it). The Sale
page also depends on the clock (auctions that have ended drop off); STORE_BUILD_NOW=2026-10-16T19:00:00Z pins it.

    python build.py
"""
import csv, datetime, hashlib, html, io, json, os, re, shutil, sys
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = "https://www.stampedestamps.store"
STORE = "https://www.ebay.com/str/stampedeusa"
PAGES = ["index.html", "shop.html", "sale.html", "about.html", "feedback.html"]
# Hand-written pages the sitemap lists besides PAGES (the build does not rewrite them). Claude 2026-11-15: the Rhyme Book
# page went live that evening and was in no sitemap.
SITEMAP_EXTRA = ["rhyme-book.html", "research.html", "play.html"]
# Relisted stamps keep their address working (Claude 2026-11-15, after the Search Console page-indexing report). eBay gives
# a relisted stamp a NEW item number, so the old catalog address went 404 while Google still listed it: on 11-15, 114 of
# the 223 item pages Google had indexed were ended listings, and 87 of those were the same title live again under one
# new number. data/moved_items.csv keeps every item page that has left the catalog (item, title, removed = the feed date
# it left). Each build, an old address whose title matches exactly ONE live listing gets a small page that sends the
# visitor on at once: an instant meta refresh, which Google reads as a permanent redirect and whose target it treats as
# the page to show (developers.google.com/search/docs/crawling-indexing/301-redirects; GitHub Pages has no server-side
# redirects). No match, or two or more: no page, so the address stays 404. Moved pages carry no visitor counter (one
# arrival would count twice) and are not in the sitemap.
MOVED_CSV = os.path.join("data", "moved_items.csv")
MOVED_MARK = '<meta name="stampede-moved-to"'
FORMAT = {"FIXED_PRICE": "Buy It Now", "AUCTION": "Auction"}
RELATED = 6
# 2026-12-26 (site slips): an issue page lists 3 other issues, not 6. Each card photo is about 31 KB on a phone, and the
# issue page with 6 of them weighed 531 KiB against the 500 KiB first-screen budget (audit C2, phone Lighthouse; 4 cards
# still measured 502 KiB on the local copy, which has no compression).
ISSUE_RELATED = 3
# W2 (Claude 2026-10-17): cards show a small copy of each photo, made by the private photo step on OMEN (Pillow; this
# build stays standard-library). The photo step turns itself on only when it finds this exact line, so keep its form.
THUMB_DIR = "images/thumbs"
# C2 (Claude 2026-10-24): the small copies fit this box. Cards are drawn about 115-345 CSS px wide, so 480 x 320 covers a
# 2.6x phone screen for the usual 140 px card. The photo step reads this exact line too (default 720 x 480 without it).
THUMB_BOX = (480, 320)
# C2c (Claude 2026-10-24): a 1x screen (most desktop monitors at 100%) draws a card at most 232 x 160 CSS px, a quarter
# of the THUMB_BOX copy's pixels, so cards also offer a copy that fits this box (srcset "1x"); phones and sharp screens
# keep the THUMB_BOX copy ("2x"). The private photo step makes these copies (10 KB or less) only when it finds both lines.
THUMB_1X_DIR = "images/thumbs1x"
THUMB_1X_BOX = (240, 160)
# C2b (Claude 2026-10-24): the full photo (item pages; also Stamp Stories' share image) fits this box. The item page draws
# it at most 346 CSS px wide on phones (1,038 screen px at 3x) and 1,434 screen px tall on a 2x tablet. The private photo
# step reads this exact line (1600 x 1600 without it) and keeps every full photo at 250,000 bytes or less.
PHOTO_BOX = (1040, 1440)
UTC = datetime.timezone.utc
# Cloudflare Web Analytics, the store's one visitor counter: rule 8 of the project instructions allows this one
# beacon and nothing else (Douglas, Fri 2026-11-06: "Yes, add Cloudflare"). Free, sets no cookies; the token is public
# by design (it is printed in every page) and counts only on stampedestamps.store. Empty = no counter on the pages
# this build writes. The hand-written pages (the five in PAGES, 404, privacy, rhyme-book) carry the same line just before
# </body>, and tests/test_build.py checks that every page has it exactly once, with this token.
# The "don't count me" switch (Douglas's own browsers; proposal 2026-11-15, built 2026-11-22): the counter's tag is written
# INERT (type='text/plain': a browser neither fetches nor runs it) and one small script right after it, on the same line,
# adds the real module script, copying the tag's own address and token attribute, unless localStorage holds
# stampede_nocount=1. Opening any page with ?nocount=1 sets that flag in that browser; ?nocount=0 clears it; either way the
# switch then takes ?nocount out of the address bar, so a copied address cannot flag whoever opens it. No cookie,
# nothing sent anywhere, no change for any other visitor, and the address and the token still appear once per page. The
# same text is on all five counted sites (Stamp Stories, ChicksThatFix, ChixThatFix, FreeAllOver); tests/test_build.py
# holds it byte for byte and runs it in a fake browser (tests/nocount_switch_vm.js). Undo: revert the pull request.
CF_BEACON_TOKEN = "e80dcff4fc884bdcb8b52739a867f06a"
CF_BEACON_SWITCH_JS = ("(function(){var off=0,k='stampede_nocount',v='';try{var q=new URLSearchParams(location.search);v=q.get('nocount');"
                       "if(v!==null){q.delete('nocount');var r=q.toString();history.replaceState(null,'',location.pathname+(r?'?'+r:'')+locati"
                       "on.hash)}}catch(e){}if(v==='1')off=1;try{var s=window.localStorage;if(v==='1')s.setItem(k,'1');"
                       "if(v==='0')s.removeItem(k);if(s.getItem(k)==='1')off=1}catch(e){}if(off)return;"
                       "var t=document.querySelector('script[data-cf-beacon]');if(!t)return;var n=document.createElement('script');"
                       "n.type='module';n.src=t.getAttribute('src');n.setAttribute('data-cf-beacon',t.getAttribute('data-cf-beacon'));"
                       "document.head.appendChild(n)})()")
CF_BEACON_TAG = (f"<script type='text/plain' src='https://static.cloudflareinsights.com/beacon.min.js' "
                 f"data-cf-beacon='{{\"token\": \"{CF_BEACON_TOKEN}\"}}'></script>") if CF_BEACON_TOKEN else ""
CF_BEACON_SWITCH = f"<script>{CF_BEACON_SWITCH_JS}</script>" if CF_BEACON_TOKEN else ""
CF_BEACON = (CF_BEACON_TAG + CF_BEACON_SWITCH + "\n") if CF_BEACON_TOKEN else ""


def esc(s):
    return html.escape(s, quote=True)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def read_csv(path):
    # Level the line endings first: a story cell with a blank line in it is CRLF in a Windows checkout and LF in others,
    # and the same data must build the same bytes from both.
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(io.StringIO(f.read().replace("\r\n", "\n"), newline="")))


def load():
    rows = read_csv(os.path.join(HERE, "data", "listings.csv"))
    rows.sort(key=lambda r: r["item"])
    imgs = {r["item"]: r["image"] for r in read_csv(os.path.join(HERE, "data", "catalog_images.csv"))
            if os.path.exists(os.path.join(HERE, r["image"]))}
    with open(os.path.join(HERE, "data", "feed_meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    return rows, imgs, meta


def load_sale():
    path = os.path.join(HERE, "data", "sale_items.csv")
    return read_csv(path) if os.path.exists(path) else []


# "About this issue" on item pages (Douglas 2026-10-17: "Checked facts only"). The facts were first found in the
# ChatGPT condition reports filed with our scans, then each one was checked against a Scott catalog page (source
# "Scott catalog") or USPS pages (source "web", links in source_url: about.usps.com, stampsforever.com or the Postal
# Bulletin archive) before it was written into data/issue_facts.csv. Douglas 2026-10-18: "the Scott catalog or USPS",
# so never a dealer's site. Never a condition grade and never a dollar sign: a dollar face value is spelled out in words.
# data/issue_titles.csv maps an exact listing title to the Scott number(s) it names. It is keyed by title, not item
# number, so an auction that relists under a new item number keeps its facts. Since 2026-10-23 the private 3:45 AM
# refresh on OMEN rebuilds it every morning from that day's listings.csv, so a retitled or new listing gets its box at
# the next refresh: a title maps only to Scott numbers that already have a checked row in issue_facts.csv, and a title
# whose year, face value, color or portrait disagrees with its row gets none. Change issue_facts.csv (by a pull request),
# never issue_titles.csv: the next refresh would overwrite a hand edit.
ISSUE_FIELDS = [("issue", "Issue"), ("purpose", "Why issued"), ("issued", "Issued"), ("first_day", "First day"),
                ("face", "Face value"), ("color", "Color"), ("design", "Design"), ("inscribed", "Inscribed"),
                ("designer", "Designed by"), ("printing", "Printing"), ("perf", "Perforation"), ("format", "Format"),
                ("quantity", "Quantity")]


def load_issues():
    """({scott: checked facts}, {exact listing title: [scott, ...]}); empty when the files are missing."""
    d = os.path.join(HERE, "data")
    facts = {r["scott"]: r for r in read_csv(os.path.join(d, "issue_facts.csv"))} \
        if os.path.exists(os.path.join(d, "issue_facts.csv")) else {}
    titles = {r["title"]: r["scotts"].split() for r in read_csv(os.path.join(d, "issue_titles.csv"))} \
        if os.path.exists(os.path.join(d, "issue_titles.csv")) else {}
    return facts, titles


# Issue pages (Claude 2026-11-21): one page per checked Scott number at /catalog/issue/scott-<number>.html, built from
# data/issue_facts.csv alone, so its address stays for months whether or not anything is listed, and every morning's
# build links it to whichever listings are live. Why: on 2026-11-15 Google had indexed all 6 stable pages but only 109
# of the 440 live item pages, and an item page's address ends when eBay gives a relisted stamp a new item number. These
# pages are a TEST of the claim that stable pages get indexed and stay indexed (not proven: read Search Console's page
# lists against the 2026-11-15 baseline). The page builders are further down (build_issue, build_issue_index).
# A row gets a page only when its key is a well-formed Scott number: a capital prefix of up to four letters, a number
# that does not start with 0, at most one letter after it. "R024C" (a listing title's slip) gets none.
ISSUE_DIR = "issue"
SCOTT_KEY = re.compile(r"([A-Z]{0,4})([1-9]\d{0,3})([A-Z]?)", re.ASCII)
# The Scott catalog writes a letter after the number small (a pane, block or variety: 1368 "a. Block of 4") unless the
# number is a major number of its own. Each number here was read off the catalog page: 1338F on 2026-11-21. A new row
# for a major number with a capital letter is added here in the same pull request.
SCOTT_CAPITAL = {"1338F", "R155A"}


def scott_parts(key):
    """("", 1016, "") / ("C", 3, "") / ("", 1830, "A") for a well-formed Scott number as issue_facts.csv keys it; else None."""
    m = SCOTT_KEY.fullmatch(key) if isinstance(key, str) else None
    return (m.group(1), int(m.group(2)), m.group(3)) if m else None


def scott_text(key):
    """The number as the Scott catalog writes it (1830a, R5c, 1338F); a key that is not a Scott number stays as it is."""
    p = scott_parts(key)
    return key if not p or key in SCOTT_CAPITAL else f"{p[0]}{p[1]}{p[2].lower()}"


def issue_url(key):
    """The issue page's address, /catalog/issue/scott-1016.html; None for a key that gets no page."""
    return f"/catalog/{ISSUE_DIR}/scott-{key.lower()}.html" if scott_parts(key) else None


def issue_keys(facts):
    """Every Scott number that gets a page, in catalog order: plain numbers by size, then the lettered prefixes."""
    def order(key):
        prefix, number, suffix = scott_parts(key)
        return (prefix != "", prefix, number, suffix)
    return sorted((k for k in facts if scott_parts(k)), key=order)


ABOUT_SCOTT = re.compile(r"Scott #([A-Za-z]{0,4}\d{1,4}[A-Za-z]?)")


def about_titles(issues, about, rows):
    """(facts, titles) with the listings added whose own checked fact list (data/about.csv) names a Scott number in a
    row label ("Scott #R26c"). Such a listing joins the issue pages of the numbers that have checked facts, so a cover or
    a lot is found from its stamp's page. A title the morning map already placed is left as it is. Only U.S. listings:
    another country's Scott numbers are a different list, so a listing filed under a country, or whose fact list has a
    Country row that is not the United States, is never matched."""
    facts, titles = issues
    out = dict(titles)
    cats = {r["title"]: r["category"] for r in rows}
    for title, a in about.items():
        if title in out or title not in cats or cats[title] in COUNTRIES:
            continue
        pairs = json.loads(a["rows"]) if a.get("rows") else []
        if any(label == "Country" and not value.startswith("United States") for label, value in pairs):
            continue
        keys = []
        for label, _ in pairs:
            m = ABOUT_SCOTT.fullmatch(label)
            k = m.group(1).upper() if m else ""
            if k in facts and scott_parts(k) and k not in keys:
                keys.append(k)
        if keys:
            out[title] = keys
    return facts, out


def issue_shelf(rows, issues):
    """{Scott number: its live listings, newest first}. A listing belongs to every number its exact title is mapped to,
    and to none unless all of them have checked facts (issue_box's rule: a lot is never described in part)."""
    facts, titles = issues
    shelf = {}
    for r in sorted(rows, key=lambda r: r["item"], reverse=True):
        scotts = titles.get(r["title"]) or []
        if all(s in facts for s in scotts):
            for s in dict.fromkeys(scotts):
                shelf.setdefault(s, []).append(r)
    return shelf


def issue_sources(found, tail=" The eBay listing shows this item's own photos and condition."):
    """The line under the facts: which authority checked them, with a link to each web source. `tail` is the closing
    sentence about the listing (an issue page with several listings, or none, words it differently)."""
    links = []
    for f in found:
        for u in (f.get("source_url") or "").split():
            if u.startswith(("https://", "http://")) and u not in links:   # the Postal Bulletin archive is http only
                links.append(u)
    said = []
    if any(f.get("source") == "Scott catalog" for f in found):
        said.append("Checked against the Scott catalog.")
    hosts = {}
    for u in links:                                 # one name per site; several pages of one site are numbered
        hosts.setdefault(urlparse(u).netloc.removeprefix("www."), []).append(u)
    if hosts:
        said.append("Checked against " + ", ".join(
            f'<a href="{esc(us[0])}">{esc(h)}</a>' if len(us) == 1 else
            f'{esc(h)} (' + ", ".join(f'<a href="{esc(u)}">{i}</a>' for i, u in enumerate(us, 1)) + ")"
            for h, us in hosts.items()) + ".")
    return " ".join(said) + tail


def issue_box(title, issues):
    """The item page's "About this issue" section, or "" when the title is not mapped or any of its Scott numbers has
    no checked facts (a lot is never described in part). One number: the full fact list. Several: one line each.
    Each number links to its issue page (issue_url), where every listing of that issue is shown."""
    facts, titles = issues
    scotts = titles.get(title)
    if not scotts or any(s not in facts for s in scotts):
        return ""
    found = [facts[s] for s in scotts]
    li = lambda label, text: f"      <li><b>{label}</b><span>{esc(text)}</span></li>\n"
    num = lambda s: (f'<a href="{issue_url(s)}">Scott #{esc(scott_text(s))}</a>' if issue_url(s)
                     else f"Scott #{esc(scott_text(s))}")
    more = ""
    if len(found) == 1:
        h2 = "About this issue"
        lis = "".join(li(label, found[0][k]) for k, label in ISSUE_FIELDS if found[0].get(k))
        if issue_url(scotts[0]):
            more = (f'    <p class="note">More on this issue: <a href="{issue_url(scotts[0])}">'
                    f'Scott #{esc(scott_text(scotts[0]))}, {esc(found[0]["issue"])}</a>.</p>\n')
    elif len({f["issue"] for f in found}) == 1 and len({f["issued"] for f in found}) == 1:
        h2 = "About this issue"                     # one issue, several designs (a se-tenant block or sheet)
        lis = li("Issue", found[0]["issue"]) + li("Issued", found[0]["issued"]) + "".join(
            li(num(s), ", ".join(v for v in (f.get("design"), f["face"]) if v)) for s, f in zip(scotts, found))
    else:
        h2 = "About these issues"
        lis = "".join(li(num(s), ", ".join(v for v in (f["issue"], f["issued"], f["face"]) if v))
                      for s, f in zip(scotts, found))
    return (f'  <section class="issue" aria-labelledby="issue-h">\n    <h2 id="issue-h">{h2}</h2>\n'
            f'    <ul class="facts">\n{lis}    </ul>\n    <p class="note">{issue_sources(found)}</p>\n{more}  </section>\n')


def load_stories():
    """{exact listing title: {headline, story, sources}} from data/stories.csv; empty when the file is missing. Keyed by
    title, not item number, so a relisted stamp keeps its story."""
    p = os.path.join(HERE, "data", "stories.csv")
    return {r["title"]: r for r in read_csv(p) if r["story"]} if os.path.exists(p) else {}


def load_about():
    """{exact listing title: {rows, sources}} from data/about.csv: the fact list for a listing whose Scott numbers have
    no checked rows in issue_facts.csv (a lot, a cover, a foreign stamp). rows is a JSON list of [label, value]."""
    p = os.path.join(HERE, "data", "about.csv")
    return {r["title"]: r for r in read_csv(p)} if os.path.exists(p) else {}


def about_box(title, about, issues=({}, {})):
    """The "About this issue" section from data/about.csv; "" when the title has no rows. When every Scott number the
    title is mapped to has an issue page, a closing line links to each (the listing keeps its own fact list, which can
    say things an issue page cannot: a cover's date, what else is in a lot)."""
    a = about.get(title)
    rows = json.loads(a["rows"]) if a else []
    if not rows:
        return ""
    facts, titles = issues
    scotts = [s for s in dict.fromkeys(titles.get(title) or [])]
    more = ""
    if scotts and all(s in facts and issue_url(s) for s in scotts):
        more = ('    <p class="note">More on ' + ("this issue" if len(scotts) == 1 else "these issues") + ": " + "; ".join(
            f'<a href="{issue_url(s)}">Scott #{esc(scott_text(s))}, {esc(facts[s]["issue"])}</a>' for s in scotts) + ".</p>\n")
    lis = "".join(f"      <li><b>{esc(k)}</b><span>{esc(v)}</span></li>\n" for k, v in rows)
    said = ["Checked against the Scott catalog."] if a.get("catalog") else []
    urls = [u for u in a["sources"].split() if u.startswith(("https://", "http://"))]
    if urls:
        said.append("Sources: " + ", ".join(
            f'<a href="{esc(u)}">{esc(urlparse(u).netloc.removeprefix("www."))}</a>' for u in urls) + ".")
    said.append("The eBay listing shows this item's own photos and condition.")
    return (f'  <section class="about-issue" aria-labelledby="issue-h">\n    <h2 id="issue-h">About this issue</h2>\n'
            f'    <ul class="facts">\n{lis}    </ul>\n    <p class="note">{" ".join(said)}</p>\n{more}  </section>\n')


def story_box(title, stories):
    """The item page's story about the subject, with the pages it was checked against; "" when there is none."""
    s = stories.get(title)
    if not s:
        return ""
    urls = [u for u in s["sources"].split() if u.startswith(("https://", "http://www.uspostalbulletins.com/"))]
    links = ", ".join(f'<a href="{esc(u)}">{esc(urlparse(u).netloc.removeprefix("www."))}</a>' for u in urls)
    return (f'  <section class="story" aria-labelledby="story-h">\n    <h2 id="story-h">Stampede Story About This Issue</h2>\n'
            f'    <h3>{esc(s["headline"])}</h3>\n'
            f'    <p>{esc(s["story"])}</p>\n    <p class="note">Read more: {links}.</p>\n  </section>\n')


def parse_utc(s):
    """'2026-10-22T22:28:27Z' -> an aware datetime; None if blank or unreadable."""
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def build_now():
    pinned = os.environ.get("STORE_BUILD_NOW")
    if not pinned:
        return datetime.datetime.now(UTC).replace(microsecond=0)
    now = parse_utc(pinned)
    if now is None:
        sys.exit(f"STORE_BUILD_NOW must look like 2026-10-16T19:00:00Z, not {pinned!r}")
    return now


# The kinds of stock on About's "What you'll find" (Douglas 2026-10-16, "Polish Sale, About and Feedback"). Each tile
# opens the catalog filtered to its kind (catalog/?kind=<slug>). A kind is a test on a listing's eBay category and/or
# title, and a listing can be more than one kind (a plate block is also a sheet). Country categories are listed by
# name, so a country new to the shop is left out of "Worldwide" until it is added here, never wrongly put in.
PLATE = re.compile(r"(?i)\bplate (?:block|number|no\b|#)")
SINGLE = re.compile(r"(?i)\bsingle\b")
NOT_SINGLE = re.compile(r"(?i)\b(?:covers?|fdcs?|albums?|panes?|sheets?|lots?|sets?|blocks?|pairs?|strips?|booklets?|folder|binder|selvage)\b")
COVER = re.compile(r"(?i)(?<!album )\bcovers?\b|\bfdcs?\b")
STATIONERY = re.compile(r"(?i)\b(?:postal cards?|aerogrammes?|stationery)\b")
ALBUM = re.compile(r"(?i)\b(?:albums?|collection)\b")
WORLDWIDE = re.compile(r"(?i)\bworldwide\b")
US_SINGLE_CATS = {"19th Century: Used", "19th Century: Unused", "1901-40: Used", "1901-40: Unused", "1901-Now: Used",
                  "Air Mail"}
COVER_CATS = {"Postal History", "Other US Event Stamp Covers", "First Flight", "Covers"}
COUNTRIES = {"Africa", "Argentina", "Asia", "Australia", "Australia & Oceania", "Austria", "Belgium", "Brazil", "Canada",
             "Caribbean", "China", "Cuba", "Czechoslovakia", "Denmark", "Egypt", "Europe", "Finland", "France & Colonies",
             "Germany & Colonies", "Great Britain", "Greece", "Hong Kong", "Hungary", "Iceland", "India (until 1947)",
             "Ireland", "Israel", "Italy", "Japan", "Korea", "Latin America", "Liechtenstein", "Mexico", "Middle East",
             "Monaco", "Netherlands", "New Zealand", "Norway", "Panama", "Philippines", "Poland", "Portugal", "Russia",
             "San Marino", "South Africa", "Spain", "Sweden", "Switzerland", "Tanzania", "Turkey", "Ukraine",
             "United Nations", "Vatican", "Victoria"}
KINDS = [
    ("sheets", "Full sheets and panes", lambda r: r["category"] in {"Sheets", "Booklets"}),
    ("plate-blocks", "Plate blocks and plate numbers", lambda r: bool(PLATE.search(r["title"]))),
    ("us-singles", "U.S. singles", lambda r: r["category"] in US_SINGLE_CATS
     and bool(SINGLE.search(r["title"]) or not NOT_SINGLE.search(r["title"]))),
    ("covers", "Covers and postal history", lambda r: r["category"] in COVER_CATS or bool(COVER.search(r["title"]))),
    ("revenues", "Revenues and back-of-book",
     lambda r: r["category"] in {"Revenues", "Other US Back of Book Stamps", "Duck Stamps"}),
    ("stationery", "Postal cards and stationery",
     lambda r: r["category"] == "Postal Cards & Stationery" or bool(STATIONERY.search(r["title"]))),
    ("lots", "Collections, lots and albums", lambda r: r["category"] == "Collections, Lots" or bool(ALBUM.search(r["title"]))),
    ("worldwide", "Worldwide stamps", lambda r: r["category"] in COUNTRIES or bool(WORLDWIDE.search(r["title"]))),
]


def kinds_of(group):
    return [k for k, _, test in KINDS if any(test(r) for r in group)]


# The share card for pages with no photo of their own: 1200 x 630, the size Facebook and others show in full
# (brand set 2026-12-06; it replaced images/hero.jpg, 624 x 535, which link previews cropped).
OG_IMAGE = "images/og-image.jpg"
OG_SIZE = '\n<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">'


def head(title, desc, canonical, image, current="Catalog"):
    """The top of every generated page. `current` is the menu entry this page is (Catalog for the catalog, item and
    issue pages; Research for the research page)."""
    here = lambda name: ' aria-current="page"' if name == current else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:site_name" content="StampedeUSA">
<meta property="og:type" content="website">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:image" content="{esc(SITE + '/' + image)}">{OG_SIZE if image == OG_IMAGE else ""}
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#4B006E">
<link rel="icon" href="/images/icon-32.png" type="image/png" sizes="32x32">
<link rel="apple-touch-icon" href="/images/apple-touch-icon.png">
<link rel="preload" href="/fonts/league-gothic-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/catalog.css">
<link rel="stylesheet" href="/assets/modern.css">
</head>
<body>
<a class="skip" href="#main">Skip to the stamps</a>
<header class="selvage">
  <div class="top">
    <a class="mark" href="/index.html">STAMPede USA<small>stamps &amp; postal history</small></a>
    <nav class="menu" aria-label="Main menu">
      <ul>
        <li><a href="/index.html">Home</a></li>
        <li><a href="/shop.html">Shop</a></li>
        <li><a href="/catalog/"{here('Catalog')}>Catalog</a></li>
        <li><a href="/research.html"{here('Research')}>Research</a></li>
        <li><a href="/play.html"{here('Play')}>Play</a></li>
        <li><a href="/sale.html">Sale</a></li>
        <li><a href="/about.html">About</a></li>
        <li><a href="/feedback.html">Feedback</a></li>
        <li><a href="/rhyme-book.html">Free Rhyme Book</a></li>
      </ul>
    </nav>
    <form class="hfind" action="/research.html" method="get" role="search" aria-label="Site search">
      <input id="hq" name="q" type="search" placeholder="Search stamps and stories" aria-label="Search stamps and stories" autocomplete="off">
      <button type="submit">Search</button>
    </form>
    <a class="ebay-cta" href="{STORE}" target="stampede_ebay">Shop on eBay</a>
  </div>
</header>
<main id="main">
"""


FOOT = f"""</main>
<footer class="selvage">
  <div class="foot">
    <p class="sign">- StampedeUSA</p>
    <p><a href="{STORE}" target="stampede_ebay">Visit the StampedeUSA store on eBay</a></p>
    <p><a href="https://stampedestamps.github.io/stampede-stories/index.html">Stamp Stories</a></p>
    <p><a href="https://www.facebook.com/StampedeStamps" target="_blank">Facebook</a></p>
    <p class="tags">#StampedeUSA #stamp #StampCollecting #Philately #USStamps #Stamps #Philatelist</p>
  </div>
</footer>
"""


SCOTT = re.compile(r"Scott #\s*([A-Za-z]{0,3}\d+[A-Za-z]?)")
SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def image_size(path):
    """(width, height) from a JPEG's own frame header, standard library only; None if it can't be read.
    The item page's main photo carries these so the browser keeps its space before the photo arrives (W10, 2026-10-17)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xFF:                                   # fill byte before a marker
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:         # markers with no length field
            i += 2
            continue
        if marker in SOF:
            h, w = int.from_bytes(data[i + 5:i + 7], "big"), int.from_bytes(data[i + 7:i + 9], "big")
            return (w, h) if w and h else None
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return None


def card_img(item, imgs):
    """The photo a card shows: the small copy in THUMB_DIR when one exists that is no older than the photo (so a card
    never shows an older picture than the item page), else the full photo (W2, 2026-10-17)."""
    full = imgs[item]
    small = f"{THUMB_DIR}/{os.path.basename(full)}"
    f, s = os.path.join(HERE, *full.split("/")), os.path.join(HERE, *small.split("/"))
    if os.path.exists(s) and os.path.exists(f) and os.path.getmtime(s) >= os.path.getmtime(f):
        return small
    return full


def card_srcset(item, imgs, lead=""):
    """C2c: ' srcset="<1x copy> 1x, <card photo> 2x"' when the 1x copy in THUMB_1X_DIR exists and is no older than the
    photo (the card_img rule), else "" so the card shows card_img alone. lead is "/" on catalog pages, "" on root pages."""
    full = imgs[item]
    one = f"{THUMB_1X_DIR}/{os.path.basename(full)}"
    f, s = os.path.join(HERE, *full.split("/")), os.path.join(HERE, *one.split("/"))
    if os.path.exists(s) and os.path.exists(f) and os.path.getmtime(s) >= os.path.getmtime(f):
        return f' srcset="{esc(lead + one)} 1x, {esc(lead + card_img(item, imgs))} 2x"'
    return ""


def card_srcset_w(item, imgs, sizes):
    """C2d (2026-11-04): card_srcset, but each copy is described by its real width in pixels ("240w") and sizes(w, h)
    (given the card photo's pixel size) says how wide the photo is drawn, so a phone takes the 1x copy whenever that copy
    is sharp enough, not only on 1x screens. Falls back to card_srcset's "1x, 2x" form when a width can't be read or the
    1x copy is not narrower than the card photo; "" exactly when card_srcset is ""."""
    plain = card_srcset(item, imgs)
    if not plain:
        return ""
    one, two = f"{THUMB_1X_DIR}/{os.path.basename(imgs[item])}", card_img(item, imgs)
    w1, w2 = (image_size(os.path.join(HERE, *p.split("/"))) for p in (one, two))
    if not w1 or not w2 or w1[0] >= w2[0]:
        return plain
    return f' srcset="{esc(one)} {w1[0]}w, {esc(two)} {w2[0]}w" sizes="{esc(sizes(*w2))}"'


def picture(item, imgs, title, category, cls, main=False):
    """The scan when we have one; otherwise a text card naming the stamp from its own title (its first Scott number),
    or its category - never anything the title doesn't say. main=True is the item page's own photo: it loads at once
    (it is the biggest thing on the page) and carries its width and height so nothing jumps when it arrives (W10)."""
    if item in imgs and main:
        size = image_size(os.path.join(HERE, imgs[item]))
        dims = f' width="{size[0]}" height="{size[1]}"' if size else ""
        return f'<span class="{cls[0]}"><img src="/{esc(imgs[item])}" alt="{esc(title)}"{dims} fetchpriority="high"></span>'
    if item in imgs:
        return f'<span class="{cls[0]}"><img src="/{esc(card_img(item, imgs))}"{card_srcset(item, imgs, "/")} alt="{esc(title)}" loading="lazy"></span>'
    m = SCOTT.search(title)
    big = f"Scott #{m.group(1)}" if m else category
    return f'<span class="{cls[1]}"><span>{esc(big)}<small>Photos on eBay</small></span></span>'


def card(group, imgs):
    """One index card. A group is 1+ listings with the identical title (shown once, never called the same item)."""
    r = group[0]
    item, title = r["item"], r["title"]
    fmt = FORMAT.get(r["format"], r["format"])
    cats = r["category"]
    fmts = " ".join(sorted({FORMAT.get(g["format"], g["format"]) for g in group}))
    more = ""
    if len(group) > 1:
        links = ", ".join(f'<a href="/catalog/item/{esc(g["item"])}.html">Listing {i}</a>' for i, g in enumerate(group, 1))
        more = f'<span class="more">{len(group)} listings with this title: {links}</span>'
    auctions = sum(1 for g in group if g["format"] == "AUCTION")   # the counter counts listings, not cards (W13)
    return (f'<li class="edged" data-t="{esc(title.lower())}" data-c="{esc(slug(cats))}" data-f="{esc(fmts)}" '
            f'data-n="{len(group)}" data-na="{auctions}" '
            f'data-k="{" ".join(kinds_of(group))}">'
            f'<a class="card perf" href="/catalog/item/{esc(item)}.html">'
            f'{picture(item, imgs, title, cats, ("ph", "tx"))}'
            f'<span class="badge">{esc(fmt)}</span><span class="t">{esc(title)}</span>'
            f'<span class="c">{esc(cats)}</span></a>{more}</li>')


SCRIPT = """<script>
(function () {
  var q = document.getElementById('q'), c = document.getElementById('cat'), f = document.getElementById('fmt');
  var items = Array.prototype.slice.call(document.querySelectorAll('#cards > li'));
  var count = document.getElementById('count'), empty = document.getElementById('empty');
  var total = items.reduce(function (s, li) { return s + +li.dataset.n; }, 0);   // listings, not cards (W13)
  var params = new URLSearchParams(location.search);
  if (params.get('cat')) c.value = params.get('cat');
  if (params.get('kind')) c.value = 'kind:' + params.get('kind');
  if (params.get('fmt')) f.value = params.get('fmt');
  if (params.get('q')) q.value = params.get('q');
  if (c.selectedIndex < 0) c.selectedIndex = 0;   // a link naming no known category or kind shows everything
  if (f.selectedIndex < 0) f.selectedIndex = 0;
  function inCat(li) {
    if (!c.value) return true;
    if (c.value.indexOf('kind:') === 0) return (' ' + li.dataset.k + ' ').indexOf(' ' + c.value.slice(5) + ' ') !== -1;
    return li.dataset.c === c.value;
  }
  function run() {
    var words = q.value.toLowerCase().split(/\\s+/).filter(Boolean), shown = 0;
    items.forEach(function (li) {
      var ok = inCat(li) && (!f.value || li.dataset.f.indexOf(f.value) !== -1) &&
               words.every(function (w) { return li.dataset.t.indexOf(w) !== -1; });
      li.hidden = !ok;
      if (ok) shown += f.value === 'Auction' ? +li.dataset.na : f.value ? li.dataset.n - li.dataset.na : +li.dataset.n;
    });
    count.textContent = 'Showing ' + shown + ' of ' + total + ' listings';
    empty.hidden = shown !== 0;
  }
  [q, c, f].forEach(function (el) { el.addEventListener('input', run); el.addEventListener('change', run); });
  document.getElementById('clear').addEventListener('click', function () { q.value = ''; c.value = ''; f.value = ''; run(); q.focus(); });
  window.addEventListener('pageshow', run);
  run();
})();
</script>
"""


def build_index(rows, imgs, meta, numbers=0):
    """The catalog page. `numbers` is how many issue pages this build writes: with any, the "as of" line links to their
    index (never a link to a page that is not there)."""
    numbers_link = f' <a href="/catalog/{ISSUE_DIR}/">Find a stamp by Scott number</a>.' if numbers else ""
    groups = {}
    for r in rows:
        groups.setdefault(r["title"], []).append(r)
    ordered = sorted(groups.values(), key=lambda g: g[0]["item"], reverse=True)   # newest listings first
    cats = {}
    for r in rows:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    cat_opts = "".join(f'<option value="{esc(slug(k))}">{esc(k)} ({v})</option>'
                       for k, v in sorted(cats.items(), key=lambda kv: (-kv[1], kv[0])))
    kind_n = [(k, label, sum(1 for r in rows if test(r))) for k, label, test in KINDS]
    kind_opts = "".join(f'<option value="kind:{k}">{esc(label)} ({n})</option>' for k, label, n in kind_n if n)
    n = len(rows)
    out = head(f"The catalog: {n} listings | StampedeUSA",
               f"Browse all {n} StampedeUSA listings: U.S. sheets, panes, singles, covers, revenues and worldwide stamps. "
               "Every one opens on eBay.", f"{SITE}/catalog/", OG_IMAGE).replace("<body>\n", '<body class="own-search">\n', 1)
    out += f"""  <section class="hero">
    <h1>The whole shelf, one page.</h1>
    <p class="lede">All {n} StampedeUSA listings in one place. Search by Scott number, year, country or subject, or narrow it by
      category. Every stamp opens on eBay, where the price, bids and photos are always current.</p>
    <p class="asof">Listings as of {esc(meta.get("as_of", ""))}.{numbers_link}</p>
    <form class="find" role="search" onsubmit="return false">
      <div><label for="q">Search the catalog</label><input id="q" type="search" placeholder="Try Batman, eagle, Boston or 1962" autocomplete="off"></div>
      <div><label for="cat">Category</label><select id="cat"><option value="">All categories</option><optgroup label="Kinds of stock">{kind_opts}</optgroup><optgroup label="eBay categories">{cat_opts}</optgroup></select></div>
      <div><label for="fmt">Buying format</label><select id="fmt"><option value="">Auction or Buy It Now</option>
        <option value="Auction">Auction</option><option value="Buy It Now">Buy It Now</option></select></div>
    </form>
    <p class="count" id="count" aria-live="polite">Showing {n} of {n} listings</p>
    <div class="empty" id="empty" hidden><p>No stamps match that search.</p>
      <p><button type="button" id="clear">Clear the search and filters</button>, or <a href="{STORE}" target="stampede_ebay">search the eBay store</a>.</p></div>
  </section>
  <ul class="stamps" id="cards">
"""
    out += "\n".join("    " + card(g, imgs) for g in ordered)
    out += "\n  </ul>\n" + FOOT + SCRIPT + CF_BEACON + "</body>\n</html>\n"
    return out


# ---- The item photo opens large (Claude 2026-12-22; Douglas: "build all five suggestions", no. 3) ----
# An "Enlarge photo" link follows the photo: a plain link to the photo's own file, so it works with no script. With
# script, the link and the photo both open it in a dialog on the same page: fitted to the screen first, full size on a
# second click. It is our own scan, the same file, never a new picture. The photo's own markup is unchanged.
def zoomable(item, imgs, pic):
    if item not in imgs:
        return pic
    return pic + f'<a class="zoom" href="/{esc(imgs[item])}">Enlarge photo</a>'


ZOOM_SCRIPT = """<script>
(function () {
  var a = document.querySelector('.item-stamp a.zoom');
  if (!a || !window.HTMLDialogElement) return;
  var pic = a.parentNode.querySelector('.ph img');
  var d = document.createElement('dialog'), img = document.createElement('img'), x = document.createElement('button');
  d.className = 'lightbox';
  d.setAttribute('aria-label', 'The photo, enlarged');
  x.type = 'button'; x.className = 'lb-close'; x.textContent = 'Close';
  img.alt = pic ? pic.alt : '';
  d.appendChild(x); d.appendChild(img);
  document.body.appendChild(d);
  function show() { img.src = a.href; d.classList.remove('full'); d.showModal(); }
  a.addEventListener('click', function (e) {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    show();
  });
  if (pic) { pic.style.cursor = 'zoom-in'; pic.addEventListener('click', show); }
  d.addEventListener('close', function () { a.focus(); });
  img.addEventListener('click', function () { d.classList.toggle('full'); });
  x.addEventListener('click', function () { d.close(); });
  d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
})();
</script>
"""


def build_item(r, rows_by_cat, imgs, issues=({}, {}), stories={}, about={}):
    item, title = r["item"], r["title"]
    fmt = FORMAT.get(r["format"], r["format"])
    same = rows_by_cat[r["category"]]
    i = same.index(r)
    rel = [x for x in same[i + 1:] + same[:i] if x["title"] != title][:RELATED]
    image = imgs.get(item, OG_IMAGE)
    desc = f"{title}. {r['category']}, {fmt}. See it on eBay from StampedeUSA."
    out = head(f"{title} | StampedeUSA", desc, f"{SITE}/catalog/item/{item}.html", image)
    out += f"""  <p class="crumbs"><a href="/catalog/">Catalog</a> &rsaquo; <a href="/catalog/?cat={esc(slug(r['category']))}">{esc(r['category'])}</a></p>
  <div class="item">
    <div class="item-stamp perf edged"><div class="frame">{zoomable(item, imgs, picture(item, imgs, title, r['category'], ("ph", "tx"), main=True))}</div></div>
    <div class="buy">
      <h1>{esc(title)}</h1>
      <ul class="facts">
        <li><b>Category</b><span>{esc(r['category'])}</span></li>
{f"        <li><b>Condition</b><span>{esc(r['condition'])}</span></li>{chr(10)}" if r['condition'] else ""}        <li><b>Format</b><span>{esc(fmt)}</span></li>
      </ul>
      <a class="btn" href="{esc(r['ebay_url'])}" target="stampede_ebay">See it on eBay</a>
      <p class="note">Price, bids and every photo are on the eBay listing. <a href="{STORE}" target="stampede_ebay">Visit the full store</a>.</p>
    </div>
  </div>
"""
    out += (about_box(title, about, issues) or issue_box(title, issues)) + story_box(title, stories)
    if rel:
        out += '  <section class="related"><h2>More from ' + esc(r["category"]) + '</h2>\n  <ul class="stamps">\n'
        out += "\n".join("    " + card([x], imgs) for x in rel)
        out += "\n  </ul></section>\n"
    out += (f'  <p class="note"><a href="/catalog/">Back to the full catalog</a></p>\n' + FOOT
            + (ZOOM_SCRIPT if item in imgs else "") + CF_BEACON + "</body>\n</html>\n")
    return out


# Friendlier names on the Shop page for a few eBay category names (the catalog's own filter keeps eBay's names).
FRIENDLY = {"Other US Event Stamp Covers": "Event Covers", "Other US Back of Book Stamps": "Back of Book",
            "Other US Stamp Covers": "Other U.S. Covers", "Possessions": "U.S. Possessions",
            "Victoria": "Victoria (Great Britain)", "Collections, Lots": "Collections & Lots"}
SHOP_START, SHOP_END = "<!-- CATALOG-CATEGORIES:START", "<!-- CATALOG-CATEGORIES:END -->"


def update_shop(rows):
    """Rewrite the Shop page's collector-category list (between the two markers) from today's listings, so every
    link opens a non-empty catalog filter. Only that block changes; returns the number of categories written."""
    path = os.path.join(HERE, "shop.html")
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    a, b = text.index(SHOP_START), text.index(SHOP_END)
    head_end = text.index("-->", a) + 3
    cats = {}
    for r in rows:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    nl = "\r\n" if "\r\n" in text[:500] else "\n"
    items = "".join(f'{nl}      <li><a href="catalog/?cat={esc(slug(k))}">{esc(FRIENDLY.get(k, k))}</a></li>'
                    for k, _ in sorted(cats.items(), key=lambda kv: (-kv[1], kv[0])))
    new = text[:head_end] + items + nl + "      " + text[b:]
    if new != text:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)
    return len(cats)


NEW_START, NEW_END, NEW_COUNT = "<!-- NEWLY-LISTED:START", "<!-- NEWLY-LISTED:END -->", 12
SHEET_START, SHEET_END, SHEET_COUNT = "<!-- CATEGORY-SHEET:START", "<!-- CATEGORY-SHEET:END -->", 8
# C2d (Claude 2026-11-04): the sheet draws each photo in a box SHEET_BOX_H CSS px tall (.photo-pane .pic, 8.5rem) and only
# 84-231 px wide, measured at 320-2560 px windows: up to 118 px under 360 px, half the window less 76 px up to 44rem, less
# 81 px up to 62rem (two columns), a quarter less 57 px up to 72rem (four columns), then 231 px. The photo fills the box
# keeping its shape, so it is drawn min(box width, SHEET_BOX_H x width / height) wide; a 1.75x-2x phone often needs no more
# pixels than the 1x copy has. Keep sheet_sizes in step with the .pane and .photo-pane CSS (a test checks those lines and
# the measured widths).
SHEET_BOX_H = 136


def sheet_sizes(w, h):
    """C2d: the sizes list for one category-sheet photo w x h pixels: how wide it is drawn at each window width (see above);
    every value is the measured box width rounded up, or the photo's own cap, whichever is smaller."""
    cap = (SHEET_BOX_H * w + h - 1) // h
    out = [f"(min-width: 72rem) {min(231, cap)}px"]
    for media, lo, hi, per, less in (("62rem", 191, 231, 4, 57), ("44rem", 271, 415, 2, 81), ("360px", 104, 276, 2, 76)):
        if cap <= lo:
            out.append(f"(min-width: {media}) {cap}px")
            continue
        if cap < hi:
            out.append(f"(min-width: {per * (cap + less)}px) {cap}px")
        out.append(f"(min-width: {media}) calc({100 // per}vw - {less}px)")
    out.append(f"{min(118, cap)}px")
    return ", ".join(out)
ABOUT_START, ABOUT_END = "<!-- ABOUT-KINDS:START", "<!-- ABOUT-KINDS:END -->"
FRESH_START, FRESH_END, FRESH_COUNT = "<!-- FEEDBACK-FRESH:START", "<!-- FEEDBACK-FRESH:END -->", 4
SALE_HERO = ("<!-- SALE-HERO:START", "<!-- SALE-HERO:END -->")
SALE_MARKED = ("<!-- SALE-MARKDOWNS:START", "<!-- SALE-MARKDOWNS:END -->")
SALE_ENDING = ("<!-- SALE-ENDING:START", "<!-- SALE-ENDING:END -->")
# "Ending soonest": 12 cards on show. The page is rebuilt once a day, so it also carries, hidden, every auction that can
# end before the next build (26 h covers the day plus slack) and 12 more after those; the browser hides an auction once
# it ends and brings up the next. ENDING_MAX caps the page if a very large batch ends inside one day.
ENDING_SHOWN, ENDING_HOURS, ENDING_MAX = 12, 26, 120


def replace_block(path, start, end, items, indent="      "):
    """Swap the text between two marker comments in a hand-written page; only that block changes."""
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    a, b = text.index(start), text.index(end)
    head_end = text.index("-->", a) + 3
    nl = "\r\n" if "\r\n" in text[:500] else "\n"
    new = text[:head_end] + "".join(nl + indent + i for i in items) + nl + indent + text[b:]
    if new != text:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)


def photo_card(r, imgs, attrs="", tag=""):
    """A perforated card with the listing's photo, linking to its catalog page (Home, Sale and Feedback)."""
    return (f'<li class="edged"{attrs}><a class="perf" href="catalog/item/{esc(r["item"])}.html">'
            f'<span class="slot"><img src="{esc(card_img(r["item"], imgs))}"{card_srcset(r["item"], imgs)} alt="{esc(r["title"])}" loading="lazy"></span>{tag}'
            f'<span class="t">{esc(r["title"])}</span><span class="c">{esc(FRIENDLY.get(r["category"], r["category"]))}</span></a></li>')


def newest_photographed(rows, imgs, n, avoid=()):
    """The n newest listings (highest item number) that have a photo, one per title, leaving out the items in `avoid`
    and any listing that shares a title with one of them."""
    titles = {r["title"] for r in rows if r["item"] in avoid}
    picked = []
    for r in sorted(rows, key=lambda r: r["item"], reverse=True):
        if r["item"] in imgs and r["item"] not in avoid and r["title"] not in titles:
            picked.append(r)
            titles.add(r["title"])
            if len(picked) == n:
                break
    return picked


def update_home(rows, imgs):
    """Home's "Newly listed": the 12 newest listings that have a photo, one per title, each linking to its catalog
    page. Returns the item numbers chosen."""
    picked = newest_photographed(rows, imgs, NEW_COUNT)
    replace_block(os.path.join(HERE, "index.html"), NEW_START, NEW_END, [photo_card(r, imgs) for r in picked])
    return [r["item"] for r in picked]


def update_home_sheet(rows, imgs, avoid=()):
    """Home's category sheet (Douglas 2026-10-15, "Photo storefront"): the largest categories that have at least one
    photographed listing, each tile showing that category's newest photographed stamp NOT already shown in Newly
    listed (`avoid`; falls back to one that is), linking to the catalog filtered to it. Returns the categories and
    the items whose photos the tiles show."""
    counts, face, fallback = {}, {}, {}
    for r in sorted(rows, key=lambda r: r["item"], reverse=True):
        counts[r["category"]] = counts.get(r["category"], 0) + 1
        if r["item"] in imgs:
            target = fallback if r["item"] in avoid else face
            target.setdefault(r["category"], r)
    for c, r in fallback.items():
        face.setdefault(c, r)
    cats = [c for c, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if c in face][:SHEET_COUNT]
    items = []
    for c in cats:
        n, r = counts[c], face[c]
        items.append(f'<li><a class="tile perf" href="catalog/?cat={esc(slug(c))}">'
                     f'<span class="pic"><img src="{esc(card_img(r["item"], imgs))}"{card_srcset_w(r["item"], imgs, sheet_sizes)} alt="{esc(r["title"])}" loading="lazy"></span>'
                     f'<b>{esc(FRIENDLY.get(c, c))}</b><span>{n} {"listing" if n == 1 else "listings"}</span></a></li>')
    replace_block(os.path.join(HERE, "index.html"), SHEET_START, SHEET_END, items)
    return cats, {face[c]["item"] for c in cats}


def about_tiles(rows, imgs, avoid=()):
    """About's "What you'll find": one tile per kind of stock that has a photographed listing today, in KINDS order.
    Each shows the kind's newest photographed stamp that no other tile or Home block shows (falling back to one
    Home shows, then to any), with the kind's listing count, and opens the catalog filtered to the kind.
    Returns the tiles and the items whose photos they show."""
    newest = sorted(rows, key=lambda r: r["item"], reverse=True)
    tiles, faces = [], []
    for k, label, test in KINDS:
        mine = [r for r in newest if test(r)]
        shot = [r for r in mine if r["item"] in imgs]
        if not shot:
            continue
        face = next((r for r in shot if r["item"] not in avoid and r["item"] not in faces),
                    next((r for r in shot if r["item"] not in faces), shot[0]))
        faces.append(face["item"])
        tiles.append(f'<li><a class="tile perf" href="catalog/?kind={k}">'
                     f'<span class="pic"><img src="{esc(card_img(face["item"], imgs))}"{card_srcset(face["item"], imgs)} alt="{esc(face["title"])}" loading="lazy"></span>'
                     f'<b>{esc(label)}</b><span>{len(mine)} on the shelf</span></a></li>')
    return tiles, set(faces)


VERSE_AUCTIONS = ["Our auctions start low and the clock's always ticking,",
                  "a sheet or a cover is yours for the picking.",
                  "So place a fair bid on the stamp you adore,",
                  "and combined shipping helps you save even more! - StampedeUSA"]
VERSE_MARKED = ["Our markdowns are running on eBay today,",
                "a friendlier price for the stamps on display.",
                "So pick out a favorite, or gather a few,",
                "with combined shipping, the savings add up too! - StampedeUSA"]
VERSE_SHELF = ["The shelf is all stocked and the stamps are on view,",
               "from sheets to old covers, there's something for you.",
               "So browse every page and then pick out a few,",
               "with combined shipping, the savings add up too! - StampedeUSA"]


def sale_blocks(rows, imgs, sale_rows, now):
    """The Sale page (Douglas 2026-10-16, "Polish Sale, About and Feedback"), true whether or not a markdown runs.
    A markdown shows only while data/sale_items.csv lists the item, the item is still listed, and the markdown's last
    day (sale_ends, eBay's Pacific date) has not passed; a blank or unreadable date never shows. "Ending soonest" is
    the auctions that have not ended at build time, soonest first, one per title, each carrying its end time so the
    browser hides it once it ends and brings up a spare (see ENDING_HOURS). Returns the three blocks' lines, the
    marked-down listings and the auctions listed."""
    live = {r["item"]: r for r in rows}
    today = (now - datetime.timedelta(hours=7)).date().isoformat()   # eBay's Pacific date at the 3:45 AM ET build
    marked, seen = [], set()
    for s in sale_rows:
        r = live.get((s.get("item") or "").strip())
        if r and r["item"] not in seen and re.fullmatch(r"\d{4}-\d{2}-\d{2}", (s.get("sale_ends") or "").strip()) \
                and s["sale_ends"].strip() >= today:
            marked.append(r)
            seen.add(r["item"])
    soon, titles = [], set()
    for r in sorted(rows, key=lambda r: (r.get("ends") or "", r["item"])):
        end = parse_utc(r.get("ends") or "")
        if r["format"] == "AUCTION" and r["item"] in imgs and end and end > now and r["title"] not in titles:
            soon.append(r)
            titles.add(r["title"])
    horizon = now + datetime.timedelta(hours=ENDING_HOURS)
    first_day = sum(1 for r in soon if parse_utc(r["ends"]) <= horizon)
    soon = soon[:min(max(first_day, ENDING_SHOWN) + ENDING_SHOWN, ENDING_MAX)]

    def verse(lines):
        return ['  <p class="verse">' + lines[0] + "<br>"] + [f"    {x}<br>" for x in lines[1:-1]] + [f"    {lines[-1]}</p>"]

    sale_tab = f'<a href="{STORE}?_tab=sales" target="stampede_ebay">eBay Sale tab</a>'
    if marked:
        n = len(marked)
        hero = (["<div>", "  <h1>Marked down, still marvelous.</h1>",
                 f'  <p class="lede">{n} {"stamp is" if n == 1 else "stamps are"} marked down on eBay right now. Same stamps, '
                 "same photos, a little friendlier on the wallet. Each listing shows its sale price on eBay.</p>"]
                + verse(VERSE_MARKED)
                + [f'  <a class="btn" href="{STORE}?_tab=sales" target="stampede_ebay">See every sale item</a>', "</div>",
                   '<div class="sticker perf edged" aria-hidden="true">',
                   '  <div class="frame"><b>On sale</b><span>Savings shown on every listing</span></div>', "</div>"])
    elif soon:
        hero = (["<div>", "  <h1>Starting low, ending soon.</h1>",
                 '  <p class="lede">Every StampedeUSA auction opens with a low starting bid, and auctions end every week. '
                 f"Here are the ones ending soonest. Markdowns, when we run them, are on our {sale_tab}.</p>"]
                + verse(VERSE_AUCTIONS)
                + ['  <a class="btn" href="catalog/?fmt=Auction">See every auction</a>', "</div>",
                   '<div class="sticker perf edged" aria-hidden="true">',
                   '  <div class="frame"><b>Starts low</b><span>Auctions end every week</span></div>', "</div>"])
    else:
        hero = (["<div>", "  <h1>Something for every album.</h1>",
                 '  <p class="lede">No auctions are running at the moment, so every stamp in the shop is Buy It Now, with '
                 f"combined shipping on multiple items. Markdowns, when we run them, are on our {sale_tab}.</p>"]
                + verse(VERSE_SHELF)
                + ['  <a class="btn" href="catalog/">Browse the catalog</a>', "</div>",
                   '<div class="sticker perf edged" aria-hidden="true">',
                   '  <div class="frame"><b>Buy It Now</b><span>Combined shipping</span></div>', "</div>"])
    shown_marked = [r for r in marked if r["item"] in imgs]
    markdowns = []
    if shown_marked:
        markdowns = (['<section class="block" id="on-sale">',
                      f'  <h2>Marked down now <a href="{STORE}?_tab=sales" target="stampede_ebay">See all on eBay</a></h2>',
                      '  <ul class="stamps">']
                     + ["    " + photo_card(r, imgs, tag='<span class="tag">Marked down</span>') for r in shown_marked]
                     + ["  </ul>",
                        '  <p class="note">Sale prices are always current on eBay. A stamp shown here may have sold or come '
                        "off sale since this page was made; if so, the full store has plenty more.</p>", "</section>"])
    ending = []
    if soon:
        ending = (['<section class="block" id="ending">',
                   f'  <h2>Ending soonest <a href="{STORE}?_sop=1" target="stampede_ebay">See them on eBay</a></h2>',
                   f'  <ul class="stamps" id="ending-cards" data-show="{ENDING_SHOWN}">']
                  + ["    " + photo_card(r, imgs, attrs=f' data-ends="{esc(r["ends"])}"' + (" hidden" if i >= ENDING_SHOWN else ""))
                     for i, r in enumerate(soon)]
                  + ["  </ul>",
                     f'  <p class="note" id="ending-none" hidden>These auctions have ended since this page was made. '
                     f'<a href="{STORE}?LH_Auction=1" target="stampede_ebay">See the auctions running now on eBay</a>.</p>',
                     '  <p class="note">Time left and the current bid are always on eBay. Every card opens the stamp\'s own '
                     "page, one click from its listing.</p>", "</section>"])
    return {"hero": hero, "markdowns": markdowns, "ending": ending}, marked, soon


def update_sale(rows, imgs, sale_rows, now):
    blocks, marked, soon = sale_blocks(rows, imgs, sale_rows, now)
    path = os.path.join(HERE, "sale.html")
    replace_block(path, *SALE_HERO, blocks["hero"])
    replace_block(path, *SALE_MARKED, blocks["markdowns"], indent="  ")
    replace_block(path, *SALE_ENDING, blocks["ending"], indent="  ")
    return marked, soon


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


# ---- moved pages (Claude 2026-11-15; see MOVED_CSV above) ----

def title_key(t):
    """A listing title compared the way a relist repeats it: entities decoded, case and spacing ignored."""
    return re.sub(r"\s+", " ", html.unescape(t)).strip().lower()


def page_title(text):
    """The listing title an item page was built for, read from its <title>; None for a moved page or no such title."""
    if MOVED_MARK in text:
        return None
    m = re.search(r"<title>(.*?) \| StampedeUSA</title>", text, re.S)
    return html.unescape(m.group(1)) if m else None


def load_moved():
    """The record of item pages that have left the catalog, {item: row}. A row that is not whole (no item number, no
    title, no date) is left out rather than stopping the build: this record is the one thing the moved pages keep from
    day to day, and the daily catalog never waits on it. Reads either line ending (git on Windows checks the file out
    with CRLF)."""
    path = os.path.join(HERE, MOVED_CSV)
    out = {}
    for r in read_csv(path) if os.path.exists(path) else []:
        item, title, removed = (r.get("item") or "").strip(), r.get("title") or "", (r.get("removed") or "").strip()
        if item.isdigit() and title.strip() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", removed):
            out[item] = {"item": item, "title": title, "removed": removed}
    return out


def write_moved(moved):
    """Sorted by item number, LF line ends: every build writes it, so the file never depends on how git checked it out."""
    with open(os.path.join(HERE, MOVED_CSV), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["item", "title", "removed"], lineterminator="\n")
        w.writeheader()
        for k in sorted(moved):
            w.writerow({x: moved[k][x] for x in ("item", "title", "removed")})


def drop_returned(moved, live):
    """A listing that dropped out of one export and is live again is not 'moved': its row goes. Returns the items dropped."""
    back = [k for k in moved if k in live]
    for k in back:
        del moved[k]
    return back


def note_removed(moved, item_dir, live, today):
    """Before the catalog folder is rebuilt: record each item page whose listing has gone (not live, not yet recorded,
    not itself a moved page). Returns how many rows were added."""
    added = 0
    for f in sorted(os.listdir(item_dir)) if os.path.isdir(item_dir) else []:
        m = re.fullmatch(r"(\d+)\.html", f)
        if not m or m.group(1) in live or m.group(1) in moved:
            continue
        with open(os.path.join(item_dir, f), encoding="utf-8") as fh:
            t = page_title(fh.read())
        if t:
            moved[m.group(1)] = {"item": m.group(1), "title": t, "removed": today}
            added += 1
    return added


def moved_targets(moved, rows):
    """{old item: live row} for each recorded old address whose title matches exactly one live listing."""
    live = {r["item"] for r in rows}
    by_key = {}
    for r in rows:
        by_key.setdefault(title_key(r["title"]), []).append(r)
    out = {}
    for old, rec in moved.items():
        hits = by_key.get(title_key(rec["title"]), [])
        if old not in live and len(hits) == 1:
            out[old] = hits[0]
    return out


def build_moved(r):
    """The page left at an old address: sends the visitor (and Google) on to the stamp's live page at once."""
    url = f"/catalog/item/{r['item']}.html"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(r['title'])} | StampedeUSA</title>
<meta http-equiv="refresh" content="0; url={url}">
<link rel="canonical" href="{SITE}{url}">
{MOVED_MARK} content="{esc(r['item'])}">
<link rel="icon" href="/images/icon-32.png" type="image/png" sizes="32x32">
</head>
<body>
<p>Now listed here: <a href="{url}">{esc(r['title'])}</a>.</p>
</body>
</html>
"""


# ---- issue pages (Claude 2026-11-21; see ISSUE_DIR above) ----
# A page has three states and keeps its address in all of them: one listing (the item page's own layout, with the one
# filled button to the eBay listing), several listings (a card and an outlined eBay button for each; none leads), and no
# listing (the facts and the nearby issues carry the page; it is never hidden from search engines and never redirects).
# The build knows only which titles are mapped to a number, not what is in stock, so the no-listing words say "filed
# under", never that we have none. Rule 2: every fact shown is a checked field copied as written, with its source named.

def issue_listing_card(r, imgs):
    """One live listing on its issue's page: the catalog's card (it opens the listing's catalog page), then a button
    to the eBay listing itself."""
    fmt = FORMAT.get(r["format"], r["format"])
    return (f'<li><a class="card perf edged" href="/catalog/item/{esc(r["item"])}.html">'
            f'{picture(r["item"], imgs, r["title"], r["category"], ("ph", "tx"))}'
            f'<span class="badge">{esc(fmt)}</span><span class="t">{esc(r["title"])}</span>'
            f'<span class="c">{esc(r["category"])}</span></a>'
            f'<a class="btn alt" href="{esc(r["ebay_url"])}" target="stampede_ebay" '
            f'aria-label="See it on eBay: {esc(r["title"])}">See it on eBay</a></li>')


def issue_card(key, f, r, imgs):
    """Another issue as a card: the photo of its newest photographed listing, then its number, name and date. It opens
    that issue's page, so the stable pages link to each other."""
    return (f'<li class="edged"><a class="card perf" href="{issue_url(key)}">'
            f'<span class="ph"><img src="/{esc(card_img(r["item"], imgs))}"{card_srcset(r["item"], imgs, "/")} '
            f'alt="{esc(r["title"])}" loading="lazy"></span>'
            f'<span class="t">Scott #{esc(scott_text(key))}: {esc(f["issue"])}</span>'
            f'<span class="c">{esc(f["issued"])}</span></a></li>')


def build_issue(key, keys, facts, shelf, imgs, meta, us=None):
    """One issue page. `keys` is issue_keys(): every Scott number with a page, in catalog order. `shelf` is issue_shelf()."""
    f, n, i = facts[key], scott_text(key), keys.index(key)
    mine = shelf.get(key, [])
    shot = next((r for r in mine if r["item"] in imgs), None)
    out = head(f"Scott #{n}: {f['issue']}, {f['issued']} | StampedeUSA",
               f"Scott #{n}, {f['issue']}: issued {f['issued']}, face value {f['face']}. Checked facts, and our eBay "
               "listings of this issue when it is on the shelf.",
               SITE + issue_url(key), imgs[shot["item"]] if shot else OG_IMAGE)
    out += (f'  <p class="crumbs"><a href="/catalog/">Catalog</a> &rsaquo; '
            f'<a href="/catalog/{ISSUE_DIR}/">Scott numbers</a></p>\n')
    h1 = f'      <h1>Scott #{esc(n)} <span>{esc(f["issue"])}</span></h1>\n'
    key_line = f'      <p class="key">Face value {esc(f["face"])}. Issued {esc(f["issued"])}.</p>\n'
    asof = f'      <p class="asof">Listings as of {esc(meta.get("as_of", ""))}.</p>\n'
    if len(mine) == 1:
        r = mine[0]
        page = f'/catalog/item/{esc(r["item"])}.html'
        out += (f'  <div class="item">\n    <div class="item-stamp perf edged"><div class="frame"><a href="{page}">'
                f'{picture(r["item"], imgs, r["title"], r["category"], ("ph", "tx"), main=True)}</a></div></div>\n'
                f'    <div class="buy">\n{h1}{key_line}'
                f'      <a class="btn" href="{esc(r["ebay_url"])}" target="stampede_ebay">See it on eBay</a>\n'
                f'      <p class="note">On the shelf now: <a href="{page}">{esc(r["title"])}</a>. '
                f'Price, bids and every photo are on the eBay listing.</p>\n{asof}    </div>\n  </div>\n')
        tail = " The eBay listing shows this item's own photos and condition."
    elif mine:                                  # the cards come straight under the heading; the words about them follow
        out += (f'  <div class="item solo">\n    <div class="buy">\n{h1}{key_line}    </div>\n  </div>\n'
                '  <section class="related shelf" aria-labelledby="shelf-h"><h2 id="shelf-h">On the shelf now</h2>\n'
                '  <ul class="stamps">\n' + "\n".join("    " + issue_listing_card(r, imgs) for r in mine)
                + f'\n  </ul>\n      <p class="note">{len(mine)} listings of this issue are on the shelf. Each button '
                f'opens its listing on eBay, where the price, bids and every photo are current.</p>\n{asof}  </section>\n')
        tail = " Each eBay listing shows that item's own photos and condition."
    elif us_picture(key):                       # nothing on the shelf: a picture of the real stamp, credited
        out += (f'  <div class="item">\n    <div class="item-stamp perf edged"><div class="frame"><span class="ph">'
                f'<img src="{us_picture(key)}" alt="Scott #{esc(n)}, {esc(f["issue"])}"></span></div></div>\n'
                f'    <div class="buy">\n{h1}{key_line}      <a class="btn" href="/catalog/">Browse the full catalog</a>\n'
                f'      <p class="note">{esc((us or {}).get(key, {}).get("credit", "Picture"))}. It is not an item for sale.</p>\n'
                '    </div>\n  </div>\n')
        tail = ""
    else:                                       # the facts lead; the words about the shelf come after them, below
        out += (f'  <div class="item solo">\n    <div class="buy">\n{h1}{key_line}'
                '      <a class="btn" href="/catalog/">Browse the full catalog</a>\n    </div>\n  </div>\n')
        tail = ""
    li = lambda label, text: f"      <li><b>{label}</b><span>{esc(text)}</span></li>\n"
    ref = ""
    if mine and us_picture(key):                # a listing may be a cover: the stamp itself is always shown, credited
        ref = (f'    <figure class="refpic"><img src="{us_picture(key)}" alt="The stamp: Scott #{esc(n)}, {esc(f["issue"])}" '
               f'loading="lazy"><figcaption>{esc((us or {}).get(key, {}).get("credit", "Picture"))}.</figcaption></figure>\n')
    out += ('  <section class="issue" aria-labelledby="issue-h">\n    <h2 id="issue-h">About this issue</h2>\n' + ref +
            '    <ul class="facts">\n' + "".join(li(label, f[k]) for k, label in ISSUE_FIELDS if f.get(k))
            + f'    </ul>\n    <p class="note">{issue_sources([f], tail)}</p>\n  </section>\n')
    if not mine:                                # said after the facts, so the page leads with what it knows
        out += ('  <section class="issue" aria-labelledby="shelf-h">\n    <h2 id="shelf-h">On the shelf</h2>\n'
                '    <p class="note">No listing is filed under this issue today. This page is rebuilt every morning '
                f'from our eBay listings.</p>\n{asof}  </section>\n')
    # the other numbers of the same issue (issue_box's rule: the same name and the same date), each with its own page
    also = [k for k in keys if k != key and facts[k]["issue"] == f["issue"] and facts[k]["issued"] == f["issued"]]
    if also:
        out += ('  <section class="issue" aria-labelledby="also-h">\n    <h2 id="also-h">Also in this issue</h2>\n'
                '    <ul class="facts">\n'
                + "".join(li(f'<a href="{issue_url(k)}">Scott #{esc(scott_text(k))}</a>',
                             ", ".join(v for v in (facts[k].get("design"), facts[k]["face"]) if v)) for k in also)
                + f'    </ul>\n    <p class="note">{issue_sources([facts[k] for k in also], "")}</p>\n  </section>\n')
    # the nearest other numbers that have a photographed listing, working outwards from this one; never a number already
    # named above, and never the same listing twice (a lot is filed under every number it names)
    near, seen = [], {r["item"] for r in mine}
    for d in range(1, len(keys)):
        if len(near) >= ISSUE_RELATED:
            break
        for j in (i + d, i - d):
            k = keys[j] if 0 <= j < len(keys) else None
            r = (next((r for r in shelf.get(k, []) if r["item"] in imgs and r["item"] not in seen), None)
                 if k and k not in also else None)
            if r and len(near) < ISSUE_RELATED:
                near.append((j, k, r))
                seen.add(r["item"])
    if near:
        out += ('  <section class="related" aria-labelledby="more-h"><h2 id="more-h">More issues on the shelf</h2>\n'
                '  <ul class="stamps">\n' + "\n".join("    " + issue_card(k, facts[k], r, imgs) for _, k, r in sorted(near))
                + '\n  </ul>\n  <p class="note">Names and dates checked against the Scott catalog or USPS; each '
                "issue's page names its source.</p></section>\n")
    # the number before and the number after in catalog order (plain links: these pages are not one paginated series)
    before = f'<a href="{issue_url(keys[i - 1])}">Scott #{esc(scott_text(keys[i - 1]))}</a>' if i else ""
    after = f'<a href="{issue_url(keys[i + 1])}">Scott #{esc(scott_text(keys[i + 1]))}</a>' if i + 1 < len(keys) else ""
    out += (f'  <nav class="pager" aria-label="More Scott numbers">{before}<a href="/catalog/{ISSUE_DIR}/">'
            f'All Scott numbers</a>{after}</nav>\n'
            '  <p class="note"><a href="/catalog/">Back to the full catalog</a></p>\n' + FOOT + CF_BEACON + "</body>\n</html>\n")
    return out


def build_issue_index(keys, facts, shelf, meta):
    """/catalog/issue/: every issue page in catalog order, in sections (plain numbers by the thousand, then one section
    per lettered prefix), each row with the number, the issue's name, date and face value and today's listing count."""
    n, listed = len(keys), sum(1 for k in keys if shelf.get(k))
    out = head(f"Stamps by Scott number: {n} checked issues | StampedeUSA",
               f"Find a stamp by Scott number: {n} issues with facts checked against the Scott catalog or USPS, and "
               "StampedeUSA's listings of each. Every listing opens on eBay.",
               f"{SITE}/catalog/{ISSUE_DIR}/", OG_IMAGE)
    groups = {}                                  # {section anchor: its numbers}; an anchor never depends on its position
    for k in keys:
        prefix, number, _ = scott_parts(k)
        groups.setdefault(f"scott-{prefix.lower()}" if prefix else f"scott-{number // 1000 * 1000}", []).append(k)
    parts = [(anchor, ks, f"#{scott_text(ks[0])}" + (f" to #{scott_text(ks[-1])}" if len(ks) > 1 else ""))
             for anchor, ks in groups.items()]
    out += f"""  <section class="hero">
    <p class="crumbs"><a href="/catalog/">Catalog</a> &rsaquo; Scott numbers</p>
    <h1>Find it by Scott number.</h1>
    <p class="lede">{n} stamp issues with facts checked against the Scott catalog or USPS, in catalog order;
      each number's page names its source. {listed} {"is" if listed == 1 else "are"} on the shelf today, and every listing
      opens on eBay, where the price, bids and photos are always current.</p>
    <p class="asof">Listings as of {esc(meta.get("as_of", ""))}.</p>
    <nav class="jump" aria-label="Number ranges"><ul>
"""
    out += "".join(f'      <li><a href="#{anchor}">{esc(words)}</a></li>\n' for anchor, _, words in parts)
    out += "    </ul></nav>\n  </section>\n"
    for anchor, ks, words in parts:
        out += (f'  <section class="related" id="{anchor}" aria-labelledby="{anchor}-h"><h2 id="{anchor}-h">Scott {esc(words)}</h2>\n'
                '  <ul class="numbers">\n')
        for k in ks:
            f, c = facts[k], len(shelf.get(k, []))
            out += (f'    <li><a href="{issue_url(k)}">Scott #{esc(scott_text(k))}</a><span class="what">{esc(f["issue"])} &middot; '
                    f'{esc(f["issued"])} &middot; {esc(f["face"])}</span>'
                    + (f'<span class="on">{c} listing{"" if c == 1 else "s"}</span>' if c else "") + "</li>\n")
        out += "  </ul></section>\n"
    out += '  <p class="note"><a href="/catalog/">Back to the full catalog</a></p>\n' + FOOT + CF_BEACON + "</body>\n</html>\n"
    return out


# ---- Home's shelf line (Claude 2026-12-22): today's count of live listings, auctions and Buy It Now, each a link ----
SHELF_START, SHELF_END = "<!-- STORE-SHELF:START", "<!-- STORE-SHELF:END -->"


def shelf_line(rows, meta):
    """The pills under Home's banner: how many listings are live, by buying format, counted from the day's feed (so the
    numbers are exactly what the catalog's filters show), then the eBay store itself. No price, no claim beyond the count."""
    n = len(rows)
    auctions = sum(1 for r in rows if r["format"] == "AUCTION")
    fixed = sum(1 for r in rows if r["format"] == "FIXED_PRICE")
    items = [f'<li><a href="catalog/"><b>{n}</b> listings live</a></li>']
    if auctions:
        items.append(f'<li><a href="catalog/?fmt=Auction"><b>{auctions}</b> auction{"s" if auctions != 1 else ""}</a></li>')
    if fixed:
        items.append(f'<li><a href="catalog/?fmt=Buy%20It%20Now"><b>{fixed}</b> Buy It Now</a></li>')
    items.append(f'<li><a href="{STORE}" target="stampede_ebay">All of it on eBay, as of {esc(meta.get("as_of", ""))}</a></li>')
    return items


# ---- Research (Claude 2026-12-22; Douglas: "support research on stamps upon keyword search") ----
# One page, /research.html, that answers a keyword with everything the site knows: the checked issue facts
# (data/issue_facts.csv), the per-listing fact lists (data/about.csv), the stories (data/stories.csv) and the live
# listings. The build writes the page and assets/research.json; the page's script searches that file in the browser.
# Nothing new is claimed: every fact, story and title here already stands on an item page or an issue page under the
# same rules (checked facts only, no price, no condition grade).
RESEARCH_PAGE, RESEARCH_DATA = "research.html", os.path.join("assets", "research.json")
# from Douglas's "Reference & Learning" bookmarks, dealer pages left out (website rule: dealer and marketplace pages stay out)
NPM = "https://postalmuseum.si.edu/"
RESEARCH_LINKS = [
    ("National Postal Museum: about US stamps", NPM + "exhibition/about-us-stamps"),
    ("Small Bank Note issues, 1890-1893", NPM + "exhibition/about-us-stamps-classic-period-1847-1893-american-bank-note-company-1879-1893/small-bank"),
    ("Bureau period, 1894-1939", NPM + "exhibition/about-us-stamps/bureau-period-1894-1939"),
    ("Design It! a stamp design lesson (PDF)", NPM + "sites/default/files/education/pdfs/design-it-lesson-1.pdf"),
    ("American Philatelic Society", "https://stamps.org/"),
    ("Free stamp album pages", "https://stamps.org/stamp-albums"),
    ("Nondenominated stamps and their values (PDF)", "https://stamps.org/Portals/0/albums/Nondenominated.pdf"),
    ("US Scott-listed revenue stamps, an overview", "http://www.rdhinstl.com/revs.htm"),
    ("Mailin' It!, the USPS podcast", "https://usps-mailin-it.simplecast.com/"),
    ("The Symbolism of Postage Stamps (JSTOR)", "https://www.jstor.org/stable/260594"),
]
RESEARCH_TRIES = ["Lindbergh", "C10", "Columbian", "airmail", "1869", "revenue", "first flight", "Washington"]
RESEARCH_FACTS = ("purpose", "issued", "first_day", "face", "color", "design", "designer", "printing", "perf", "format")


# ---- every US stamp (Douglas 2026-12-22: "researchable information on every US Stamp"; our own photo where the stamp is on
# the shelf, a picture of the real stamp where it is not). data/us_stamps.csv and images/us/ come from the National Postal
# Museum's CC0 records (tools/us_stamps.py); data/issue_facts.csv adds the numbers we have checked ourselves. A number in
# neither is left out: nothing about a stamp is filled in from memory.
US_DATA, US_PICS = os.path.join("assets", "us_stamps.json"), "images/us"
US_TITLE = re.compile(r"Scott\s*#\s*([A-Z]{0,4}[1-9]\d{0,3}[A-Za-z]?)\s*\(")


US_ART = {}     # data/us_art.csv: {number: the file it shares with its set}. USPS art, used with credit (Douglas)


def load_us():
    """{Scott number: its row}: the museum's (data/us_stamps.csv), then data/us_more.csv for numbers it lacks (our own
    photos, and public-domain Wikimedia Commons files that state their Scott number). Empty when the files are missing."""
    out = {}
    for name in ("us_stamps.csv", "us_more.csv", "us_names.csv"):  # us_names: number, name and date only, no picture
        path = os.path.join(HERE, "data", name)
        for r in read_csv(path) if os.path.exists(path) else []:
            # these files write 1379a as the catalog does; keys everywhere else are 1379A, and a row not re-keyed is lost
            r["scott"] = re.sub(r"(?<=\d)[a-z]$", lambda x: x.group().upper(), r["scott"])
            if not scott_parts(r["scott"]):
                continue
            if r["scott"] not in out:
                if name == "us_names.csv":
                    out[r["scott"]] = {"note": "", "credit": "", "url": "", **r}
                else:
                    out[r["scott"]] = {"note": "", "credit": "National Postal Museum picture", **r}
            elif r.get("credit") and us_picture(r["scott"]):
                out[r["scott"]]["credit"] = r["credit"]           # the museum has the record, the picture came from here
    path = os.path.join(HERE, "data", "us_art.csv")
    US_ART.clear()
    for r in read_csv(path) if os.path.exists(path) else []:
        if r["scott"] in out:
            US_ART[r["scott"]] = r["file"]
            out[r["scott"]].update(credit=r["credit"], url=r["url"])
    return out


US_GROUP = re.compile(r"\b(lot|set|collection)\b|#\S+ [A-Z]*\d+[a-z]? ", re.I)
US_NOT_STAMP = re.compile(r"\b(cover|fdc|first day|postcard|post card|folded letter)\b", re.I)


def us_picture(key):
    """The picture's address, spelled as the file is on disk: GitHub Pages is case-sensitive, Windows is not."""
    folder, want = os.path.join(HERE, *US_PICS.split("/")), US_ART.get(key, key + ".jpg").lower()
    if not os.path.exists(os.path.join(folder, want)):
        return ""
    name = next((f for f in os.listdir(folder) if f.lower() == want), "")
    return f"/{US_PICS}/{name}" if name else ""


def us_runs(keys):
    """["1", "2", "3", "7A"] as "1\u20133, 7A"."""
    out, run = [], []
    for k in keys + [""]:
        if run and k.isdigit() and int(k) == int(run[-1]) + 1:
            run.append(k)
            continue
        if run:
            out += [f"{run[0]}\u2013{run[-1]}"] if len(run) > 2 else run
        run = [k] if k.isdigit() else []
        if k and not run:
            out.append(k)
    return ", ".join(out)


def us_shared(entries):
    """Mark each entry whose picture file is byte-for-byte also another number's (a pane or set picture): the page says so."""
    photos = {}
    for e in entries:
        if e.get("own"):
            photos.setdefault(e["p"], []).append(e)
    for group in photos.values():
        if len(group) > 1:
            for e in group:
                e["grp"] = 1
    same = {}
    for e in entries:
        if e.get("p") and not e.get("own"):
            with open(os.path.join(HERE, *e["p"].lstrip("/").split("/")), "rb") as fh:
                same.setdefault(hashlib.sha1(fh.read()).hexdigest(), []).append(e)
    for group in same.values():
        if len(group) > 1:
            keys = [e["k"] for e in group]
            nums = [int(k) for k in keys if k.isdigit()]
            run = len(nums) == len(keys) and len(keys) > 2 and max(nums) - min(nums) == len(nums) - 1
            text = f"{min(nums)}\u2013{max(nums)}" if run else ", ".join(keys)
            if len(keys) > 8 and not run:       # a 50-stamp pane split by lettered numbers: say runs, not every one
                text = us_runs(keys)
            for e in group:
                e["sh"] = text


def us_shelf(rows, issues):
    """{Scott number: its live listings, newest first}: the checked title map first, else the one number that leads the title."""
    shelf = {}
    for r in sorted(rows, key=lambda r: r["item"], reverse=True):
        if r["category"] == "Possessions":      # Philippines #423 and Ryukyu #15 are not US #423 and #15
            continue
        scotts = issues[1].get(r["title"])
        if not scotts:
            m = US_TITLE.match(r["title"])
            scotts = [m.group(1).upper()] if m and r["title"].count("#") == 1 else []
        for s in dict.fromkeys(scotts):
            shelf.setdefault(s, []).append(r)
    return shelf


def us_data(rows, imgs, issues, us):
    facts, shelf, labels, out = issues[0], us_shelf(rows, issues), dict(ISSUE_FIELDS), []
    for k in issue_keys({**us, **facts}):
        m, f = us.get(k, {}), facts.get(k, {})
        mine = shelf.get(k, [])
        e = {"k": scott_text(k), "n": m.get("name") or f.get("issue", ""), "y": f.get("issued") or m.get("year", "")}
        if f:
            e["u"] = issue_url(k)
            e["f"] = [[labels[x], f[x]] for x in RESEARCH_FACTS if f.get(x)]
        if m:
            e["d"], e["m"], e["by"] = m["note"], m["url"], m["credit"]
        if mine:
            e["s"] = [[r["item"], r["title"]] for r in mine[:4]]
            e["c"] = len(mine)
        own = next((r for r in mine if r["item"] in imgs and not US_NOT_STAMP.search(r["title"])), None)
        if us_picture(k):                       # the stamp itself; what we have for sale is listed beside it
            e["p"] = us_picture(k)
        elif own:
            e["p"], e["own"] = "/" + card_img(own["item"], imgs), 1
            if US_GROUP.search(own["title"]):
                e["grp"] = 1                    # a photo of several stamps, not of this one alone
        out.append(e)
    us_shared(out)
    us_design(out)
    return out


def us_design(entries):
    """data/us_design.csv: a number with no picture of its own borrows one from a number of the same design, and says so."""
    path = os.path.join(HERE, "data", "us_design.csv")
    by_key = {e["k"].upper(): e for e in entries}
    pictured = {k: e for k, e in by_key.items() if e.get("p") and not e.get("own")}
    for r in read_csv(path) if os.path.exists(path) else []:
        e, d = by_key.get(r["scott"].upper()), pictured.get(r["donor"].upper())
        if e and d and (not e.get("p") or e.get("own") and e.get("grp")):
            e.pop("own", None), e.pop("grp", None)
            e.update(p=d["p"], by=d.get("by", ""), m=d.get("m", ""), like=d["k"], diff=r["differs"])


def research_data(rows, imgs, meta, issues, stories, about, keys, shelf):
    """What the research page searches, as plain data. issues: one per issue page. items: one per listing title (the
    newest listing of that title), with its fact rows from about.csv. stories: one per different story text."""
    facts = issues[0]
    labels = dict(ISSUE_FIELDS)
    out_issues = []
    for k in keys:
        f = facts[k]
        out_issues.append({"k": scott_text(k), "n": f.get("issue", ""), "u": issue_url(k), "l": len(shelf.get(k, [])),
                           "f": [[labels[x], f[x]] for x in RESEARCH_FACTS if f.get(x)]})
    by_title = {}
    for r in sorted(rows, key=lambda r: r["item"], reverse=True):
        by_title.setdefault(r["title"], []).append(r)
    out_items, out_stories, seen = [], [], set()
    for title, group in by_title.items():
        r = group[0]
        a = about.get(title)
        extra = [[k, v] for k, v in (json.loads(a["rows"]) if a else [])]
        it = {"i": r["item"], "t": title, "c": FRIENDLY.get(r["category"], r["category"]),
              "f": FORMAT.get(r["format"], r["format"]), "n": len(group), "x": extra}
        scotts = issues[1].get(title) or []
        if scotts and all(s in facts and scott_parts(s) for s in scotts):   # issue_box's rule: never described in part
            it["s"] = [scott_text(s) for s in dict.fromkeys(scotts)]       # a search for the issue's facts finds its listings
        if r["item"] in imgs:
            it["p"] = "/" + card_img(r["item"], imgs)
        out_items.append(it)
        s = stories.get(title)
        if s and s["story"] not in seen:
            seen.add(s["story"])
            out_stories.append({"h": s["headline"], "s": s["story"], "i": r["item"], "t": title})
    return {"as_of": meta.get("as_of", ""), "issues": out_issues, "items": out_items, "stories": out_stories}


RESEARCH_SCRIPT = r"""<script>
(function () {
  var q = document.getElementById('q'), box = document.getElementById('results'), sum = document.getElementById('rsum');
  var start = document.getElementById('rstart'), data = null, stamps = [], timer = 0;
  function norm(s) {
    return (' ' + String(s).toLowerCase().replace(/&/g, ' and ').replace(/air[\s-]*(mail|post)/g, 'airmail')
      .replace(/[^a-z0-9]+/g, ' ') + ' ');
  }
  function words(s) {
    return norm(s.replace(/scott\s*#?\s*/ig, ' ').replace(/#/g, ' ')).trim().split(' ').filter(Boolean);
  }
  // a word with a digit must match a whole word (10 never finds 1025); a plain word may start a longer one (flight, flights)
  function hit(hay, w) { return hay.indexOf(' ' + w + (/\d/.test(w) ? ' ' : '')) !== -1; }
  function score(rec, ws) {
    var s = 0;
    for (var i = 0; i < ws.length; i++) {
      if (hit(rec.a, ws[i])) s += 3; else if (hit(rec.b, ws[i])) s += 1; else return 0;
    }
    return s;
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function marked(text, ws) {
    var span = document.createElement('span');
    if (!ws.length) { span.textContent = text; return span; }
    var parts = ws.map(function (w) { return w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }).sort(function (a, b) { return b.length - a.length; });
    var re = new RegExp('(^|[^A-Za-z0-9])(' + parts.join('|') + ')', 'ig'), last = 0, m;
    while ((m = re.exec(text))) {
      var at = m.index + m[1].length;
      span.appendChild(document.createTextNode(text.slice(last, at)));
      span.appendChild(el('mark', '', m[2]));
      last = at + m[2].length;
    }
    span.appendChild(document.createTextNode(text.slice(last)));
    return span;
  }
  function excerpt(text, ws) {
    var low = text.toLowerCase(), at = -1;
    ws.forEach(function (w) { var i = low.indexOf(w); if (i !== -1 && (at === -1 || i < at)) at = i; });
    if (at < 140 || text.length < 320) return text.length > 320 ? text.slice(0, 300).replace(/\s+\S*$/, '') + ' ...' : text;
    var from = text.lastIndexOf(' ', at - 110) + 1, cut = text.slice(from, from + 300).replace(/\s+\S*$/, '');
    return '... ' + cut + (from + 300 < text.length ? ' ...' : '');
  }
  function group(id, title, n, note) {
    var s = el('section', 'rgroup'); s.id = id;
    var h = el('h2', '', title); h.appendChild(el('small', '', n + (note || '')));
    s.appendChild(h); return s;
  }
  function link(href, text, cls) { var a = el('a', cls || '', text); a.href = href; return a; }
  function stampCard(r, ws) {
    var li = el('li', 'rcard uscard');
    var fig = el('figure');
    if (r.p) {
      var im = el('img'); im.src = r.p; im.loading = 'lazy'; im.alt = 'Scott #' + r.k + (r.n ? ', ' + r.n : '');
      if (r.own) { var own = link('/catalog/item/' + r.s[0][0] + '.html', ''); own.appendChild(im); fig.appendChild(own); } else fig.appendChild(im);
      var by = r.grp ? 'Our photo of a group that includes this stamp' : r.own ? 'Our photo, on the shelf now' : (r.by || '');
      if (r.sh) by = 'One picture for #' + r.sh + '. ' + by;
      if (r.like) by = 'Picture of #' + r.like + ', same design (this number differs: ' + r.diff + '). ' + by;
      fig.appendChild(el('figcaption', '', by));
    } else fig.appendChild(el('figcaption', 'nopic', 'No free picture yet'));
    li.appendChild(fig);
    li.appendChild(el('p', 'rk', 'Scott #' + r.k + (r.y ? ' \u00b7 ' + r.y : '')));
    var h = el('h3'); h.appendChild(marked(r.n || ('Scott #' + r.k), ws)); li.appendChild(h);
    if (r.f) {
      var dl = el('dl');
      r.f.slice(0, 5).forEach(function (f) { dl.appendChild(el('dt', '', f[0])); var dd = el('dd'); dd.appendChild(marked(f[1], ws)); dl.appendChild(dd); });
      li.appendChild(dl);
    }
    if (r.d) { var d = el('p'); d.appendChild(marked(excerpt(r.d, ws), ws)); li.appendChild(d); }
    if (r.s) {
      var shelf = el('div', 'onshelf');
      shelf.appendChild(el('strong', '', 'On the shelf now'));
      r.s.forEach(function (s) { shelf.appendChild(link('/catalog/item/' + s[0] + '.html', s[1])); });
      li.appendChild(shelf);
    }
    var more = el('p', 'rmore');
    var add = function (a) { if (more.childNodes.length) more.appendChild(document.createTextNode(' \u00b7 ')); more.appendChild(a); };
    if (r.u) add(link(r.u, 'All the facts'));
    if (r.m) { var m = link(r.m, /wikimedia/.test(r.m) ? 'Picture source' : /(usps\.com|stampsforever\.com)\//.test(r.m) ? 'USPS page' : /postalmuseum/.test(r.m) ? 'Museum record' : 'Source'); m.target = '_blank'; m.rel = 'noopener'; add(m); }
    li.appendChild(more);
    return li;
  }
  function stampList(list, ws) {
    var ul = el('ul', 'rlist uslist');
    list.forEach(function (r) { ul.appendChild(stampCard(r, ws)); });
    return ul;
  }
  var SETS = [['1-99', '', 1, 99], ['100-299', '', 100, 299], ['300-499', '', 300, 499], ['500-699', '', 500, 699],
    ['700-999', '', 700, 999], ['1000-1499', '', 1000, 1499], ['1500-1999', '', 1500, 1999], ['2000-2499', '', 2000, 2499],
    ['2500-2999', '', 2500, 2999], ['3000-3499', '', 3000, 3499], ['3500-3999', '', 3500, 3999], ['4000-4499', '', 4000, 4499],
    ['4500-4999', '', 4500, 4999], ['5000-5499', '', 5000, 5499], ['5500 and up', '', 5500, 99999],
    ['Airmail', 'C'], ['Revenue', 'R'], ['Official', 'O'], ['Newspaper', 'PR'], ['Postage due', 'J'], ['Others', null]];
  function inSet(r, s) {
    var m = /^([A-Z]*)(\d+)/.exec(r.k), p = m[1], n = +m[2];
    if (s[1] === '') return !p && n >= s[2] && n <= s[3];
    if (s[1] === 'R') return p.charAt(0) === 'R';
    if (s[1] === null) return ['', 'C', 'O', 'PR', 'J'].indexOf(p) === -1 && p.charAt(0) !== 'R';
    return p === s[1];
  }
  var open = '';
  function browse() {
    var s = el('section', 'rgroup'); s.id = 'r-all';
    var h = el('h2', '', 'US stamps listed here'); h.appendChild(el('small', '', stamps.length + ' Scott numbers'));
    s.appendChild(h);
    var chips = el('ul', 'tries'), where = el('div');
    SETS.forEach(function (set) {
      var n = stamps.filter(function (r) { return inSet(r, set); });
      if (!n.length) return;
      var li = el('li'), b = el('button', 'chip', set[0] + ' (' + n.length + ')');
      b.type = 'button';
      b.setAttribute('aria-pressed', set[0] === open);
      b.addEventListener('click', function () { open = set[0]; box.textContent = ''; browse(); });
      li.appendChild(b); chips.appendChild(li);
      if (set[0] === open) where.appendChild(stampList(n, []));
    });
    s.appendChild(chips); s.appendChild(where); box.appendChild(s);
  }
  function render() {
    var ws = words(q.value);
    box.textContent = '';
    start.hidden = ws.length > 0;
    if (!ws.length) { sum.textContent = ''; browse(); return; }
    var rank = function (list) {
      return list.map(function (r) { return [score(r, ws), r]; }).filter(function (x) { return x[0]; })
        .sort(function (x, y) { return y[0] - x[0]; }).map(function (x) { return x[1]; });
    };
    var iss = rank(stamps), its = rank(data.items), sts = rank(data.stories);
    var shown = q.value.trim();
    sum.textContent = '';
    if (!iss.length && !its.length && !sts.length) {
      var none = el('div', 'rnone');
      none.appendChild(el('p', '', 'Nothing here matches "' + shown + '" yet.'));
      var p = el('p', '', 'Try a Scott number, a year, a person or a place, ');
      p.appendChild(link('/catalog/', 'browse the full catalog')); p.appendChild(document.createTextNode(', or '));
      var e = link('""" + STORE + r"""', 'look in our eBay store'); e.target = 'stampede_ebay'; p.appendChild(e);
      p.appendChild(document.createTextNode('.'));
      none.appendChild(p); box.appendChild(none); return;
    }
    sum.appendChild(document.createTextNode('"' + shown + '": '));
    [[iss, 'r-issues', ' US stamp', 's'], [its, 'r-shelf', ' on our shelf', ''], [sts, 'r-stories', ' stor', 'ies', 'y']].forEach(function (g, i) {
      if (!g[0].length) return;
      if (sum.childNodes.length > 1) sum.appendChild(document.createTextNode(' \u00b7 '));
      var word = g[4] ? (g[0].length === 1 ? g[2] + g[4] : g[2] + g[3]) : g[2] + (g[0].length === 1 ? '' : g[3]);
      sum.appendChild(link('#' + g[1], g[0].length + word));
    });
    if (iss.length) {
      var s1 = group('r-issues', 'US stamps', iss.length, iss.length === 1 ? ' Scott number' : ' Scott numbers');
      s1.appendChild(stampList(iss.slice(0, 48), ws));
      if (iss.length > 48) s1.appendChild(el('p', 'rall', 'Showing the best 48. Add a year, a value or a name to narrow it.'));
      box.appendChild(s1);
    }
    if (its.length) {
      var s2 = group('r-shelf', 'On our shelf now', its.length, its.length === 1 ? ' listing title' : ' listing titles');
      var ul2 = el('ul', 'stamps');
      its.slice(0, 12).forEach(function (r) {
        var li = el('li', 'edged'), a = link('/catalog/item/' + r.i + '.html', '', 'card perf');
        var ph = el('span', r.p ? 'ph' : 'tx');
        if (r.p) { var im = el('img'); im.src = r.p; im.alt = r.t; im.loading = 'lazy'; ph.appendChild(im); } else ph.appendChild(el('span', '', r.c));
        a.appendChild(ph); a.appendChild(el('span', 'badge', r.f));
        var t = el('span', 't'); t.appendChild(marked(r.t, ws)); a.appendChild(t);
        a.appendChild(el('span', 'c', r.c)); li.appendChild(a); ul2.appendChild(li);
      });
      s2.appendChild(ul2);
      var m2 = el('p', 'rall');
      m2.appendChild(link('/catalog/?q=' + encodeURIComponent(shown), its.length > 12 ? 'See all of these in the catalog' : 'Open this search in the catalog'));
      s2.appendChild(m2); box.appendChild(s2);
    }
    if (sts.length) {
      var s3 = group('r-stories', 'Stamp stories', sts.length, sts.length === 1 ? ' story' : ' stories');
      var ul3 = el('ul', 'rlist');
      sts.slice(0, 12).forEach(function (r) {
        var li = el('li', 'rcard story-hit');
        var h = el('h3'); var a = link('/catalog/item/' + r.i + '.html#story-h', ''); a.appendChild(marked(r.h, ws)); h.appendChild(a); li.appendChild(h);
        var p = el('p'); p.appendChild(marked(excerpt(r.s, ws), ws)); li.appendChild(p);
        var more = el('p', 'rmore'); more.appendChild(link('/catalog/item/' + r.i + '.html#story-h', 'Read it with the stamp, and its sources')); li.appendChild(more);
        ul3.appendChild(li);
      });
      s3.appendChild(ul3); box.appendChild(s3);
    }
  }
  function ready(d) {
    d.issues.forEach(function (r) { r.a = norm('scott ' + r.k + ' ' + r.n); r.b = norm(r.f.map(function (f) { return f[1]; }).join(' ')); });
    var byKey = {};
    d.issues.forEach(function (r) { byKey[r.k] = r; });
    d.items.forEach(function (r) {
      r.a = norm(r.t + ' ' + r.c);
      r.b = norm(r.f + ' ' + r.x.map(function (f) { return f.join(' '); }).join(' ')) +
        (r.s || []).map(function (k) { return byKey[k] ? byKey[k].a + byKey[k].b : ''; }).join('');
    });
    d.stories.forEach(function (r) { r.a = norm(r.h); r.b = norm(r.s + ' ' + r.t); });
    stamps.forEach(function (r) {
      r.a = norm('scott ' + r.k + ' ' + r.n);
      r.b = norm(r.y + ' ' + (r.d || '') + ' ' + (r.f || []).map(function (f) { return f[1]; }).join(' '));
    });
    data = d; render();
  }
  var params = new URLSearchParams(location.search);
  if (params.get('q')) q.value = params.get('q');
  q.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (!data) return;
      render();
      try { history.replaceState(null, '', location.pathname + (q.value.trim() ? '?q=' + encodeURIComponent(q.value.trim()) : '')); } catch (e) {}
    }, 120);
  });
  document.getElementById('rform').addEventListener('submit', function (e) { e.preventDefault(); if (data) render(); });
  var get = function (u) { return fetch(u).then(function (r) { return r.json(); }); };
  Promise.all([get('/assets/research.json'), get('/assets/us_stamps.json')]).then(function (x) {
    stamps = x[1].stamps; ready(x[0]); }).catch(function () {
    sum.textContent = 'The research file did not load. Reload the page, or search the catalog instead.';
  });
})();
</script>
"""


def build_research(data, guides=()):
    """The research page: the search box, a few searches to try, what the page draws on, and the script above.
    `guides` is [(address, name)] for the topic guides this build wrote."""
    topics = ('  <p class="topics" id="topics">Or start with a topic: ' + ", ".join(
        f'<a href="{guide_url(s)}">{esc(n)}</a>' for s, n in guides) + ".</p>\n") if guides else ""
    ni, nt, ns = len(data["issues"]), len(data["items"]), len(data["stories"])
    tries = "".join(f'<li><a href="/research.html?q={esc(t.replace(" ", "+"))}">{esc(t)}</a></li>' for t in RESEARCH_TRIES)
    out = head("Stamp research: search issues, stories and our shelf | StampedeUSA",
               f"Look up a stamp by Scott number, year, subject, person or place: {ni} issues checked against the Scott catalog "
               f"or USPS, {ns} stamp stories with their sources, and every StampedeUSA listing.",
               f"{SITE}/{RESEARCH_PAGE}", OG_IMAGE, current="Research").replace("<body>\n", '<body class="own-search research">\n', 1)
    links = "".join(f'<li><a href="{esc(u)}" target="_blank" rel="noopener">{esc(t)}</a></li>' for t, u in RESEARCH_LINKS)
    out += f"""  <section class="hero">
    <p class="eyebrow">Stamp research</p>
    <h1>Look it up.</h1>
    <p class="lede">Type a Scott number, a year, a subject, a person or a place. One search reads our US stamp list, our
      checked issue facts, our stamp stories and every listing on the shelf today.</p>
    <form class="find" id="rform" role="search" action="/research.html" method="get">
      <label for="q">Search stamps and stories</label>
      <div class="bar"><input id="q" name="q" type="search" placeholder="Try Lindbergh, C10, Columbian or 1869" autocomplete="off"><button type="submit">Search</button></div>
    </form>
    <ul class="tries" aria-label="Searches to try"><li>Try:</li>{tries}</ul>
    <p class="rsum" id="rsum" aria-live="polite"></p>
  </section>
{topics}  <div id="results"></div>
  <section class="rgroup" aria-labelledby="deeper-h"><h2 id="deeper-h">Keep researching</h2>
    <ul class="facts">{links}</ul>
    <p class="note">Each picture says where it came from: our own photos, the Smithsonian National Postal Museum (CC0) or a
      public-domain file on Wikimedia Commons; USPS art is &copy; United States Postal Service. Where a picture shows a whole set or pane, or a stamp of the same design under another number, the card says so. Some numbers have no picture yet, and a few hundred
      numbers are not listed here: some the catalog skips, others are still to be added.</p>
  </section>
  <section class="rstart" id="rstart" aria-label="What this search reads">
    <div><b>{ni}</b><span>stamp issues, each checked against the Scott catalog or USPS. <a href="/catalog/{ISSUE_DIR}/">Browse them by Scott number</a>.</span></div>
    <div><b>{ns}</b><span>stamp stories, each naming the pages it was checked against.</span></div>
    <div><b>{nt}</b><span>listing titles on our shelf, as of {esc(data["as_of"])}. <a href="/catalog/">Browse the catalog</a>.</span></div>
  </section>
  <noscript><p class="note">This search needs JavaScript. Without it, <a href="/catalog/{ISSUE_DIR}/">find a stamp by Scott number</a> or <a href="/catalog/">browse the catalog</a>.</p></noscript>
"""
    return out + FOOT + RESEARCH_SCRIPT + CF_BEACON + "</body>\n</html>\n"


# ---- Topic guides (Claude 2026-12-22; Douglas: "build all five suggestions", no. 4) ----
# /guides/<topic>.html: one stable page per topic that gathers what the site already holds on it: the checked issues,
# the stories and the live listings. A guide claims nothing of its own: every fact on it is an issue page's fact, every
# story is an item page's story, and its opening line only counts them. A topic with nothing to show gets no page.
GUIDE_DIR = "guides"
GUIDE_CARDS, GUIDE_STORIES = 12, 12
AIRMAIL = re.compile(r"(?i)\bair ?mail\b")
GUIDES = [   # (address, name, which listings, which Scott numbers by their own key and facts, where "see all" goes)
    ("airmail", "Airmail stamps and covers",
     lambda r: r["category"] in ("Air Mail", "First Flight") or bool(AIRMAIL.search(r["title"])),
     lambda k, f: scott_parts(k)[0] in ("C", "CE"), "/research.html?q=airmail"),
    ("columbian-exposition", "The Columbian Exposition issue",
     lambda r: "columbian" in r["title"].lower(),
     lambda k, f: "columbian" in f.get("issue", "").lower(), "/research.html?q=columbian"),
    ("revenue-stamps", "Revenue stamps",
     lambda r: r["category"] == "Revenues",
     lambda k, f: scott_parts(k)[0].startswith("R"), "/catalog/?cat=revenues"),
    ("first-flight-covers", "First flight covers",
     lambda r: r["category"] == "First Flight" or "first flight" in r["title"].lower(),
     lambda k, f: False, "/research.html?q=first+flight"),
    ("postal-history", "Postal history and covers",
     lambda r: r["category"] in COVER_CATS, lambda k, f: False, "/catalog/?kind=covers"),
    ("sheets-and-panes", "Sheets and panes",
     lambda r: "sheets" in kinds_of([r]), lambda k, f: False, "/catalog/?kind=sheets"),
]


def guide_url(slug_):
    return f"/{GUIDE_DIR}/{slug_}.html"


def guide_parts(g, rows, issues, stories, keys, shelf):
    """(live listings newest first, Scott numbers in catalog order, stories) for one guide. A number belongs when its
    own key or facts say so, or when one of the guide's listings is filed under it."""
    _, _, pick_row, pick_key, _ = g
    mine = [r for r in sorted(rows, key=lambda r: r["item"], reverse=True) if pick_row(r)]
    items = {r["item"] for r in mine}
    nums = [k for k in keys if pick_key(k, issues[0][k]) or any(r["item"] in items for r in shelf.get(k, []))]
    told, seen = [], set()
    for r in mine:
        s = stories.get(r["title"])
        if s and s["story"] not in seen:
            seen.add(s["story"])
            told.append((r, s))
    return mine, nums, told


def excerpt(text, limit=230):
    """The opening of a story, cut at a word, for a card that links to the whole of it."""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + " ..."


def counted(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


# 2026-12-26 (site slips): the guide pages carry the same search form as the research page, in the first screen (audit A1: a
# visitor who lands on a guide must see a search box without scrolling). The header's own small search is not in <main>.
GUIDE_SEARCH = '''    <form class="find" role="search" action="/research.html" method="get">
      <label for="q">Search stamps and stories</label>
      <div class="bar"><input id="q" name="q" type="search" placeholder="Try Lindbergh, C10, Columbian or 1869" autocomplete="off"><button type="submit">Search</button></div>
    </form>
'''


def build_guide(g, parts, imgs, issues, shelf, meta, others):
    slug_, name, _, _, more = g
    mine, nums, told = parts
    facts = issues[0]
    have = [w for w in (counted(len(nums), "checked stamp issue") if nums else "",
                        counted(len(told), "story", "stories") if told else "",
                        counted(len(mine), "listing") + " on our shelf today" if mine else "") if w]
    shot = next((r for r in mine if r["item"] in imgs), None)
    out = head(f"{name}: a StampedeUSA guide", f"{name}: {', '.join(have)}. Facts checked against the Scott catalog or "
               "USPS, stories with their sources, and every listing opens on eBay.",
               SITE + guide_url(slug_), imgs[shot["item"]] if shot else OG_IMAGE, current="Research").replace("<body>\n", '<body class="own-search research">\n', 1)
    out += (f'  <section class="hero">\n    <p class="crumbs"><a href="/research.html">Research</a> &rsaquo; '
            f'<a href="/{GUIDE_DIR}/">Guides</a></p>\n    <h1>{esc(name)}</h1>\n'
            f'    <p class="lede">Everything this site holds on the subject, in one place: {esc(", ".join(have))}. '
            'Each fact names its source on its own page, and every listing opens on eBay, where the price, bids and '
            f'photos are always current.</p>\n' + GUIDE_SEARCH + f'    <p class="asof">Listings as of {esc(meta.get("as_of", ""))}.</p>\n  </section>\n')
    if mine:
        out += ('  <section class="related" aria-labelledby="shelf-h"><h2 id="shelf-h">On the shelf now</h2>\n  <ul class="stamps">\n'
                + "\n".join("    " + card([r], imgs) for r in mine[:GUIDE_CARDS]) + "\n  </ul>\n"
                + (f'  <p class="note">Showing the {GUIDE_CARDS} newest of {len(mine)}. <a href="{more}">See them all</a>.</p>\n'
                   if len(mine) > GUIDE_CARDS else "") + "  </section>\n")
    if nums:
        out += ('  <section class="related" aria-labelledby="issues-h"><h2 id="issues-h">Checked issues</h2>\n  <ul class="numbers">\n')
        for k in nums:
            f, c = facts[k], len(shelf.get(k, []))
            out += (f'    <li><a href="{issue_url(k)}">Scott #{esc(scott_text(k))}</a><span class="what">{esc(f["issue"])} &middot; '
                    f'{esc(f["issued"])} &middot; {esc(f["face"])}</span>'
                    + (f'<span class="on">{c} listing{"" if c == 1 else "s"}</span>' if c else "") + "</li>\n")
        out += ('  </ul>\n  <p class="note">Names and dates checked against the Scott catalog or USPS; each issue\'s page '
                "names its source.</p></section>\n")
    if told:
        out += '  <section class="related" aria-labelledby="stories-h"><h2 id="stories-h">Stories</h2>\n  <ul class="gstories">\n'
        for r, s in told[:GUIDE_STORIES]:
            out += (f'    <li><h3>{esc(s["headline"])}</h3><p>{esc(excerpt(s["story"]))}</p>'
                    f'<p class="note"><a href="/catalog/item/{esc(r["item"])}.html#story-h" aria-label="Read the story with its '
                    f'stamp and sources: {esc(s["headline"])}">Read it with the stamp, and its sources</a></p></li>\n')
        out += "  </ul>\n" + (f'  <p class="note">{GUIDE_STORIES} of {len(told)} stories shown; each listing\'s page carries its own.</p>\n'
                              if len(told) > GUIDE_STORIES else "") + "  </section>\n"
    out += ('  <nav class="pager" aria-label="More guides">'
            + "".join(f'<a href="{guide_url(s)}">{esc(n)}</a>' for s, n in others if s != slug_)
            + f'</nav>\n  <p class="note"><a href="/{GUIDE_DIR}/">All guides</a> &middot; <a href="/research.html">Search everything</a></p>\n')
    return out + FOOT + CF_BEACON + "</body>\n</html>\n"


def build_guide_index(made, meta):
    """/guides/: every guide with what it holds today. `made` is [(guide, parts)] for the guides that have a page."""
    out = head("Stamp guides by topic | StampedeUSA", f"{len(made)} topic guides to our checked stamp issues, stories "
               "and listings: " + ", ".join(g[1] for g, _ in made) + ".", f"{SITE}/{GUIDE_DIR}/", OG_IMAGE, current="Research").replace("<body>\n", '<body class="own-search research">\n', 1)
    out += ('  <section class="hero">\n    <p class="crumbs"><a href="/research.html">Research</a> &rsaquo; Guides</p>\n'
            '    <h1>Start with a topic.</h1>\n    <p class="lede">Each guide gathers the checked issues, the stories and the '
            'listings this site holds on one subject. Nothing is added: every fact names its source on its own page.</p>\n'
            + GUIDE_SEARCH + f'    <p class="asof">Listings as of {esc(meta.get("as_of", ""))}.</p>\n  </section>\n'
            '  <section class="related" aria-label="Guides">\n  <ul class="numbers guides">\n')
    for g, (mine, nums, told) in made:
        said = " &middot; ".join(w for w in (counted(len(nums), "issue") if nums else "",
                                             counted(len(told), "story", "stories") if told else "") if w)
        out += (f'    <li><a href="{guide_url(g[0])}">{esc(g[1])}</a><span class="what">{said}</span>'
                + (f'<span class="on">{counted(len(mine), "listing")}</span>' if mine else "") + "</li>\n")
    out += "  </ul></section>\n"
    return out + FOOT + CF_BEACON + "</body>\n</html>\n"


# ---- Play (Claude 2026-12-29; Douglas: "we are not happy with the static nature of our website ... make our website
# special and interesting") ----
# Home gets a moving line of stamps and one stamp with its story, both dealt fresh by each morning's build; /play.html
# holds the Daily Five (guess the year) and the birth-year finder. Everything shown is what the site already says: a
# listing's own title and photo, a story from data/stories.csv, a number, name and date from the US stamp list.
PLAY_PAGE = "play.html"
PLAY_DATA = "assets/play.json"
YEARS_DATA = "assets/years.json"
PLAY_CSS = '<link rel="stylesheet" href="/assets/play.css">\n<link rel="stylesheet" href="/assets/modern.css">'
HERD_START, HERD_END = "<!-- STAMPEDE:START", "<!-- STAMPEDE:END -->"
TODAY_START, TODAY_END = "<!-- TODAYS-STAMP:START", "<!-- TODAYS-STAMP:END -->"
HERD_COUNT = 16
# no cheerful card for these subjects: their stories stay on their own pages
PLAY_SOMBER = re.compile(r"(?i)\b(reich|nazi|hitler|holocaust|slave\w*|murder\w*|massacre\w*|assassinat\w*|censor\w*)\b")
# the year a title states about the piece itself: straight after its Scott number and condition, or first in the title
PLAY_YEAR = re.compile(r"(?:Scott #[A-Z]*\d+[A-Za-z]? (?:\([A-Za-z]+\) )?)?((?:18|19|20)\d\d)(?![\d-]) ")
ANY_YEAR = re.compile(r"(?<!\d)(?:18|19|20)\d\d(?!\d)")
FULL_DATE = re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (\d{4})")


def play_year(title, headline, scotts, dates):
    """The one year the Daily Five may ask about, or 0. The title must state it plainly and name no other year, the clue
    must not give it away, and for a stamp that is not on a cover the stamp list must not date the number otherwise."""
    m = PLAY_YEAR.match(title)
    if not m or len(set(ANY_YEAR.findall(title))) != 1 or re.search(r"(?i)\blot\b|\bcollection\b", title) or re.search(r"\d{2}", headline):
        return 0
    if not COVER.search(title):
        for s in scotts:
            known = ANY_YEAR.findall(dates.get(s, ""))
            if known and m.group(1) not in known:
                return 0
    return int(m.group(1))


def play_pool(rows, imgs, stories, issues, us):
    """Every photographed listing with a story, one per story, newest first."""
    dates = {k: r["year"] for k, r in us.items()}
    dates.update({k: f["issued"] for k, f in issues[0].items() if f.get("issued")})
    pool, seen = [], set()
    for r in sorted(rows, key=lambda r: r["item"], reverse=True):
        s = stories.get(r["title"])
        if not s or r["item"] not in imgs or s["story"] in seen or PLAY_SOMBER.search(f'{r["title"]} {s["headline"]} {s["story"]}'):
            continue
        seen.add(s["story"])
        e = {"i": r["item"], "t": r["title"], "h": s["headline"], "s": excerpt(s["story"], 320), "p": card_img(r["item"], imgs)}
        m = SCOTT.search(r["title"])
        y = play_year(r["title"], s["headline"], issues[1].get(r["title"]) or ([m.group(1).upper()] if m else []), dates)
        if y:
            e["y"] = y
        pool.append(e)
    return pool


def dealt(pool, day, what):
    """The pool shuffled by the day: the same order all day, another tomorrow, hardly moved by one listing coming or going."""
    return sorted(pool, key=lambda e: hashlib.sha256(f"{day}/{what}/{e['i']}".encode()).digest())


def postmark(big, small):
    wave = "".join(f'<path d="M{x} {y}q12-9 24 0t24 0 24 0 {w} 0"/>' for x, y, w in ((108, 28, 24), (110, 46, 22), (110, 64, 22), (108, 82, 24)))
    return ('<svg class="pm" viewBox="0 0 210 110" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="3"><circle cx="55" cy="55" r="50"/>'
            f'<circle cx="55" cy="55" r="33" stroke-width="1.5"/>{wave}<g fill="currentColor" stroke="none" text-anchor="middle" font-family="Arial,sans-serif" font-weight="700">'
            f'<text x="55" y="53" font-size="17">{esc(big)}</text><text x="55" y="69" font-size="12">{esc(small)}</text><text x="55" y="18.5" font-size="10">STAMPEDE</text>'
            '<text x="55" y="100" font-size="10">USA</text></g></svg>')


def sized(path):
    size = image_size(os.path.join(HERE, *path.split("/")))
    return f' width="{size[0]}" height="{size[1]}"' if size else ""


def update_play_home(rows, imgs, pool, now, avoid=()):
    """Home's stampede (at most two per category) and today's stamp. Returns (the stampede's items, today's item)."""
    day = (now - datetime.timedelta(hours=5)).date()             # the shop's day, not London's
    herd, cats, by = [], {}, {r["item"]: r["category"] for r in rows}
    # one stamp or one pane (a title with one plain year), not an album or a mixed lot, when there is one to show
    today = next((e for e in dealt([e for e in pool if e.get("y")], day, "today") if e["i"] not in avoid), None) or (pool[0] if pool else None)
    for e in dealt(pool, day, "stampede"):
        c = by[e["i"]]
        if e is not today and e["i"] not in avoid and cats.get(c, 0) < 2 and len(herd) < HERD_COUNT:
            cats[c] = cats.get(c, 0) + 1
            herd.append(e)
    one = lambda e: f"{THUMB_1X_DIR}/{os.path.basename(e['p'])}" if card_srcset(e["i"], imgs) else e["p"]
    home = os.path.join(HERE, "index.html")
    replace_block(home, HERD_START, HERD_END, [
        f'<li><a href="catalog/item/{esc(e["i"])}.html"><span class="st"><img src="{esc(one(e))}"{sized(one(e))} alt="{esc(e["t"])}" loading="lazy"></span></a></li>'
        for e in herd])
    replace_block(home, TODAY_START, TODAY_END, [
        f'<div class="pull" data-item="{esc(today["i"])}">',
        f'  <div class="mount"><a href="catalog/item/{esc(today["i"])}.html"><span class="st"><img src="{esc(today["p"])}"{sized(today["p"])} alt="{esc(today["t"])}" loading="lazy"></span></a>'
        f'{postmark(f"{day:%b} {day.day}".upper(), str(day.year))}</div>',
        f'  <div aria-live="polite"><h3>{esc(today["h"])}</h3><p class="what">{esc(today["t"])}</p><p class="tale">{esc(today["s"])}</p>',
        f'    <div class="go"><a class="btn alt see" href="catalog/item/{esc(today["i"])}.html">See it up close</a><button class="btn alt again" type="button" hidden>Pull another stamp</button></div></div>',
        "</div>"] if today else [])
    return [e["i"] for e in herd], today["i"] if today else ""


def years_data(entries):
    """What the birth-year finder reads. years: {year: [[Scott number, name, issue page, picture, its credit, its source]]};
    days: {"month-day": [[Scott number, name, issue page, year]]} for the numbers whose full issue date is known."""
    years, days = {}, {}
    for e in entries:
        found = ANY_YEAR.findall(e["y"])
        if len(set(found)) != 1 or not e["n"]:
            continue                                   # undated, or a span of years: no single birth year
        pic = e.get("p", "") if not e.get("grp") and not e.get("sh") else ""
        by = ("Our own photo" if e.get("own") else e.get("by", "")) if pic else ""
        years.setdefault(found[0], []).append([e["k"], e["n"], e.get("u", ""), pic, by, e.get("m", "") if pic and not e.get("own") else ""])
        d = FULL_DATE.fullmatch(e["y"].strip())
        if d:
            key = f"{datetime.datetime.strptime(d[1], '%B').month}-{int(d[2])}"
            days.setdefault(key, []).append([e["k"], e["n"], e.get("u", ""), int(d[3])])
    return {"years": years, "days": days}


def build_play(pool, years):
    n = sum(1 for e in pool if e.get("y"))
    out = head("Play: guess the stamp's year and find your birth-year stamps | StampedeUSA",
               "Five mystery stamps a day: can you guess the year? Then find the U.S. stamps issued the year you were born. Free, with no sign-up.",
               f"{SITE}/{PLAY_PAGE}", OG_IMAGE, current="Play").replace("<body>\n", '<body class="play">\n', 1)
    out = out.replace('<link rel="stylesheet" href="/assets/modern.css">', PLAY_CSS, 1)
    span = sorted(years["years"], reverse=True)
    opts = "".join(f"<option{' selected' if y == '1955' else ''}>{y}</option>" for y in span)
    months = "".join(f'<option value="{m}">{datetime.date(2024, m, 1):%B}</option>' for m in range(1, 13))
    days = "".join(f"<option>{d}</option>" for d in range(1, 32))
    out += f"""  <section class="hero">
    <h1>Come out and play.</h1>
    <p class="lede">Guess the years of five stamps from our own shelf, then meet the stamps that share your birth year.</p>
  </section>
  <section class="sect" id="five" aria-labelledby="five-h"><h2 id="five-h">The Daily Five</h2>
    <p class="lede">Five mystery stamps, four years to choose from. A new five gallops in every day.</p>
    <div class="quiz" id="quiz"><p>Dealing today's stamps...</p></div>
    <noscript><p class="note">The game needs JavaScript. <a href="/catalog/">Browse the catalog</a> instead.</p></noscript>
    <p class="note">Every answer is the year in the listing's own title. {n} stamps are in the deck today.</p>
  </section>
  <section class="sect" id="birthday" aria-labelledby="bd-h"><h2 id="bd-h">Stamps from your birth year</h2>
    <p class="lede">Pick a year, yours or a friend's. Add the day and we will look for a stamp with the same birthday.</p>
    <div class="when">
      <label>Year<select id="yr">{opts}</select></label>
      <label>Month (optional)<select id="mo"><option value="">Any</option>{months}</select></label>
      <label>Day (optional)<select id="dy"><option value="">Any</option>{days}</select></label>
      <button class="btn" id="look" type="button">Find my stamps</button>
    </div>
    <p class="note">Your picks stay on this page. Nothing is sent or saved.</p>
    <div class="found" id="found"></div>
  </section>
"""
    return out + FOOT + '<script src="/assets/play.js" defer></script>\n' + CF_BEACON + "</body>\n</html>\n"


def main():
    # the console on Windows is cp1252: a title with a character outside it must not stop the build
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rows, imgs, meta = load()
    now = build_now()
    lastmod = meta.get("as_of", "")
    out_dir = os.path.join(HERE, "catalog")
    # before the catalog folder is rebuilt: record the item pages whose listing has gone since the last build, so a
    # relisted stamp's old address can send visitors on to its live page
    moved = load_moved()
    live = {r["item"] for r in rows}
    drop_returned(moved, live)
    left_on = lastmod if re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod) else f"{now:%Y-%m-%d}"
    note_removed(moved, os.path.join(out_dir, "item"), live, left_on)
    # written on EVERY build, changed or not: after a pull on Windows git leaves this file with CRLF line ends, and on a
    # day when no listing ended nothing else would rewrite it (found 2026-11-21, before the merge: the record's own
    # test failed against the file as git checked it out, which would have stopped that morning's refresh)
    write_moved(moved)
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)             # stale item pages of sold listings must not linger
    small_dir = os.path.join(HERE, *THUMB_DIR.split("/"))
    small = 0
    if os.path.isdir(small_dir):           # W2: drop the small copies of photos that are gone (sold or ended listings)
        keep = {os.path.basename(p) for p in imgs.values()}
        for f in sorted(os.listdir(small_dir)):
            if f not in keep:
                os.remove(os.path.join(small_dir, f))
        small = sum(1 for i in imgs if card_img(i, imgs) != imgs[i])
    one_dir = os.path.join(HERE, *THUMB_1X_DIR.split("/"))
    one = 0
    if os.path.isdir(one_dir):             # C2c: the same for the 1x copies
        keep = {os.path.basename(p) for p in imgs.values()}
        for f in sorted(os.listdir(one_dir)):
            if f not in keep:
                os.remove(os.path.join(one_dir, f))
        one = sum(1 for i in imgs if card_srcset(i, imgs))
    by_cat = {}
    for r in rows:
        by_cat.setdefault(r["category"], []).append(r)
    issues = about_titles(load_issues(), load_about(), rows)
    # the issue pages: one per checked Scott number, listed or not, so their addresses never depend on the day's listings
    keys, shelf = issue_keys(issues[0]), issue_shelf(rows, issues)
    write(os.path.join(out_dir, "index.html"), build_index(rows, imgs, meta, len(keys)))
    stories, about = load_stories(), load_about()
    for r in rows:
        write(os.path.join(out_dir, "item", f"{r['item']}.html"), build_item(r, by_cat, imgs, issues, stories, about))
    targets = moved_targets(moved, rows)
    for old, r in sorted(targets.items()):
        write(os.path.join(out_dir, "item", f"{old}.html"), build_moved(r))
    with_facts = sum(1 for r in rows if issue_box(r["title"], issues))
    if keys:
        write(os.path.join(out_dir, ISSUE_DIR, "index.html"), build_issue_index(keys, issues[0], shelf, meta))
    for k in keys:
        write(os.path.join(out_dir, ISSUE_DIR, f"scott-{k.lower()}.html"), build_issue(k, keys, issues[0], shelf, imgs, meta, load_us()))
    issue_urls = ([f"{SITE}/catalog/{ISSUE_DIR}/"] + [SITE + issue_url(k) for k in keys]) if keys else []
    guide_dir = os.path.join(HERE, GUIDE_DIR)
    if os.path.isdir(guide_dir):
        shutil.rmtree(guide_dir)           # a topic that has emptied must not keep yesterday's page
    made = [(g, parts) for g, parts in ((g, guide_parts(g, rows, issues, stories, keys, shelf)) for g in GUIDES) if any(parts)]
    guides = [(g[0], g[1]) for g, _ in made]
    for g, parts in made:
        write(os.path.join(guide_dir, f"{g[0]}.html"), build_guide(g, parts, imgs, issues, shelf, meta, guides))
    if made:
        write(os.path.join(guide_dir, "index.html"), build_guide_index(made, meta))
    guide_urls = ([f"{SITE}/{GUIDE_DIR}/"] + [SITE + guide_url(s) for s, _ in guides]) if made else []
    urls = [f"{SITE}/{p}" if p != "index.html" else f"{SITE}/" for p in PAGES + SITEMAP_EXTRA] + guide_urls + [f"{SITE}/catalog/"] + \
           issue_urls + [f"{SITE}/catalog/item/{r['item']}.html" for r in rows]
    sm = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    sm += "".join(f"  <url><loc>{esc(u)}</loc><lastmod>{lastmod}</lastmod></url>\n" for u in urls) + "</urlset>\n"
    write(os.path.join(HERE, "sitemap.xml"), sm)
    write(os.path.join(HERE, "robots.txt"), f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n")
    ncat = update_shop(rows)
    newest = update_home(rows, imgs)
    replace_block(os.path.join(HERE, "index.html"), SHELF_START, SHELF_END, shelf_line(rows, meta), indent="    ")
    research = research_data(rows, imgs, meta, issues, stories, about, keys, shelf)
    write(os.path.join(HERE, RESEARCH_DATA), json.dumps(research, ensure_ascii=False, separators=(",", ":")) + "\n")
    us = load_us()
    entries = us_data(rows, imgs, issues, us)
    write(os.path.join(HERE, US_DATA), json.dumps({"stamps": entries}, ensure_ascii=False, separators=(",", ":")) + "\n")
    pool, years = play_pool(rows, imgs, stories, issues, us), years_data(entries)
    for name, data in ((PLAY_DATA, {"as_of": lastmod, "pool": pool}), (YEARS_DATA, years)):
        write(os.path.join(HERE, name), json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    write(os.path.join(HERE, PLAY_PAGE), build_play(pool, years))
    write(os.path.join(HERE, RESEARCH_PAGE), build_research(research, guides))
    sheet, sheet_faces = update_home_sheet(rows, imgs, avoid=set(newest))
    update_play_home(rows, imgs, pool, now, avoid=set(newest) | sheet_faces)
    used = set(newest) | sheet_faces
    tiles, about_faces = about_tiles(rows, imgs, avoid=used)
    replace_block(os.path.join(HERE, "about.html"), ABOUT_START, ABOUT_END, tiles)
    fresh = newest_photographed(rows, imgs, FRESH_COUNT, avoid=used | about_faces)
    replace_block(os.path.join(HERE, "feedback.html"), FRESH_START, FRESH_END, [photo_card(r, imgs) for r in fresh])
    marked, soon = update_sale(rows, imgs, load_sale(), now)
    no_kind = {}
    for r in rows:
        if not kinds_of([r]):
            no_kind[r["category"]] = no_kind.get(r["category"], 0) + 1
    if no_kind:   # a new country category shows up here first; add it to COUNTRIES
        print(f"{sum(no_kind.values())} listings in no About kind: " + "; ".join(f"{k} {v}" for k, v in sorted(no_kind.items())))
    # the summary stays the LAST line: the morning refresh logs only the last line it prints
    print(f"built {len(rows)} item pages + catalog index ({len(imgs)} with photos, {small} with a small card copy, {one} with a 1x copy, "
          f"{with_facts} with issue facts), sitemap {len(urls)} urls, "
          f"shop categories {ncat}, home newly listed {len(newest)}, home category sheet {len(sheet)}, "
          f"about tiles {len(tiles)}, feedback fresh {len(fresh)}, sale markdowns {len(marked)}, "
          f"sale ending soonest {len(soon)} (clock {now:%Y-%m-%dT%H:%M:%SZ}), as of {lastmod}, "
          f"issue pages {len(keys)} ({sum(1 for k in keys if shelf.get(k))} with a listing), "
          f"moved pages {len(targets)} (of {len(moved)} recorded), guides {len(made)}")


if __name__ == "__main__":
    main()
