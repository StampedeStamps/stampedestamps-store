"""Checks for build.py (run: python -m unittest discover -s tests). Douglas 2026-10-11: no prices, one catalog."""
import csv, datetime, hashlib, html, json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import build  # noqa: E402  (the pure functions are tested directly with made-up listings)

UTC = datetime.timezone.utc
# The "don't count me" switch, byte for byte as on the four other counted sites (Stamp Stories, ChicksThatFix, ChixThatFix,
# FreeAllOver). It is typed here AND in build.py on purpose: changing it takes two edits, so it cannot drift by accident.
# Its source and the proof it works: R:\- CENTER for CLAUDE\PROJECTS\StampedeUSA - Website PLANS\VISIT_TRACKING\nocount_switch_2026-11-22\
NOCOUNT_SWITCH_JS = ("(function(){var off=0,k='stampede_nocount',v='';try{var q=new URLSearchParams(location.search);v=q.get('nocount');"
                     "if(v!==null){q.delete('nocount');var r=q.toString();history.replaceState(null,'',location.pathname+(r?'?'+r:'')+locati"
                     "on.hash)}}catch(e){}if(v==='1')off=1;try{var s=window.localStorage;if(v==='1')s.setItem(k,'1');"
                     "if(v==='0')s.removeItem(k);if(s.getItem(k)==='1')off=1}catch(e){}if(off)return;"
                     "var t=document.querySelector('script[data-cf-beacon]');if(!t)return;var n=document.createElement('script');"
                     "n.type='module';n.src=t.getAttribute('src');n.setAttribute('data-cf-beacon',t.getAttribute('data-cf-beacon'));"
                     "document.head.appendChild(n)})()")


def rows():
    with open(os.path.join(ROOT, "data", "listings.csv"), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def build_site():
    # the real clock, like the 3:45 AM run: the tests' build is the one the daily refresh commits
    env = {k: v for k, v in os.environ.items() if k != "STORE_BUILD_NOW"}
    subprocess.run([sys.executable, os.path.join(ROOT, "build.py")], check=True, capture_output=True, env=env)


def text_of(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def bytes_of(path):
    with open(path, "rb") as f:
        return f.read()


def tree_hash():
    h = hashlib.sha256()
    for base in ("catalog",):
        for dp, _, fs in sorted(os.walk(os.path.join(ROOT, base))):
            for f in sorted(fs):
                p = os.path.join(dp, f)
                h.update(p[len(ROOT):].encode())
                h.update(bytes_of(p))
    for f in ("sitemap.xml", "robots.txt"):
        h.update(bytes_of(os.path.join(ROOT, f)))
    return h.hexdigest()


def is_moved(path):
    """A moved page (an old address that sends visitors on to the stamp's live page), not a page of its own."""
    with open(path, encoding="utf-8") as f:
        return build.MOVED_MARK in f.read()


def pages():
    """The catalog index and every LIVE item page; moved pages have their own tests (MovedPageTests)."""
    out = [os.path.join(ROOT, "catalog", "index.html")]
    d = os.path.join(ROOT, "catalog", "item")
    out += [os.path.join(d, f) for f in sorted(os.listdir(d)) if not is_moved(os.path.join(d, f))]
    return out


def moved_pages():
    d = os.path.join(ROOT, "catalog", "item")
    return [os.path.join(d, f) for f in sorted(os.listdir(d)) if is_moved(os.path.join(d, f))]


def read(name):
    return text_of(os.path.join(ROOT, name))


def block(text, start):
    """The text between a START marker and its END marker."""
    return text[text.index(f"<!-- {start}:START"):text.index(f"<!-- {start}:END -->")]


# a card shows the full photo (images/catalog) or its small copy (images/thumbs, W2 2026-10-17); same file name
CARD_IMG = r"images/(?:catalog|thumbs)/\d+(?:-e)?\.jpg"


def item_of(img):
    return re.match(r"images/(?:catalog|thumbs)/(\d+)", img).group(1)


def ld_blocks(text):
    return re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)


def walk(x, parent=None):
    """Every (key, value, the dict holding it) in parsed JSON."""
    if isinstance(x, dict):
        for k, v in x.items():
            yield k, v, x
            yield from walk(v, x)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v, parent)


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.started = datetime.datetime.now(UTC).replace(microsecond=0)
        build_site()
        cls.rows = rows()
        cls.imgs = build.load()[1]
        # titles appear as written AND lower-cased in the cards' data-t search attribute; both are verbatim titles
        cls.titles = sorted({html.escape(t, quote=True) for r in cls.rows for t in (r["title"], r["title"].lower())},
                            key=len, reverse=True)

    def test_one_page_per_listing(self):
        items = [os.path.basename(p) for p in pages()[1:]]
        self.assertEqual(sorted(items), sorted(f"{r['item']}.html" for r in self.rows))
        # anything else in the folder is a moved page for an old address the record holds (MovedPageTests)
        recorded = set(build.load_moved())
        others = set(os.listdir(os.path.join(ROOT, "catalog", "item"))) - set(items)
        self.assertEqual(sorted(others), sorted(os.path.basename(p) for p in moved_pages()))
        for f in others:
            self.assertIn(f[:-5], recorded, f)

    def test_item_page_links_its_own_listing(self):
        for r in self.rows:
            text = text_of(os.path.join(ROOT, "catalog", "item", f"{r['item']}.html"))
            self.assertIn(f'href="https://www.ebay.com/itm/{r["item"]}"', text, r["item"])

    def test_no_price_outside_titles(self):
        for p in pages() + [os.path.join(ROOT, f) for f in build.PAGES]:
            text = text_of(p)
            for t in self.titles:                       # titles may carry a face value; strip them first
                text = text.replace(t, "")
            self.assertNotIn("$", text, os.path.basename(p))
            self.assertIsNone(re.search(r"(?i)\b(price[d]? at|our price|only \d|deal|bargain)\b", text), os.path.basename(p))

    def test_internal_links_and_images_exist(self):
        for p in pages():
            text = text_of(p)
            for ref in re.findall(r'(?:href|src)="(/[^"#?]*)', text):
                path = ref.lstrip("/")
                if path in ("", "catalog/"):
                    path = (path + "index.html") if path else "index.html"
                self.assertTrue(os.path.exists(os.path.join(ROOT, path)), f"{os.path.basename(p)} -> {ref}")

    def test_hand_written_pages_link_only_to_files_that_exist(self):
        for name in build.PAGES:
            for ref in re.findall(r'(?:href|src)="([^"#]+)"', read(name)):
                if re.match(r"(?i)(https?:|mailto:|//)", ref):
                    continue
                path = ref.split("?")[0]
                path = path + "index.html" if path.endswith("/") else path
                self.assertTrue(os.path.exists(os.path.join(ROOT, path)), f"{name} -> {ref}")

    def test_every_page_has_the_visitor_counter_once(self):
        # Cloudflare Web Analytics (Douglas, Fri 2026-11-06; rule 8 allows this one beacon): every page the site serves
        # carries it exactly once, before </body>, with build.py's token
        self.assertRegex(build.CF_BEACON_TOKEN, r"^[0-9a-f]{32}$")
        tag = build.CF_BEACON.strip()
        for p in pages() + [os.path.join(ROOT, f) for f in build.PAGES]:
            text = text_of(p)
            self.assertEqual(text.count("static.cloudflareinsights.com/beacon.min.js"), 1, os.path.basename(p))
            self.assertIn(tag, text, os.path.basename(p))
            self.assertLess(text.index(tag), text.index("</body>"), os.path.basename(p))

    def test_every_page_counts_unless_the_browser_carries_the_flag(self):
        # The "don't count me" switch (Douglas's own browsers; proposal 2026-11-15, built Sun 2026-11-22): the one counter on
        # each page is Cloudflare's tag made inert (type='text/plain', so a browser does not load it) with, right after it on
        # the same line, one small script that adds the real module script unless localStorage holds stampede_nocount=1 (set
        # by opening any page with ?nocount=1, cleared by ?nocount=0). A mistake in these two scripts stops ALL counting on
        # the site, so every page must carry exactly this text, and node must run it in a fake browser (next test).
        self.assertEqual(build.CF_BEACON_SWITCH, "<script>" + NOCOUNT_SWITCH_JS + "</script>")
        self.assertEqual(build.CF_BEACON_TAG, "<script type='text/plain' src='https://static.cloudflareinsights.com/beacon.min.js' "
                         "data-cf-beacon='{\"token\": \"" + build.CF_BEACON_TOKEN + "\"}'></script>")
        self.assertEqual(build.CF_BEACON, build.CF_BEACON_TAG + build.CF_BEACON_SWITCH + "\n")
        top = [os.path.join(ROOT, f) for f in sorted(os.listdir(ROOT)) if f.endswith(".html")]
        self.assertGreaterEqual(len(top), 8)    # index, shop, sale, about, feedback, 404, privacy, rhyme-book
        for p in pages() + top:
            text = text_of(p)
            name = os.path.basename(p)
            self.assertEqual(text.count(build.CF_BEACON_TAG + build.CF_BEACON_SWITCH), 1, name)
            self.assertEqual(text.count("static.cloudflareinsights.com"), 1, name)   # the address once: the switch repeats nothing
            self.assertEqual(text.count(build.CF_BEACON_TOKEN), 1, name)             # the token once
            self.assertEqual(text.count("stampede_nocount"), 1, name)
            self.assertNotIn("<script type='module'", text, name)                    # nothing loads the counter before the switch looks
            self.assertLess(text.index(build.CF_BEACON_SWITCH), text.index("</body>"), name)

    def test_the_switch_works_in_a_fake_browser(self):
        # tests/nocount_switch_vm.js runs a page's own switch text against a fake document, location, history and localStorage
        # (node's vm module, no network): unflagged = one module script carrying the tag's own address and token attribute, address
        # untouched; ?nocount=1 = flag set, nothing added, ?nocount taken out of the address bar; a stored flag = nothing added;
        # ?nocount=0 = flag cleared, counted again; storage or history refused = the same decisions; no tag in the page = nothing
        # added and no error. This test FAILS only when the harness reports a scenario that went wrong. Where node is missing, cannot
        # run the harness or takes over a minute, it is SKIPPED: this suite is the gate of the nightly catalog refresh, which must not
        # stop because of the machine's node (the live pages are checked separately by check_site_trackers.py).
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed here")
        sample = [os.path.join(ROOT, "index.html"), os.path.join(ROOT, "404.html"), os.path.join(ROOT, "catalog", "index.html")] + pages()[1:3]
        try:
            r = subprocess.run([node, os.path.join(ROOT, "tests", "nocount_switch_vm.js")] + sample, capture_output=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError) as e:
            self.skipTest("node could not run the harness: %r" % (e,))
        out = (r.stdout + r.stderr).decode("utf-8", "replace")
        if r.returncode != 0 and "FAIL " not in out and "no counter block" not in out:
            self.skipTest("node could not run the harness (exit %d): %s" % (r.returncode, out[-300:]))
        self.assertEqual(r.returncode, 0, out)
        self.assertEqual(out.count("PASS "), len(sample), out)

    def test_item_main_photo_loads_at_once_with_its_size(self):
        # W10 (2026-10-17): the item page's own photo is the biggest thing on the page - no lazy load, real width/height
        checked = 0
        for r in self.rows:
            if r["item"] not in self.imgs:
                continue
            text = text_of(os.path.join(ROOT, "catalog", "item", f"{r['item']}.html"))
            main = re.search(r'<div class="item-stamp[^"]*"><div class="frame"><span class="ph">(<img [^>]+>)', text)
            self.assertIsNotNone(main, r["item"])
            tag = main.group(1)
            self.assertNotIn('loading="lazy"', tag, r["item"])
            self.assertIn('fetchpriority="high"', tag, r["item"])
            size = re.search(r'width="(\d+)" height="(\d+)"', tag)
            self.assertIsNotNone(size, r["item"])
            self.assertEqual(tuple(map(int, size.groups())), build.image_size(os.path.join(ROOT, self.imgs[r["item"]])), r["item"])
            checked += 1
        self.assertGreater(checked, 0)

    def test_image_size_reads_jpeg_headers(self):
        seg = lambda m, body: b"\xff" + bytes([m]) + (len(body) + 2).to_bytes(2, "big") + body
        sof = lambda m, w, h: seg(m, b"\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03" + b"\x00" * 9)
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            cases = {"baseline": (b"\xff\xd8" + seg(0xE0, b"JFIF\x00" + b"\x00" * 9) + sof(0xC0, 1600, 1400), (1600, 1400)),
                     "progressive": (b"\xff\xd8" + seg(0xE1, b"Exif\x00\x00" + b"\x00" * 40) + sof(0xC2, 640, 480), (640, 480)),
                     "not a jpeg": (b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, None)}
            for name, (data, want) in cases.items():
                p = os.path.join(d, name + ".jpg")
                with open(p, "wb") as f:
                    f.write(data)
                self.assertEqual(build.image_size(p), want, name)
            self.assertIsNone(build.image_size(os.path.join(d, "missing.jpg")))

    def test_item_buy_column_has_one_ebay_button(self):
        # W10: the button lives in the "buy" column; on phones the CSS shows it straight under the title
        for r in self.rows:
            text = text_of(os.path.join(ROOT, "catalog", "item", f"{r['item']}.html"))
            col = text[text.index('<div class="buy">'):text.index("</div>", text.index('<div class="buy">'))]
            self.assertEqual(col.count('class="btn"'), 1, r["item"])
            self.assertIn(f'href="https://www.ebay.com/itm/{r["item"]}" target="stampede_ebay"', col, r["item"])
        css = text_of(os.path.join(ROOT, "assets", "catalog.css"))
        self.assertIn(".buy .facts { order: 1; }", css)
        self.assertIn(".buy { display: block; }", css)

    def test_narrow_phones_do_not_scroll_sideways(self):
        # W11 (2026-10-17): at 320-360 px Home's hero column must be allowed to shrink below the search bar's natural
        # width, and Feedback's four rating cards stack in one column below 368 px ("Communication" needs 156 px)
        home, fb = read("index.html"), read("feedback.html")
        self.assertIn(".hero-row { display: grid; gap: 1.5rem; align-items: center; grid-template-columns: minmax(0, 1fr); }", home)
        self.assertIn("@media (max-width: 23rem) { .dsr { grid-template-columns: minmax(0, 1fr); } }", fb)

    def test_trust_numbers_are_dated_and_match_the_feedback_page(self):
        # W5 (Douglas 2026-10-17, hard rule 12): Home and About show only the Feedback page's dated eBay numbers,
        # with the same "as of" date and a link to the eBay feedback page; undated claims stay off
        fb = read("feedback.html")
        pos = re.search(r"<b>(\d+)</b><span>Positive</span>", fb).group(1)
        asof = re.search(r"last 12 months, as of ([A-Z][a-z]+ \d{1,2}, \d{4})", fb).group(1)
        for name in ("index.html", "about.html"):
            t = read(name)
            self.assertIn(f"<b>{pos}</b>", t, name)
            self.assertIn(f"eBay feedback ratings for the last 12 months, as of {asof}.", t, name)
            self.assertIn('href="https://www.ebay.com/fdbk/feedback_profile/stampede_usa" target="stampede_ebay"', t, name)
            for gone in ("248+", "Top Rated", "find value", "100%</b>"):
                self.assertNotIn(gone, t, f"{name} still shows {gone}")

    def test_cards_show_the_small_copy_and_item_pages_keep_the_full_photo(self):
        # W2 (2026-10-17): every card shows the small copy when the photo step has made one no older than the photo;
        # the item page's own photo and its og:image stay the full photo
        cards = re.findall(r'href="/catalog/item/(\d+)\.html"><span class="ph"><img src="/([^"]+)"', read("catalog/index.html"))
        self.assertTrue(cards)
        for item, src in cards:
            self.assertEqual(src, build.card_img(item, self.imgs), item)
            self.assertRegex(src, "^" + CARD_IMG + "$", item)
            self.assertTrue(os.path.exists(os.path.join(ROOT, src)), src)
        for r in self.rows:
            if r["item"] not in self.imgs:
                continue
            text = text_of(os.path.join(ROOT, "catalog", "item", f"{r['item']}.html"))
            full = self.imgs[r["item"]]
            self.assertIn(f'<div class="frame"><span class="ph"><img src="/{full}"', text, r["item"])
            self.assertIn(f'<meta property="og:image" content="{build.SITE}/{full}">', text, r["item"])
        for name, start in (("index.html", "NEWLY-LISTED"), ("index.html", "CATEGORY-SHEET"), ("about.html", "ABOUT-KINDS"),
                            ("feedback.html", "FEEDBACK-FRESH"), ("sale.html", "SALE-ENDING")):
            for item, src in re.findall(r'href="catalog/(?:item/(\d+)\.html|\?[^"]*)"><span class="(?:slot|pic)"><img src="([^"]+)"',
                                        block(read(name), start)):
                self.assertRegex(src, "^" + CARD_IMG + "$", f"{name} {start}")
                if item:
                    self.assertEqual(src, build.card_img(item, self.imgs), f"{name} {item}")

    def test_card_img_never_shows_an_older_copy(self):
        import tempfile
        here = build.HERE
        with tempfile.TemporaryDirectory() as d:
            try:
                build.HERE = d
                os.makedirs(os.path.join(d, "images", "catalog"))
                os.makedirs(os.path.join(d, *build.THUMB_DIR.split("/")))
                full = os.path.join(d, "images", "catalog", "1.jpg")
                small = os.path.join(d, *build.THUMB_DIR.split("/"), "1.jpg")
                for f in (full, small):
                    with open(f, "wb") as fh:
                        fh.write(b"x")
                imgs = {"1": "images/catalog/1.jpg", "2": "images/catalog/2.jpg"}
                os.utime(full, (1000, 1000))
                os.utime(small, (2000, 2000))
                self.assertEqual(build.card_img("1", imgs), build.THUMB_DIR + "/1.jpg")
                os.utime(small, (500, 500))            # the photo changed after its copy was made: show the photo
                self.assertEqual(build.card_img("1", imgs), "images/catalog/1.jpg")
                self.assertEqual(build.card_img("2", imgs), "images/catalog/2.jpg")    # no copy yet
            finally:
                build.HERE = here

    def test_small_copies_only_for_current_photos(self):
        # W2: build.py deletes the small copy of a photo that is gone, so sold listings leave nothing behind
        d = os.path.join(ROOT, *build.THUMB_DIR.split("/"))
        if os.path.isdir(d):
            keep = {os.path.basename(p) for p in self.imgs.values()}
            self.assertEqual(sorted(set(os.listdir(d)) - keep), [])

    def test_card_copies_fit_the_box_and_the_budget(self):
        # C2 (2026-10-24): every small copy fits THUMB_BOX (480 x 320) and is 60 KB or less, and the photo step reads the
        # box from this exact line; the logo (hero.jpg, on the 404 page) is 1248 x 1070, twice its 624 x 535 frame (brand set 2026-12-06,
        # replacing the soft 624 x 535 file), within 180 KB
        self.assertRegex(read("build.py"), r'(?m)^THUMB_BOX = \(480, 320\)\r?$')
        d = os.path.join(ROOT, *build.THUMB_DIR.split("/"))
        names = [f for f in os.listdir(d) if f.endswith(".jpg")]
        self.assertGreater(len(names), 300)
        for f in names:
            p = os.path.join(d, f)
            w, h = build.image_size(p) if hasattr(build, "image_size") else (None, None)
            self.assertLessEqual(os.path.getsize(p), 60 * 1024, f)
            if w:
                self.assertLessEqual(w, build.THUMB_BOX[0], f)
                self.assertLessEqual(h, build.THUMB_BOX[1], f)
        hero = os.path.join(ROOT, "images", "hero.jpg")
        self.assertLessEqual(os.path.getsize(hero), 180 * 1024)
        if hasattr(build, "image_size"):
            self.assertEqual(build.image_size(hero), (1248, 1070))

    def test_full_photos_fit_the_box_and_the_budget(self):
        # C2b (2026-10-24): every full photo (the item page's main photo; Stamp Stories shares it) fits PHOTO_BOX
        # (1040 x 1440) and is 250,000 bytes or less; the private photo step reads the box from this exact line
        self.assertRegex(read("build.py"), r'(?m)^PHOTO_BOX = \(1040, 1440\)\r?$')
        listed = [r["image"] for r in build.read_csv(os.path.join(ROOT, "data", "catalog_images.csv"))]
        here = [p for p in listed if os.path.exists(os.path.join(ROOT, *p.split("/")))]
        self.assertGreater(len(here), 300)
        for rel in here:
            p = os.path.join(ROOT, *rel.split("/"))
            self.assertLessEqual(os.path.getsize(p), 250_000, rel)
            size = build.image_size(p)
            self.assertIsNotNone(size, rel)
            self.assertLessEqual(size[0], build.PHOTO_BOX[0], rel)
            self.assertLessEqual(size[1], build.PHOTO_BOX[1], rel)

    def test_thumb_dir_line_is_where_the_photo_step_looks(self):
        # the private photo step on OMEN (make_card_thumbs.py) makes the small copies only when it finds this exact line
        self.assertRegex(read("build.py"), r'(?m)^THUMB_DIR = "images/thumbs"\r?$')

    def test_one_x_copies_fit_the_box_and_the_budget(self):
        # C2c (2026-10-24): 1x screens get a copy that fits THUMB_1X_BOX (240 x 160) at 10 KB or less; the private photo
        # step finds the folder and the box on these exact lines, and build.py drops copies of photos that are gone
        text = read("build.py")
        self.assertRegex(text, r'(?m)^THUMB_1X_DIR = "images/thumbs1x"\r?$')
        self.assertRegex(text, r'(?m)^THUMB_1X_BOX = \(240, 160\)\r?$')
        d = os.path.join(ROOT, *build.THUMB_1X_DIR.split("/"))
        names = [f for f in os.listdir(d) if f.endswith(".jpg")]
        self.assertGreater(len(names), 300)
        keep = {os.path.basename(p) for p in self.imgs.values()}
        self.assertEqual(sorted(set(os.listdir(d)) - keep), [])
        for f in names:
            p = os.path.join(d, f)
            self.assertLessEqual(os.path.getsize(p), 10 * 1024, f)
            w, h = build.image_size(p)
            self.assertLessEqual(w, build.THUMB_1X_BOX[0], f)
            self.assertLessEqual(h, build.THUMB_1X_BOX[1], f)

    def test_cards_offer_the_1x_copy_to_1x_screens(self):
        # C2c: a card photo with a current 1x copy carries srcset "<1x copy> 1x, <card photo> 2x"; src stays the card
        # photo (phones and sharp screens), both files exist, and nearly every catalog card has one
        seen = 0
        for name, lead in [("catalog/index.html", "/"), ("index.html", ""), ("sale.html", ""), ("about.html", ""),
                           ("feedback.html", "")]:
            for src, one, two in re.findall(r'<img src="([^"]+)" srcset="([^" ]+) 1x, ([^" ]+) 2x"', read(name)):
                seen += 1
                self.assertEqual(two, src, name)
                self.assertRegex(one, "^" + re.escape(lead + build.THUMB_1X_DIR) + r"/\d+(?:-e)?\.jpg$", name)
                self.assertEqual(os.path.basename(one), os.path.basename(src), name)
                for f in (one, two):
                    self.assertTrue(os.path.exists(os.path.join(ROOT, *f.lstrip("/").split("/"))), f)
        self.assertGreater(seen, 300)
        cards = re.findall(r'<span class="ph"><img src="/[^"]+"( srcset="[^"]+")?', read("catalog/index.html"))
        self.assertGreater(sum(1 for c in cards if c), 0.95 * len(cards))
        # a "2x" copy counts as half its pixels, so card photos fill their box instead of keeping their own size
        for name, rule in (("assets/catalog.css", ".stamps .ph img"), ("index.html", ".photo-pane .pic img"),
                           ("about.html", ".tile .pic img")):
            self.assertRegex(read(name), re.escape(rule) + r" \{ display: block; width: 100%; height: 100%; object-fit: contain; \}", name)

    def test_home_category_sheet_describes_copies_by_width(self):
        # C2d (2026-11-04): Home's category tiles list both copies by their real pixel width plus sheet_sizes (how wide
        # that photo is drawn), so a phone whose photo needs fewer pixels takes the 1x copy; src stays the card photo, both files exist, and at least half
        # the tiles carry the new form (a tile without a current 1x copy has no srcset; one whose widths can't be read,
        # or whose 1x copy is as wide as the card photo, keeps the "1x, 2x" form - neither should block the refresh)
        home = read("index.html")
        sheet = home[home.index(build.SHEET_START):home.index(build.SHEET_END)]
        tiles = re.findall(r'<img src="([^"]+)" srcset="([^" ]+) (\d+)w, ([^" ]+) (\d+)w" sizes="([^"]+)"', sheet)
        self.assertGreaterEqual(len(tiles), len(re.findall(r"<img ", sheet)) / 2)
        for src, one, w1, two, w2, sizes in tiles:
            self.assertEqual(two, src)
            self.assertEqual(sizes, build.sheet_sizes(*build.image_size(os.path.join(ROOT, *two.split("/")))))
            self.assertRegex(one, "^" + re.escape(build.THUMB_1X_DIR) + r"/\d+(?:-e)?\.jpg$")
            self.assertEqual(build.image_size(os.path.join(ROOT, *one.split("/")))[0], int(w1), one)
            self.assertEqual(build.image_size(os.path.join(ROOT, *two.split("/")))[0], int(w2), two)
            self.assertLess(int(w1), int(w2), one)
        # sheet_sizes was measured against these CSS lines; if one changes, measure the boxes again and update both
        for rule in (".pane { position: relative; background: var(--purple); padding: 14px 40px 14px 14px;",
                     ".photo-pane .pic { height: 8.5rem;",
                     ".photo-pane { grid-template-columns: repeat(2, minmax(0, 1fr)); }",
                     ".photo-pane { grid-template-columns: repeat(4, minmax(0, 1fr)); }"):
            self.assertIn(rule, home)

    def test_sheet_sizes_cover_the_measured_boxes(self):
        # C2d: box widths of Home's .photo-pane .pic measured in Chrome on the live site, Wed 2026-11-04 10:42 PM ET
        # (audit_tools\measure_tile_boxes.mjs; at 320 px the four columns differ, the widest is used). For photos of
        # many shapes, sizes must name at least the drawn width (else a phone gets a soft photo) and at most 2 px more.
        boxes = {320: 117.4, 360: 103.4, 390: 118.4, 412: 129.4, 430: 138.4, 600: 223.4, 703: 274.9, 704: 270.4,
                 800: 318.4, 991: 413.9, 992: 190.4, 1024: 198.4, 1152: 230.4, 1280: 230.4, 1440: 230.4, 1920: 230.4,
                 2560: 230.4}

        def width_at(sizes, vw):
            for part in sizes.split(", "):
                m = re.fullmatch(r"\(min-width: (\d+)(rem|px)\) (.+)", part)
                if m and vw < int(m.group(1)) * (16 if m.group(2) == "rem" else 1):
                    continue
                val = m.group(3) if m else part
                c = re.fullmatch(r"calc\((\d+)vw - (\d+)px\)", val)
                return vw * int(c.group(1)) / 100 - int(c.group(2)) if c else float(val[:-2])

        for w, h in ((160, 320), (266, 320), (300, 320), (320, 320), (452, 320), (480, 320), (480, 270), (480, 160),
                     (480, 100), (138, 160), (240, 160)):
            sizes = build.sheet_sizes(w, h)
            for vw, box in boxes.items():
                drawn = min(box, build.SHEET_BOX_H * w / h)
                self.assertGreaterEqual(width_at(sizes, vw), drawn - 0.01, (w, h, vw, sizes))
                self.assertLessEqual(width_at(sizes, vw), drawn + 2, (w, h, vw, sizes))

    def test_card_srcset_w_falls_back_safely(self):
        import shutil, tempfile
        here = build.HERE
        item = next(i for i in sorted(self.imgs) if build.card_srcset(i, self.imgs))
        rel = self.imgs[item]
        name = os.path.basename(rel)
        parts = [rel, f"{build.THUMB_DIR}/{name}", f"{build.THUMB_1X_DIR}/{name}"]
        with tempfile.TemporaryDirectory() as d:
            try:
                build.HERE = d
                for i, p in enumerate(parts):
                    dst = os.path.join(d, *p.split("/"))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(os.path.join(ROOT, *p.split("/")), dst)
                    os.utime(dst, (1000 + i, 1000 + i))      # the copies are newer than the photo
                imgs = {item: rel}
                w1 = build.image_size(os.path.join(d, *parts[2].split("/")))[0]
                w2, h2 = build.image_size(os.path.join(d, *parts[1].split("/")))
                self.assertEqual(build.card_srcset_w(item, imgs, lambda w, h: f"{w}x{h}"),
                                 f' srcset="{parts[2]} {w1}w, {parts[1]} {w2}w" sizes="{w2}x{h2}"')
                one = os.path.join(d, *parts[2].split("/"))
                with open(one, "wb") as fh:                    # a 1x copy whose width can't be read: the 1x/2x form
                    fh.write(b"x")
                os.utime(one, (2000, 2000))
                self.assertEqual(build.card_srcset_w(item, imgs, build.sheet_sizes), build.card_srcset(item, imgs))
                os.utime(one, (500, 500))                      # older than the photo: no srcset at all
                self.assertEqual(build.card_srcset_w(item, imgs, build.sheet_sizes), "")
            finally:
                build.HERE = here

    def test_card_srcset_never_offers_an_older_1x_copy(self):
        import tempfile
        here = build.HERE
        with tempfile.TemporaryDirectory() as d:
            try:
                build.HERE = d
                for sub in ("images/catalog", build.THUMB_DIR, build.THUMB_1X_DIR):
                    os.makedirs(os.path.join(d, *sub.split("/")))
                full = os.path.join(d, "images", "catalog", "1.jpg")
                small = os.path.join(d, *build.THUMB_DIR.split("/"), "1.jpg")
                one = os.path.join(d, *build.THUMB_1X_DIR.split("/"), "1.jpg")
                for f in (full, small, one):
                    with open(f, "wb") as fh:
                        fh.write(b"x")
                imgs = {"1": "images/catalog/1.jpg", "2": "images/catalog/2.jpg"}
                os.utime(full, (1000, 1000))
                os.utime(small, (2000, 2000))
                os.utime(one, (2000, 2000))
                self.assertEqual(build.card_srcset("1", imgs),
                                 f' srcset="{build.THUMB_1X_DIR}/1.jpg 1x, {build.THUMB_DIR}/1.jpg 2x"')
                self.assertEqual(build.card_srcset("1", imgs, "/"),
                                 f' srcset="/{build.THUMB_1X_DIR}/1.jpg 1x, /{build.THUMB_DIR}/1.jpg 2x"')
                os.utime(one, (500, 500))              # the photo changed after its 1x copy was made: no srcset
                self.assertEqual(build.card_srcset("1", imgs), "")
                self.assertEqual(build.card_srcset("2", imgs), "")    # no photo, no copy
            finally:
                build.HERE = here

    def test_menu_has_catalog_and_every_page_has_the_header_search(self):
        # W4 (Douglas 2026-10-17): Catalog joins the menu on every page; every page has the same header search
        # Free Rhyme Book joins the menu on every page (Douglas 2026-11-15, "A/B/C ALL THREE APPROVED")
        # Research joins the menu and the header search opens it (Douglas 2026-12-22: "support research on stamps upon
        # keyword search"); it reads every listing the catalog holds, plus the checked facts and the stories
        want = ["Home", "Shop", "Catalog", "Research", "Play", "Sale", "About", "Feedback", "Free Rhyme Book"]
        current = {"index.html": "Home", "shop.html": "Shop", "sale.html": "Sale", "about.html": "About",
                   "feedback.html": "Feedback", "catalog/index.html": "Catalog",
                   "rhyme-book.html": "Free Rhyme Book", "research.html": "Research", "play.html": "Play"}
        item = os.path.join("catalog", "item", min(f"{r['item']}.html" for r in self.rows))   # a live page, never a moved one
        current[item.replace(os.sep, "/")] = "Catalog"
        for name, here in current.items():
            t = read(name)
            head = t[t.index('<header class="selvage">'):t.index("</header>")]
            menu = head[head.index('<nav class="menu"'):head.index("</nav>")]
            self.assertEqual(re.findall(r'<li><a href="[^"]+"(?: aria-current="page")?>([^<]+)</a></li>', menu), want, name)
            self.assertEqual(re.findall(r'aria-current="page">([^<]+)<', menu), [here], name)
            forms = re.findall(r'<form class="hfind" action="(/?research\.html)" method="get" role="search" aria-label="Site search">', head)
            self.assertEqual(len(forms), 1, name)
            self.assertIn('<input id="hq" name="q" type="search"', head, name)
            # the eBay store is one click from every page (Douglas 2026-12-22: a greater presence of our eBay store)
            self.assertEqual(head.count(f'<a class="ebay-cta" href="{build.STORE}" target="stampede_ebay">Shop on eBay</a>'), 1, name)
        css = read("assets/catalog.css")
        self.assertIn(".hfind {", css)
        # phones: Home, Shop and the catalog show their own catalog search right under the header instead
        for name in ("index.html", "shop.html"):
            self.assertIn("@media (max-width: 43.99rem) { .hfind { display: none; } }", read(name), name)
        self.assertIn('<body class="own-search">', read("catalog/index.html"))
        self.assertIn("@media (max-width: 43.99rem) { .own-search .hfind { display: none; } }", css)

    def test_every_search_on_the_site_searches_our_catalog(self):
        # W4 (Douglas 2026-10-17): one search behavior - every search box and Shop's popular searches open our catalog;
        # the catalog's no-results panel still offers the eBay store search
        for name in build.PAGES + ["catalog/index.html"]:
            t = read(name)
            for form in re.findall(r"<form[^>]*>", t):
                if name == "catalog/index.html" and 'onsubmit="return false"' in form:
                    continue                     # the catalog's own box filters the page in place
                self.assertRegex(form, r'action="/?(?:catalog/|research\.html)"', f"{name}: {form}")
                self.assertNotIn("ebay.com", form, name)
            self.assertNotIn("_nkw=", t, name)
            self.assertNotIn('name="_nkw"', t, name)
        chips = re.findall(r'<a class="perf" href="catalog/\?q=([^"]+)">', read("shop.html"))
        self.assertGreaterEqual(len(chips), 10)
        empty = read("catalog/index.html")
        empty = empty[empty.index('id="empty"'):]
        self.assertIn(f'<a href="{build.STORE}" target="stampede_ebay">search the eBay store</a>', empty[:600])

    def test_canonicals_unique(self):
        seen = {}
        for p in pages():
            m = re.search(r'<link rel="canonical" href="([^"]+)"', text_of(p))
            self.assertIsNotNone(m, p)
            self.assertNotIn(m.group(1), seen, f"{p} and {seen.get(m.group(1))}")
            seen[m.group(1)] = p

    def test_build_is_deterministic(self):
        first = tree_hash()
        build_site()
        self.assertEqual(first, tree_hash())

    def test_shop_category_links_open_nonempty_filters(self):
        shop = text_of(os.path.join(ROOT, "shop.html"))
        block = shop[shop.index("<!-- CATALOG-CATEGORIES:START"):shop.index("<!-- CATALOG-CATEGORIES:END -->")]
        cats = re.findall(r'href="catalog/\?cat=([a-z0-9-]+)"', block)
        index = text_of(os.path.join(ROOT, "catalog", "index.html"))
        live = set(re.findall(r'data-c="([a-z0-9-]+)"', index))
        self.assertTrue(cats, "no category links in the Shop block")
        self.assertEqual(len(cats), len(set(cats)), "duplicate category link")
        for c in cats:
            self.assertIn(c, live, f"Shop links to an empty category: {c}")
        self.assertEqual(set(cats), live, "Shop list and catalog categories differ")
        self.assertNotIn("stampede-stories", block)

    def test_home_category_sheet_tiles_have_photos_and_live_filters(self):
        home = text_of(os.path.join(ROOT, "index.html"))
        block = home[home.index("<!-- CATEGORY-SHEET:START"):home.index("<!-- CATEGORY-SHEET:END -->")]
        cats = re.findall(r'href="catalog/\?cat=([a-z0-9-]+)"', block)
        imgs = re.findall(r'src="(images/(?:catalog|thumbs)/\d+(?:-e)?\.jpg)"', block)
        index = text_of(os.path.join(ROOT, "catalog", "index.html"))
        live = set(re.findall(r'data-c="([a-z0-9-]+)"', index))
        self.assertEqual(len(cats), 8, "Home category sheet must have eight tiles")
        self.assertEqual(len(imgs), 8, "every category tile needs a photo")
        self.assertEqual(len(set(cats)), 8)
        for c in cats:
            self.assertIn(c, live, c)
        for p in imgs:
            self.assertTrue(os.path.exists(os.path.join(ROOT, p)), p)

    def test_home_newly_listed_is_twelve_newest_with_photos(self):
        home = text_of(os.path.join(ROOT, "index.html"))
        block = home[home.index("<!-- NEWLY-LISTED:START"):home.index("<!-- NEWLY-LISTED:END -->")]
        items = re.findall(r'href="catalog/item/(\d+)\.html"', block)
        imgs = re.findall(r'src="(images/(?:catalog|thumbs)/\d+(?:-e)?\.jpg)"', block)
        self.assertEqual(len(items), 12, "Home must show twelve newly listed cards")
        self.assertEqual(len(set(items)), 12)
        live = {r["item"] for r in self.rows}
        for i in items:
            self.assertIn(i, live, f"Home card for a listing that is not active: {i}")
            self.assertTrue(os.path.exists(os.path.join(ROOT, "catalog", "item", f"{i}.html")))
        for p in imgs:
            self.assertTrue(os.path.exists(os.path.join(ROOT, p)), p)
        self.assertEqual(items, sorted(items, reverse=True), "newest first")

    def test_sitemap_lists_every_item(self):
        sm = text_of(os.path.join(ROOT, "sitemap.xml"))
        for r in self.rows:
            self.assertIn(f"/catalog/item/{r['item']}.html</loc>", sm)

    def test_sitemap_lists_every_hand_written_page_and_no_moved_page(self):
        # Claude 2026-11-15: the Rhyme Book page went live with no sitemap entry; moved pages are never listed
        sm = read("sitemap.xml")
        locs = re.findall(r"<loc>([^<]+)</loc>", sm)
        self.assertEqual(len(locs), len(set(locs)), "an address listed twice")
        for name in build.PAGES + build.SITEMAP_EXTRA:
            self.assertTrue(os.path.exists(os.path.join(ROOT, name)), name)
            self.assertIn(f"{build.SITE}/{name}" if name != "index.html" else f"{build.SITE}/", locs, name)
        for p in moved_pages():
            self.assertNotIn(f"/catalog/item/{os.path.basename(p)}", sm, p)

    def test_moved_pages_send_visitors_on_to_one_live_listing(self):
        # Claude 2026-11-15: an old address of a relisted stamp sends the visitor (and Google) to its live page
        live = {r["item"]: r for r in self.rows}
        moved = build.load_moved()
        got = {}
        for p in moved_pages():
            old = os.path.basename(p)[:-5]
            t = text_of(p)
            new = re.search(r'<meta name="stampede-moved-to" content="(\d+)">', t).group(1)
            got[old] = new
            url = f"/catalog/item/{new}.html"
            self.assertNotIn(old, live, old)
            self.assertIn(new, live, old)
            self.assertTrue(os.path.exists(os.path.join(ROOT, *url.lstrip("/").split("/"))), old)
            self.assertIn(f'<meta http-equiv="refresh" content="0; url={url}">', t, old)
            self.assertIn(f'<link rel="canonical" href="{build.SITE}{url}">', t, old)
            self.assertIn(f'<a href="{url}">', t, old)
            self.assertEqual(build.title_key(moved[old]["title"]), build.title_key(live[new]["title"]), old)
            self.assertNotIn("cloudflareinsights", t, f"{old}: one arrival would count twice (the live page counts it)")
            self.assertNotIn("$", t.replace(html.escape(live[new]["title"], quote=True), ""), old)
        self.assertEqual(got, {k: r["item"] for k, r in build.moved_targets(moved, self.rows).items()})

    def test_moved_record_is_sorted_lf_and_never_lists_a_live_listing(self):
        # LF holds after ANY build, however git checked the file out: build.py writes the record on every run
        # (MovedPageRuleTests.test_a_windows_checkout_of_the_record_loads_the_same_and_is_rewritten_lf)
        raw = bytes_of(os.path.join(ROOT, *build.MOVED_CSV.split(os.sep)))
        self.assertNotIn(b"\r", raw)
        recs = list(csv.DictReader(raw.decode("utf-8").splitlines()))
        self.assertEqual(list(recs[0]), ["item", "title", "removed"])
        items = [r["item"] for r in recs]
        self.assertEqual(items, sorted(items))
        self.assertEqual(len(items), len(set(items)))
        live = {r["item"] for r in self.rows}
        self.assertEqual([i for i in items if i in live], [], "a live listing's number is in the moved record")
        for r in recs:
            self.assertRegex(r["removed"], r"^\d{4}-\d{2}-\d{2}$", r["item"])
            self.assertTrue(r["title"].strip(), r["item"])

    # ---- Sale, About and Feedback (Douglas 2026-10-16, "Polish Sale, About and Feedback") ----

    def test_every_auction_has_an_end_time(self):
        for r in self.rows:
            if r["format"] == "AUCTION":
                self.assertRegex(r["ends"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", r["item"])

    def test_sale_ending_soonest_is_open_auctions_soonest_first(self):
        text = block(read("sale.html"), "SALE-ENDING")
        cards = re.findall(r'<li class="edged" data-ends="([^"]+)"( hidden)?><a class="perf" href="catalog/item/(\d+)\.html">'
                           r'<span class="slot"><img src="(images/(?:catalog|thumbs)/\d+(?:-e)?\.jpg)"', text)
        by_item = {r["item"]: r for r in self.rows}
        cutoff = self.started + datetime.timedelta(minutes=5)
        still_open = [r for r in self.rows if r["format"] == "AUCTION" and r["item"] in self.imgs
                      and (build.parse_utc(r["ends"]) or self.started) > cutoff]
        if not still_open:                  # no auction left to show: no section at all, never an empty one
            self.assertNotIn("<section", text)
            return
        self.assertTrue(cards, "open auctions in the feed but none on the Sale page")
        self.assertLessEqual(len(cards), build.ENDING_MAX)
        # once everything ending before the next build is gone, a full set must still be there to show
        horizon = self.started + datetime.timedelta(hours=build.ENDING_HOURS)
        early_titles = {by_item[c[2]]["title"] for c in cards if build.parse_utc(c[0]) <= horizon}
        later_titles = {r["title"] for r in still_open if build.parse_utc(r["ends"]) > horizon} - early_titles
        after_next_build = [c for c in cards if build.parse_utc(c[0]) > horizon]
        if len(cards) < build.ENDING_MAX:
            self.assertGreaterEqual(len(after_next_build), min(build.ENDING_SHOWN, len(later_titles)),
                                    "too few cards left once the auctions ending before the next build are gone")
        self.assertIn(f'data-show="{build.ENDING_SHOWN}"', text)
        keys = []
        for i, (ends, hidden, item, img) in enumerate(cards):
            r = by_item[item]
            self.assertEqual(r["format"], "AUCTION", item)
            self.assertEqual(ends, r["ends"], item)
            self.assertGreater(build.parse_utc(ends), self.started, f"{item} had ended when the page was built")
            self.assertEqual(bool(hidden), i >= build.ENDING_SHOWN, f"card {i + 1} visibility")
            self.assertTrue(os.path.exists(os.path.join(ROOT, img)), img)
            keys.append((ends, item))
        self.assertEqual(keys, sorted(keys), "soonest first")
        shown_titles = [by_item[c[2]]["title"] for c in cards]
        self.assertEqual(len(shown_titles), len(set(shown_titles)), "one card per title")
        last = max(build.parse_utc(c[0]) for c in cards)
        for r in self.rows:                 # nothing open, photographed and ending sooner was left out
            end = build.parse_utc(r["ends"])
            if r["format"] == "AUCTION" and r["item"] in self.imgs and end and cutoff < end < last \
                    and r["item"] not in {c[2] for c in cards}:
                self.assertIn(r["title"], shown_titles, f"{r['item']} ends sooner but is missing")

    def test_sale_hero_and_markdowns_match_the_markdown_list(self):
        page = read("sale.html")
        hero, marked = block(page, "SALE-HERO"), block(page, "SALE-MARKDOWNS")
        with open(os.path.join(ROOT, "data", "sale_items.csv"), encoding="utf-8-sig", newline="") as f:
            sale = list(csv.DictReader(f))
        today = (self.started - datetime.timedelta(hours=7)).date().isoformat()
        live = {r["item"] for r in self.rows}
        active = [s["item"] for s in sale if s["item"] in live and (s.get("sale_ends") or "") >= today
                  and re.fullmatch(r"\d{4}-\d{2}-\d{2}", s.get("sale_ends") or "")]
        if active:
            self.assertIn("marked down on eBay right now", hero)
            self.assertEqual(re.findall(r'href="catalog/item/(\d+)\.html"', marked),
                             [i for i in dict.fromkeys(active) if i in self.imgs])
        else:
            self.assertNotIn("marked down", hero.lower())
            self.assertNotIn("<section", marked, "a markdown section with no markdown running")
        if "<section" in block(page, "SALE-ENDING"):
            self.assertTrue(active or "ending soonest" in hero)

    def test_sale_blocks_tell_the_truth_in_every_state(self):
        now = datetime.datetime(2026, 10, 16, 8, 0, tzinfo=UTC)

        def row(item, fmt, ends, title=None):
            return {"item": item, "title": title or f"Scott #{item} Test Stamp", "category": "Sheets", "condition": "",
                    "format": fmt, "ebay_url": f"https://www.ebay.com/itm/{item}", "ends": ends}
        listing = [row("101", "AUCTION", "2026-10-16T07:00:00Z"),            # ended an hour before the build
                   row("102", "AUCTION", "2026-10-20T22:47:00Z"),
                   row("103", "AUCTION", "2026-10-18T10:00:00Z"),
                   row("104", "AUCTION", "2026-10-19T10:00:00Z", title="Scott #103 Test Stamp"),   # same title as 103
                   row("105", "FIXED_PRICE", "2026-11-14T20:45:00Z")]
        imgs = {r["item"]: f"images/catalog/{r['item']}.jpg" for r in listing}

        blocks, marked, soon = build.sale_blocks(listing, imgs, [], now)
        self.assertEqual([r["item"] for r in soon], ["103", "102"])
        self.assertEqual(marked, [])
        self.assertIn("Starting low, ending soon.", "\n".join(blocks["hero"]))
        self.assertEqual(blocks["markdowns"], [])
        self.assertEqual(re.findall(r"catalog/item/(\d+)\.html", "\n".join(blocks["ending"])), ["103", "102"])

        on_sale = [{"item": "105", "sale_ends": "2026-10-16"}, {"item": "999", "sale_ends": "2026-12-31"}]
        blocks, marked, _ = build.sale_blocks(listing, imgs, on_sale, now)
        self.assertEqual([r["item"] for r in marked], ["105"])
        self.assertIn("1 stamp is marked down on eBay right now", "\n".join(blocks["hero"]))
        self.assertIn('<span class="tag">Marked down</span>', "\n".join(blocks["markdowns"]))

        for stale in ({"item": "105", "sale_ends": "2026-10-15"}, {"item": "105", "sale_ends": ""},
                      {"item": "105", "sale_ends": "10/20/2026"}, {"item": "105"}):
            blocks, marked, _ = build.sale_blocks(listing, imgs, [stale], now)
            self.assertEqual(marked, [], stale)
            self.assertNotIn("marked down", "\n".join(blocks["hero"]).lower(), stale)

        batch = ([row(str(200 + i), "AUCTION", "2026-10-16T09:00:00Z") for i in range(15)]
                 + [row(str(300 + i), "AUCTION", "2026-10-21T09:00:00Z") for i in range(15)])
        _, _, soon = build.sale_blocks(batch, {r["item"]: "x.jpg" for r in batch}, [], now)
        self.assertEqual(len(soon), 15 + build.ENDING_SHOWN, "the whole day's batch plus a full set after it")

        blocks, marked, soon = build.sale_blocks([listing[0], listing[4]], imgs, [], now)
        self.assertEqual(soon, [])
        self.assertEqual(blocks["ending"], [])
        self.assertIn("No auctions are running", "\n".join(blocks["hero"]))
        for b in blocks.values():
            self.assertNotIn("$", "\n".join(b))

    def test_about_tiles_one_per_kind_with_photos_and_live_filters(self):
        tiles = re.findall(r'<li><a class="tile perf" href="catalog/\?kind=([a-z-]+)"><span class="pic">'
                           r'<img src="(images/(?:catalog|thumbs)/\d+(?:-e)?\.jpg)"[^>]*></span><b>([^<]+)</b><span>(\d+) on the shelf</span>',
                           block(read("about.html"), "ABOUT-KINDS"))
        expected = [(k, label, sum(1 for r in self.rows if test(r))) for k, label, test in build.KINDS
                    if any(test(r) and r["item"] in self.imgs for r in self.rows)]
        self.assertEqual([(k, html.unescape(label), int(n)) for k, _, label, n in tiles], expected)
        self.assertTrue(tiles, "no About tiles")
        index = read("catalog/index.html")
        for k, img, _, _ in tiles:
            self.assertTrue(os.path.exists(os.path.join(ROOT, img)), img)
            self.assertIn(f'<option value="kind:{k}">', index)
            self.assertRegex(index, rf'data-k="[^"]*\b{k}\b', f"no catalog card of kind {k}")
            r = next(r for r in self.rows if r["item"] == item_of(img))
            self.assertIn(k, build.kinds_of([r]), f"the {k} tile shows a stamp of another kind")

    def test_feedback_fresh_is_newest_not_shown_on_home_or_about(self):
        items = re.findall(r'href="catalog/item/(\d+)\.html"', block(read("feedback.html"), "FEEDBACK-FRESH"))
        self.assertEqual(len(items), build.FRESH_COUNT)
        home, about = read("index.html"), read("about.html")
        elsewhere = set(re.findall(r'href="catalog/item/(\d+)\.html"', block(home, "NEWLY-LISTED")))
        elsewhere |= {item_of(i) for i in re.findall(r'src="(images/(?:catalog|thumbs)/\d+(?:-e)?\.jpg)"', block(home, "CATEGORY-SHEET"))}
        elsewhere |= {item_of(i) for i in re.findall(r'src="(images/(?:catalog|thumbs)/\d+(?:-e)?\.jpg)"', block(about, "ABOUT-KINDS"))}
        by_item = {r["item"]: r for r in self.rows}
        seen_titles = {by_item[i]["title"] for i in elsewhere}
        for i in items:
            self.assertIn(i, self.imgs, i)
            self.assertNotIn(i, elsewhere, f"{i} is already on Home or About")
            self.assertNotIn(by_item[i]["title"], seen_titles, f"{i} repeats a title shown elsewhere")
            seen_titles.add(by_item[i]["title"])
        self.assertEqual(items, sorted(items, reverse=True), "newest first")

    def test_catalog_reads_kind_and_format_from_the_link(self):
        index = read("catalog/index.html")
        self.assertIn("params.get('kind')", index)
        self.assertIn("params.get('fmt')", index)
        self.assertIn('<option value="Auction">Auction</option>', index)

    def test_about_hero_has_one_start_shopping_button(self):
        # A1 (2026-10-24): About's first screen offers one clear way to start shopping, the same catalog button Home and
        # Shop use (scorecard A1: name, what we sell, a search box and one obvious "start shopping" action, no scrolling)
        about = read("about.html")
        hero = about[about.index('<section class="hero">'):about.index("</section>", about.index('<section class="hero">'))]
        self.assertEqual(re.findall(r'<a class="btn"[^>]*>[^<]*</a>', hero), ['<a class="btn" href="catalog/">Browse the full catalog</a>'])
        for page in ("index.html", "shop.html"):   # there it is the quieter style since A3b; same link and words
            self.assertIn('<a class="btn alt" href="catalog/">Browse the full catalog</a>', read(page), page)

    def test_one_action_leads_on_every_hand_written_page(self):
        # A3b (2026-10-24, scorecard A3): exactly one filled action per page; every other button is "btn alt"
        # (outlined, same size and words). Home and Shop lead with their catalog search; the other three with a button.
        hero_search = re.compile(r'<form class="find"[^>]*>.*?<button type="submit">Search</button>', re.S)
        for page, lead in (("index.html", "search+store"), ("shop.html", "search"), ("sale.html", "btn"),
                           ("about.html", "btn"), ("feedback.html", "btn")):
            t = read(page)
            main = t[t.index('<main id="main">'):t.index("</main>")]
            filled = re.findall(r'<a class="btn"[ >]', main)
            self.assertEqual(len(filled), 0 if lead == "search" else 1, page)
            if lead.startswith("search"):
                self.assertTrue(hero_search.search(main), page)
            if lead == "search+store":   # Douglas 2026-12-22: Home's banner gives our eBay store its own filled button
                self.assertIn(f'<a class="btn" href="{build.STORE}" target="stampede_ebay">Shop our eBay store</a>', main, page)
            self.assertIn(".btn.alt { background: transparent; color: var(--link); border-color: var(--link); }", t, page)
            self.assertGreaterEqual(main.count('<a class="btn alt" '), 1, page)

    def test_hand_written_pages_have_canonical_share_image_and_icon(self):
        # W6 (2026-10-17): one canonical matching the sitemap, a share image and an icon (so no /favicon.ico 404), and the
        # brand font from our own copy only (W9: the cross-site second source is gone)
        sitemap = read("sitemap.xml")
        for name in build.PAGES:
            t = read(name)
            h = t[:t.index("</head>")]
            want = f"{build.SITE}/" if name == "index.html" else f"{build.SITE}/{name}"
            self.assertEqual(re.findall(r'<link rel="canonical" href="([^"]+)">', h), [want], name)
            self.assertIn(f"<loc>{want}</loc>", sitemap, name)
            self.assertEqual(len(re.findall(r'<meta property="og:image" content="https://www\.stampedestamps\.store/images/[^"]+">', h)), 1, name)
            self.assertEqual(re.findall(r'<link rel="icon" href="([^"]+)"', h), ["images/icon-32.png"], name)   # W14
            self.assertNotIn("stampedestamps.github.io/stampede-stories/assets/fonts", t, name)
            desc = re.search(r'<meta name="description" content="([^"]*)">', h).group(1)
            self.assertEqual(re.search(r'<meta property="og:description" content="([^"]*)">', h).group(1), desc, name)
            if name == "feedback.html":   # hard rule 12: no undated trust number in the search snippet
                self.assertNotIn("%", desc)

    def test_shop_pictures(self):
        # Douglas 2026-12-21: eight shop pictures, no captions, never on a page that shows an item for sale as if it were
        # stock. Every picture is offered at 480, 768 and 1280 px, says what it shows, and keeps its box while it loads.
        d = os.path.join(ROOT, "images", "shop")
        cap = {480: 40 * 1024, 640: 60 * 1024, 768: 80 * 1024, 960: 130 * 1024, 1280: 210 * 1024}
        used, extra, want = set(), set(), {"index.html": 1, "about.html": 7, "shop.html": 1, "feedback.html": 1}
        for page in build.PAGES:
            h = read(page)
            tags = re.findall(r'<img src="images/shop/[^>]*>', h)
            self.assertEqual(len(tags), want.get(page, 0), page)
            self.assertEqual(h.count("<figcaption"), 0, page)
            # 640: About on a phone (2026-12-29). 960: the Home banner on a laptop (2026-12-30)
            widths = {"about.html": (480, 640, 768, 1280), "index.html": (480, 768, 960, 1280)}.get(page, (480, 768, 1280))
            for tag in tags:
                name = re.match(r'<img src="images/shop/([a-z-]+)-768\.webp"', tag).group(1)
                used.add(name)
                extra.update((name, w) for w in widths if w not in (480, 768, 1280))
                self.assertEqual(re.search(r'srcset="([^"]*)"', tag).group(1),
                                 ", ".join(f"images/shop/{name}-{w}.webp {w}w" for w in widths))
                self.assertRegex(tag, r' sizes="[^"]+" width="1280" height="720" alt="[^"]{20,}"')
        self.assertEqual(sorted(os.listdir(d)),
                         sorted([f"{n}-{w}.webp" for n in used for w in (480, 768, 1280)] + [f"{n}-{w}.webp" for n, w in extra]))
        for f in os.listdir(d):
            p, w = os.path.join(d, f), int(f[:-5].rsplit("-", 1)[1])
            with open(p, "rb") as fh:
                head = fh.read(30)
            self.assertEqual((head[:4], head[8:16]), (b"RIFF", b"WEBPVP8 "), f)
            self.assertEqual((int.from_bytes(head[26:28], "little") & 0x3FFF, int.from_bytes(head[28:30], "little") & 0x3FFF),
                             (w, w * 9 // 16), f)
            self.assertLessEqual(os.path.getsize(p), cap[w], f)
        self.assertEqual(len(used), 8)

    def test_share_card_and_sharp_hero(self):
        # Brand set 2026-12-06: link previews use images/og-image.jpg at 1200 x 630 (Facebook's full card size), with its
        # size declared; Home's hero is one sharp file (its size is pinned in the C2 test above), with no second copy.
        og = os.path.join(ROOT, "images", "og-image.jpg")
        self.assertLessEqual(os.path.getsize(og), 200 * 1024)
        self.assertEqual(build.image_size(og), (1200, 630))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "images", "hero@2x.jpg")))
        # Douglas 2026-12-21: the shopfront leads Home; the horse stays the icon, the share card and the 404 page's logo
        home = read("index.html")
        hero = home[home.index('<section class="hero banner">'):home.index("</section>", home.index('<section class="hero banner">'))]
        self.assertIn('images/shop/storefront-768.webp', hero)
        self.assertNotIn("hero.jpg", home)
        self.assertIn("/images/hero.jpg", read("404.html"))
        for name in build.PAGES:
            h = read(name)[:read(name).index("</head>")]
            self.assertIn('<meta property="og:image" content="https://www.stampedestamps.store/images/og-image.jpg">', h, name)
            self.assertIn('<meta property="og:image:width" content="1200">', h, name)
            self.assertIn('<meta property="og:image:height" content="630">', h, name)
        cat = read("catalog/index.html")
        self.assertIn('/images/og-image.jpg">\n<meta property="og:image:width" content="1200">', cat)

    def test_every_page_uses_the_small_site_icon(self):
        # W14 (2026-10-18): the browser-tab icon was images/hero.jpg (the 156 KB logo photo) on every page; now a 32 x 32
        # PNG (+ a 180 x 180 home-screen icon) made from the same logo. hero.jpg stays the Home logo and the share image.
        def png_size(rel):
            with open(os.path.join(ROOT, rel), "rb") as f:
                head = f.read(24)
            self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n", rel)
            return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big"), os.path.getsize(os.path.join(ROOT, rel))
        w, h, n = png_size("images/icon-32.png")
        self.assertEqual((w, h), (32, 32)); self.assertLess(n, 8 * 1024)
        w, h, n = png_size("images/apple-touch-icon.png")
        self.assertEqual((w, h), (180, 180)); self.assertLess(n, 40 * 1024)
        hand = [(name, read(name), "images/") for name in build.PAGES]
        built = [(p[len(ROOT) + 1:], text_of(p), "/images/") for p in pages()]
        for name, t, pre in hand + built:
            head = t[:t.index("</head>")]
            self.assertEqual(re.findall(r'<link rel="icon" href="([^"]+)" type="image/png" sizes="32x32">', head), [pre + "icon-32.png"], name)
            self.assertEqual(re.findall(r'<link rel="apple-touch-icon" href="([^"]+)">', head), [pre + "apple-touch-icon.png"], name)
            self.assertEqual(len(re.findall(r'<link rel="(?:shortcut )?icon"', head)), 1, name)

    def test_every_page_preloads_the_brand_font_it_uses(self):
        # W12 step 1 (2026-10-18): the League Gothic file is preloaded from the page head, so it arrives with the HTML
        # instead of after the CSS is read; the preload must name the SAME address as the @font-face (else it downloads twice)
        font = "fonts/league-gothic-latin-400-normal.woff2"
        self.assertTrue(os.path.exists(os.path.join(ROOT, font)))
        css = read("assets/catalog.css")
        self.assertIn(f'url("/{font}")', css)
        hand = [(name, read(name), font) for name in build.PAGES]
        built = [(p[len(ROOT) + 1:], text_of(p), "/" + font) for p in pages()]
        for name, t, want in hand + built:
            head = t[:t.index("</head>")]
            self.assertEqual(re.findall(r'<link rel="preload" href="([^"]+)" as="font" type="font/woff2" crossorigin>', head), [want], name)
            self.assertEqual(head.count('rel="preload"'), 1, name)
            if name in build.PAGES:   # the hand-written pages carry their own @font-face with the same relative address
                self.assertIn(f'url("{font}")', t, name)
        # W12 step 2 (2026-10-22): font-display optional everywhere the font is declared, so a late font never swaps in
        # and moves the page (the preload above makes it arrive in time on most connections)
        for name in build.PAGES + ["assets/catalog.css"]:
            t = read(name)
            self.assertEqual(t.count("font-display: optional;"), 1, name)
            self.assertNotIn("font-display: swap", t, name)

    def test_structured_data_parses_and_never_carries_a_price(self):
        # W6: one JSON-LD block, on Home (OnlineStore); hard rule 1 - no price, offer or rating, ever. The catalog's
        # ItemList was left out (parent ruling 2026-10-17): Google shows ItemList carousels only for courses, movies,
        # recipes and restaurants, and the sitemap already lists every item page.
        found = []
        for name in build.PAGES + ["catalog/index.html"]:
            for blk in ld_blocks(read(name)):
                data = json.loads(blk)
                found.append((name, data["@type"]))
                self.assertNotIn("$", blk, name)
                for k, v, holder in walk(data):
                    self.assertIsNone(re.search(r"(?i)price|offer|rating", k), f"{name}: {k}")
        self.assertEqual(found, [("index.html", "OnlineStore")])
        home = json.loads(ld_blocks(read("index.html"))[0])
        self.assertEqual(home["url"], f"{build.SITE}/")
        self.assertIn(build.STORE, home["sameAs"])
        for p in pages()[1:]:
            self.assertNotIn("application/ld+json", text_of(p), os.path.basename(p))

    def test_counts_agree_with_what_the_filters_show(self):
        # W13 (2026-10-17): every number a visitor sees counts listings, and so does the catalog's counter (listings
        # with the same title share one card), so a tile's number is exactly what its filter shows
        index = read("catalog/index.html")
        cards = re.findall(r'<li class="edged" data-t="[^"]*" data-c="([a-z0-9-]+)" data-f="[^"]*" '
                           r'data-n="(\d+)" data-na="(\d+)" data-k="([^"]*)">', index)
        self.assertEqual(len(cards), index.count('<li class="edged"'))
        n = len(self.rows)
        self.assertEqual(sum(int(c[1]) for c in cards), n)
        self.assertEqual(sum(int(c[2]) for c in cards), sum(1 for r in self.rows if r["format"] == "AUCTION"))
        self.assertIn(f"All {n} StampedeUSA listings in one place", index)
        self.assertIn(f'<p class="count" id="count" aria-live="polite">Showing {n} of {n} listings</p>', index)
        self.assertIn(f"<title>The catalog: {n} listings | StampedeUSA</title>", index)
        self.assertIn("count.textContent = 'Showing ' + shown + ' of ' + total + ' listings';", index)
        home = read("index.html")
        block = home[home.index("<!-- CATEGORY-SHEET:START"):home.index("<!-- CATEGORY-SHEET:END -->")]
        tiles = re.findall(r'href="catalog/\?cat=([a-z0-9-]+)">.*?<span>(\d+) listings?</span></a>', block)
        self.assertEqual(len(tiles), 8)
        for cat, num in tiles:
            self.assertEqual(int(num), sum(int(c[1]) for c in cards if c[0] == cat), cat)
        self.assertNotRegex(block, r"\d+ stamps?</span>")
        kinds = re.findall(r'href="catalog/\?kind=([a-z-]+)">.*?<span>(\d+) on the shelf</span>', read("about.html"))
        self.assertTrue(kinds)
        for k, num in kinds:
            self.assertEqual(int(num), sum(int(c[1]) for c in cards if k in c[3].split()), k)

    def test_readable_line_length_and_tall_menu_links(self):
        # W13 (2026-10-17): running text stops at about 70 characters (50ch: an average letter here is 0.70-0.77 of
        # the width of "0"), and every menu link is at least 24 px tall (32 px; 43 px on phones)
        capped = {"shop.html": (".hero .lede", ".note"), "sale.html": (".verse", ".note"),
                  "about.html": (".hero .lede", ".verse", ".prose p"), "feedback.html": (".hero .lede", ".asof", ".note"),
                  "assets/catalog.css": (".hero .lede", ".note")}
        for name in ("index.html", "shop.html", "sale.html", "about.html", "feedback.html", "assets/catalog.css"):
            t = read(name)
            self.assertIn(".menu a { display: inline-block; }", t, name)
            self.assertIn(".menu a { padding: .7rem 0 .3rem; } }", t, name)
            for sel in capped.get(name, ()):
                self.assertRegex(t, r"\n\s*" + re.escape(sel) + r" \{[^}]*max-width: 50ch;", f"{name} {sel}")
        self.assertIn('<p class="verse">Combine wins, shipping drops too,<br>follow us &mdash; fresh finds for you.<br>', read("about.html"))

    def test_the_2026_12_look_is_linked_last_on_every_page(self):
        # Douglas 2026-12-22 ("much more modern, crisp, photographic"): one stylesheet, assets/modern.css, restyles every
        # page; it must come after the page's own styles (a later rule wins) and exist. Removing the link undoes the look.
        self.assertTrue(os.path.exists(os.path.join(ROOT, "assets", "modern.css")))
        hand = [(name, read(name), "assets/modern.css") for name in build.PAGES + ["rhyme-book.html", "privacy.html"]]
        hand.append(("404.html", read("404.html"), "/assets/modern.css"))
        built = [(p[len(ROOT) + 1:], text_of(p), "/assets/modern.css") for p in pages()]
        built.append(("research.html", read("research.html"), "/assets/modern.css"))
        for name, t, want in hand + built:
            head = t[:t.index("</head>")]
            self.assertEqual(re.findall(r'<link rel="stylesheet" href="([^"]*modern\.css)">', head), [want], name)
            self.assertTrue(head.rstrip().endswith(f'<link rel="stylesheet" href="{want}">'), name)
        css = read("assets/modern.css")
        self.assertNotIn("http", css.replace("https://", "http"))        # rule 8: no outside font, image or sheet
        self.assertNotIn("@import", css)

    def test_home_banner_names_our_ebay_store_with_dated_numbers(self):
        # Douglas 2026-12-22: "a greater presence of our ebay store on that site - specifically the home page banner".
        # The banner's store card shows the store's own logo and name, the Feedback page's dated numbers (hard rule 12)
        # and one filled button to the store; no eBay logo, no price, no undated claim.
        home = read("index.html")
        card = home[home.index('<aside class="storecard"'):home.index("</aside>")]
        self.assertIn('<img src="images/ebay-store-logo.webp" width="192" height="192" alt="', card)
        self.assertTrue(os.path.exists(os.path.join(ROOT, "images", "ebay-store-logo.webp")))
        self.assertLess(os.path.getsize(os.path.join(ROOT, "images", "ebay-store-logo.webp")), 30 * 1024)
        self.assertIn("STAMPede_STAMPS_USA", card)
        self.assertEqual(card.count('target="stampede_ebay"'), 2)        # the store button and the feedback link
        self.assertRegex(card, r"eBay feedback ratings for the last 12 months, as of [A-Z][a-z]+ \d{1,2}, \d{4}\.")
        self.assertNotIn("%", card)
        self.assertNotIn("$", card)

    def test_home_shelf_line_counts_what_the_catalog_filters_show(self):
        home = read("index.html")
        line = block(home, "STORE-SHELF")
        n = len(self.rows)
        auctions = sum(1 for r in self.rows if r["format"] == "AUCTION")
        fixed = sum(1 for r in self.rows if r["format"] == "FIXED_PRICE")
        self.assertIn(f'<li><a href="catalog/"><b>{n}</b> listings live</a></li>', line)
        if auctions:
            self.assertRegex(line, rf'<li><a href="catalog/\?fmt=Auction"><b>{auctions}</b> auctions?</a></li>')
        if fixed:
            self.assertIn(f'<li><a href="catalog/?fmt=Buy%20It%20Now"><b>{fixed}</b> Buy It Now</a></li>', line)
        self.assertEqual(build.shelf_line([], {"as_of": "2026-12-22"})[0], '<li><a href="catalog/"><b>0</b> listings live</a></li>')
        self.assertEqual(len(build.shelf_line([], {})), 2)               # no auctions, no Buy It Now: those pills are left out
        self.assertRegex(line, r"as of \d{4}-\d{2}-\d{2}</a></li>")

    def test_research_page_searches_only_what_the_site_already_says(self):
        # Douglas 2026-12-22: "support research on stamps upon keyword search". The page and its data are written by the
        # build from the same checked files the item and issue pages use; nothing in the data is new, priced or graded.
        page = read("research.html")
        data = json.loads(read("assets/research.json"))
        self.assertIn(f'<link rel="canonical" href="{build.SITE}/research.html">', page)
        self.assertIn(f"<loc>{build.SITE}/research.html</loc>", read("sitemap.xml"))
        self.assertIn("get('/assets/research.json')", page)
        self.assertIn("get('/assets/us_stamps.json')", page)
        self.assertEqual(page.count("static.cloudflareinsights.com/beacon.min.js"), 1)
        self.assertNotIn("_nkw", page)
        self.assertNotIn("innerHTML", page)                              # results are built as text nodes, never as markup
        facts, _ = build.load_issues()
        keys = build.issue_keys(facts)
        self.assertEqual([i["k"] for i in data["issues"]], [build.scott_text(k) for k in keys])
        for i in data["issues"]:
            self.assertTrue(os.path.exists(os.path.join(ROOT, *i["u"].strip("/").split("/"))), i["u"])
        titles = {r["title"] for r in self.rows}
        self.assertEqual({i["t"] for i in data["items"]}, titles)
        self.assertEqual(sum(i["n"] for i in data["items"]), len(self.rows))
        live = {r["item"] for r in self.rows}
        for i in data["items"]:
            self.assertIn(i["i"], live)
            if "p" in i:
                self.assertTrue(os.path.exists(os.path.join(ROOT, *i["p"].strip("/").split("/"))), i["p"])
        stories = build.load_stories()
        told = {s["story"] for t, s in stories.items() if t in titles}
        self.assertEqual({s["s"] for s in data["stories"]}, told)
        self.assertEqual(len(data["stories"]), len(told))
        for s in data["stories"]:
            self.assertIn(s["i"], live)
        blob = json.dumps(data, ensure_ascii=False)
        for t in sorted(titles, key=len, reverse=True):                  # titles may carry a face value; strip them first
            blob = blob.replace(json.dumps(t, ensure_ascii=False)[1:-1], "")
        self.assertNotIn("$", blob)
        self.assertEqual(data["as_of"], build.load()[2].get("as_of", ""))

    def test_every_us_stamp_shows_our_photo_when_on_the_shelf_else_the_museum_picture(self):
        stamps = json.loads(read("assets/us_stamps.json"))["stamps"]
        us, (facts, _) = build.load_us(), build.load_issues()
        self.assertEqual({s["k"] for s in stamps}, {build.scott_text(k) for k in {**us, **facts} if build.scott_parts(k)})
        live = {r["item"] for r in self.rows}
        for s in stamps:
            for item, _title in s.get("s", []):
                self.assertIn(item, live, s["k"])
            if "p" in s:
                self.assertTrue(os.path.exists(os.path.join(ROOT, *s["p"].strip("/").split("/"))), s["p"])
                self.assertEqual(s["p"].startswith("/images/us/"), "own" not in s, s["k"])

    def test_a_csv_reads_the_same_with_either_line_ending(self):
        with tempfile.TemporaryDirectory() as d:
            got = []
            for eol in (b"\n", b"\r\n"):
                p = os.path.join(d, "s.csv")
                with open(p, "wb") as f:
                    f.write(b'title,story\nA,"One.\n\nTwo."\n'.replace(b"\n", eol))
                got.append(build.read_csv(p))
            self.assertEqual(got[0], [{"title": "A", "story": "One.\n\nTwo."}])
            self.assertEqual(got[0], got[1])

    def test_research_data_is_the_same_on_every_build(self):
        first = read("assets/research.json")
        rows_, imgs, meta = build.load()
        issues = build.about_titles(build.load_issues(), build.load_about(), rows_)   # as main() does (2026-12-22)
        again = build.research_data(rows_, imgs, meta, issues, build.load_stories(), build.load_about(),
                                    build.issue_keys(issues[0]), build.issue_shelf(rows_, issues))
        self.assertEqual(json.dumps(again, ensure_ascii=False, separators=(",", ":")) + "\n", first)

    def test_stories_are_sourced_and_shown(self):
        # Douglas 2026-12-22: each item has a story. Every story names the pages it was checked against, never a
        # dealer's or a marketplace's, and carries no "$", value talk or condition grade.
        stories = build.load_stories()
        self.assertGreater(len(stories), 0)
        banned = re.compile(r"(?i)\$|\b(?:price[ds]?|values?|valued|worth|rare|scarce|invest\w*|mnh|hinged|hinge|"
                            r"centering|centered|gum|grade[ds]?|superb|xf|vf|premium)\b")
        shops = re.compile(r"(?i)^https://[^/]*(?:ebay|hipstamp|mysticstamp|amazon|etsy|delcampe)\.")
        for t, s in stories.items():
            urls = s["sources"].split()
            self.assertTrue(s["headline"] and urls, t)
            self.assertTrue(all(u.startswith(("https://", "http://www.uspostalbulletins.com/")) and not shops.match(u) for u in urls), f"{t}: {urls}")
            self.assertIsNone(banned.search(s["headline"] + " " + s["story"]), t)
        for r in self.rows:
            with open(os.path.join(ROOT, "catalog", "item", f"{r['item']}.html"), encoding="utf-8") as f:
                self.assertEqual('<section class="story"' in f.read(), r["title"] in stories, r["item"])

    def test_issue_facts_are_checked_facts_only(self):
        # Douglas 2026-10-17, "Checked facts only": every row names the authority that checked it; no dollar sign
        # (a dollar face value is spelled out), no condition grade, no value talk
        facts, titles = build.load_issues()
        self.assertGreater(len(facts), 0)
        banned = re.compile(r"(?i)\$|\b(?:price[ds]?|values?|valued|worth|rare|scarce|invest\w*|mnh|hinged|hinge|"
                            r"centering|centered|gum|grade[ds]?|superb|xf|vf|premium)\b")
        for s, f in facts.items():
            self.assertTrue(f["issue"] and f["issued"] and f["face"], s)
            self.assertIn(f["source"], ("Scott catalog", "web"), s)
            # Douglas 2026-10-18, "facts checked against the Scott catalog or USPS, shown with their source": links go to
            # USPS pages only (the Postal Bulletin archive serves only http), never to a dealer's or anyone else's site
            usps = ("https://about.usps.com/", "https://www.stampsforever.com/", "http://www.uspostalbulletins.com/")
            urls = f["source_url"].split()
            self.assertTrue(all(u.startswith(usps) for u in urls), f"{s}: {urls}")
            self.assertTrue(urls if f["source"] == "web" else True, s)
            for k, v in f.items():
                if k not in ("source_url",):
                    self.assertIsNone(banned.search(v), f"{s} {k}: {v}")
        for t, ss in titles.items():
            self.assertTrue(ss and all(s in facts for s in ss), t)

    def test_item_pages_show_issue_facts_only_when_every_number_is_checked(self):
        facts, titles = build.load_issues()
        about = build.load_about()
        shown = 0
        for r in self.rows:
            text = text_of(os.path.join(ROOT, "catalog", "item", f"{r['item']}.html"))
            mapped = titles.get(r["title"]) or []
            # 2026-12-22: a listing with its own checked fact list keeps that list (it links to the issue pages instead;
            # tests/test_five.py); the issue box is for a listing that has none
            own = bool(about.get(r["title"]) and json.loads(about[r["title"]]["rows"] or "[]"))
            self.assertEqual('<section class="issue"' in text, bool(mapped) and all(s in facts for s in mapped) and not own, r["item"])
            if '<section class="issue"' not in text:
                continue
            shown += 1
            start = text.index('<section class="issue"')
            sec = text[start:text.index("</section>", start)]
            self.assertLess(text.index('<div class="buy">'), start, r["item"])   # below the button: first screen unchanged
            for s in mapped:
                self.assertIn(html.escape(facts[s]["issue"], quote=True), sec, f"{r['item']} {s}")
            self.assertIn("The eBay listing shows this item's own photos and condition.", sec, r["item"])
        self.assertGreater(shown, 0)
        one = build.issue_box("T", ({"1": {"issue": "A Issue", "issued": "May 1, 1950", "face": "3¢", "source": "Scott catalog",
                                           "source_url": ""}}, {"T": ["1"]}))
        self.assertIn("<b>Issue</b><span>A Issue</span>", one)
        self.assertIn("Checked against the Scott catalog.", one)
        self.assertEqual(build.issue_box("T", ({"1": {"issue": "A", "issued": "1950", "face": "3¢", "source": "Scott catalog",
                                                       "source_url": ""}}, {"T": ["1", "2"]})), "")   # never in part


class MovedPageRuleTests(unittest.TestCase):
    """The moved-page and sitemap-date rules on made-up listings (Claude 2026-11-15; no build needed)."""

    def test_an_old_address_goes_to_the_one_live_listing_with_its_title(self):
        moved = {"100": {"item": "100", "title": "Scott #1 (Used) 1847 5c Franklin", "removed": "2026-11-01"}}
        rows = [{"item": "200", "title": "scott #1 (used)  1847 5c FRANKLIN"}, {"item": "300", "title": "Scott #2"}]
        self.assertEqual({k: r["item"] for k, r in build.moved_targets(moved, rows).items()}, {"100": "200"})

    def test_no_moved_page_when_the_title_is_gone_shared_or_its_number_is_live(self):
        moved = {"100": {"item": "100", "title": "A", "removed": "d"},     # no live listing has it
                 "101": {"item": "101", "title": "B", "removed": "d"},     # two live listings have it
                 "102": {"item": "102", "title": "C", "removed": "d"}}     # its own number is live again
        rows = [{"item": "200", "title": "B"}, {"item": "201", "title": "B"}, {"item": "102", "title": "C"}]
        self.assertEqual(build.moved_targets(moved, rows), {})

    def test_titles_match_through_entities_case_and_spacing(self):
        self.assertEqual(build.title_key("Scott &amp; Co  #5 "), build.title_key("scott & co #5"))
        self.assertNotEqual(build.title_key("Scott #5"), build.title_key("Scott #5a"))

    def test_note_removed_records_only_pages_whose_listing_has_gone(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            def put(name, text):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            put("200.html", "<title>Live one | StampedeUSA</title>")
            put("100.html", "<title>Gone &amp; sold | StampedeUSA</title>")
            put("101.html", build.build_moved({"item": "200", "title": "Live one"}))
            put("notes.txt", "<title>Not a page | StampedeUSA</title>")
            moved = {}
            self.assertEqual(build.note_removed(moved, d, {"200"}, "2026-11-15"), 1)
            self.assertEqual(moved, {"100": {"item": "100", "title": "Gone & sold", "removed": "2026-11-15"}})
            self.assertEqual(build.note_removed(moved, d, {"200"}, "2026-11-16"), 0)   # recorded once; its date kept
            self.assertEqual(moved["100"]["removed"], "2026-11-15")
            self.assertEqual(build.note_removed({}, os.path.join(d, "missing"), set(), "x"), 0)

    def test_a_moved_page_is_never_read_back_as_a_listing(self):
        page = build.build_moved({"item": "200", "title": 'Scott #1 "Franklin" <5c>'})
        self.assertIsNone(build.page_title(page))
        self.assertIn('<meta http-equiv="refresh" content="0; url=/catalog/item/200.html">', page)
        self.assertIn("Scott #1 &quot;Franklin&quot; &lt;5c&gt;", page)
        self.assertEqual(build.page_title("<title>Scott #1 &amp; 2 | StampedeUSA</title>"), "Scott #1 & 2")

    def test_a_listing_that_comes_back_leaves_the_moved_record(self):
        # a number that dropped out of one export and is live again is no longer "moved"
        moved = {"100": {"item": "100", "title": "A", "removed": "d"}, "101": {"item": "101", "title": "B", "removed": "d"}}
        self.assertEqual(build.drop_returned(moved, {"101", "300"}), ["101"])
        self.assertEqual(sorted(moved), ["100"])
        self.assertEqual(build.drop_returned(moved, set()), [])

    def _record_in(self, folder, raw):
        os.makedirs(os.path.join(folder, "data"))
        with open(os.path.join(folder, *build.MOVED_CSV.split(os.sep)), "wb") as f:
            f.write(raw)

    def test_a_windows_checkout_of_the_record_loads_the_same_and_is_rewritten_lf(self):
        # 2026-11-21, found before the merge: with core.autocrlf=true git writes data/moved_items.csv with CRLF, and on
        # a day when no listing ended nothing rewrote it, so the record's own test failed in the morning refresh
        import tempfile
        from unittest import mock
        lf = b'item,title,removed\n100,"Scott #1, Used",2026-11-01\n101,Scott #2 &amp; 3,2026-11-02\n'
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self._record_in(a, lf)
            self._record_in(b, lf.replace(b"\n", b"\r\n"))
            with mock.patch.object(build, "HERE", a):
                from_lf = build.load_moved()
            with mock.patch.object(build, "HERE", b):
                from_crlf = build.load_moved()
                build.write_moved(from_crlf)
            self.assertEqual(from_crlf, from_lf)
            self.assertEqual(from_lf["100"], {"item": "100", "title": "Scott #1, Used", "removed": "2026-11-01"})
            with open(os.path.join(b, *build.MOVED_CSV.split(os.sep)), "rb") as f:
                self.assertEqual(f.read(), lf)                      # byte for byte the LF file, sorted, no CR

    def test_a_damaged_row_of_the_record_is_left_out_and_never_stops_the_build(self):
        import tempfile
        from unittest import mock
        raw = (b"item,title,removed\n"
               b"100,Whole row,2026-11-01\n"
               b"101,,2026-11-01\n"                 # no title
               b"abc,Not an item number,2026-11-01\n"
               b"102,Bad date,11/01/2026\n"
               b"103,Cut short")                     # a write that never finished
        with tempfile.TemporaryDirectory() as d:
            self._record_in(d, raw)
            with mock.patch.object(build, "HERE", d):
                self.assertEqual(sorted(build.load_moved()), ["100"])
        with tempfile.TemporaryDirectory() as d:        # no record at all, and a file with another header
            with mock.patch.object(build, "HERE", d):
                self.assertEqual(build.load_moved(), {})
            self._record_in(d, b"a,b\n1,2\n")
            with mock.patch.object(build, "HERE", d):
                self.assertEqual(build.load_moved(), {})

    def test_the_moved_page_names_the_live_listing_and_claims_nothing_about_the_stamp(self):
        # rule 2 (no invented facts): the old and the new listing can be two copies of one issue, so the page says where
        # the title is listed now and nothing about it being the same stamp
        page = build.build_moved({"item": "200", "title": "Scott #1"})
        self.assertIn('<p>Now listed here: <a href="/catalog/item/200.html">Scott #1</a>.</p>', page)
        self.assertNotIn("This stamp", page)


if __name__ == "__main__":
    unittest.main()
