"""Checks for the five additions of 2026-12-22 (Douglas: "build all five suggestions"): the phone store strip, the
enlargeable item photo, the topic guides, listings joined to issue pages through their own fact lists, and the Home
banner's motion. Run with the rest: python -m unittest discover -s tests (test_build builds the site first)."""
import csv, html, json, os, re, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import build  # noqa: E402

STORE = "https://www.ebay.com/str/stampedeusa"


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class FiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(os.path.join(ROOT, build.GUIDE_DIR)):   # run alone, before any build
            env = {k: v for k, v in os.environ.items() if k != "STORE_BUILD_NOW"}
            subprocess.run([sys.executable, os.path.join(ROOT, "build.py")], check=True, capture_output=True, env=env)
        cls.rows, cls.imgs, cls.meta = build.load()
        cls.about = build.load_about()
        cls.issues = build.about_titles(build.load_issues(), cls.about, cls.rows)
        cls.stories = build.load_stories()
        cls.css = read("assets/modern.css")

    # ---- 2. the eBay store on the phone's first screen
    def test_home_has_one_store_strip_above_the_search_and_only_phones_show_it(self):
        home = read("index.html")
        strips = re.findall(r'<a class="storestrip" href="([^"]+)" target="([^"]+)">', home)
        self.assertEqual(strips, [(STORE, "stampede_ebay")])
        self.assertLess(home.index('class="storestrip"'), home.index('<form class="find"'))
        self.assertIn("Shop our eBay store", home[home.index('class="storestrip"'):home.index('<form class="find"')])
        self.assertRegex(self.css, r"\.storestrip \{ display: none; \}")
        self.assertRegex(self.css, r"@media \(max-width: 43\.99rem\) \{\s*\.storestrip \{ display: flex;")

    # ---- 3. the item photo opens large
    def test_a_photographed_item_offers_its_own_photo_enlarged_and_others_offer_nothing(self):
        seen = 0
        for r in self.rows:
            text = read(f"catalog/item/{r['item']}.html")
            links = re.findall(r'<a class="zoom" href="/([^"]+)">Enlarge photo</a>', text)
            if r["item"] not in self.imgs:
                self.assertEqual(links, [], r["item"])
                self.assertNotIn("lightbox", text, r["item"])
                continue
            seen += 1
            self.assertEqual(links, [self.imgs[r["item"]]], r["item"])
            self.assertTrue(os.path.isfile(os.path.join(ROOT, *links[0].split("/"))), r["item"])
            # the same file the page already shows: nothing new is downloaded until the visitor asks
            self.assertIn(f'<span class="ph"><img src="/{links[0]}"', text, r["item"])
            self.assertEqual(text.count("d.className = 'lightbox'"), 1, r["item"])
        self.assertGreater(seen, 0)
        for cls_ in ("a.zoom", "dialog.lightbox", ".lb-close"):
            self.assertIn(cls_, self.css)

    # ---- 4. the topic guides
    def guides(self):
        d = os.path.join(ROOT, build.GUIDE_DIR)
        return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".html") and f != "index.html")

    def test_every_guide_is_listed_linked_and_says_only_what_the_site_holds(self):
        slugs = self.guides()
        self.assertGreaterEqual(len(slugs), 4)
        self.assertLessEqual(set(slugs), {g[0] for g in build.GUIDES})
        sitemap, index, research = read("sitemap.xml"), read(f"{build.GUIDE_DIR}/index.html"), read("research.html")
        self.assertIn(f"<loc>{build.SITE}/{build.GUIDE_DIR}/</loc>", sitemap)
        live = {r["item"]: r for r in self.rows}
        heads = {html.escape(s["headline"]) for s in self.stories.values()}
        facts = self.issues[0]
        titles = sorted({html.escape(t, quote=True) for r in self.rows for t in (r["title"], r["title"].lower())},
                        key=len, reverse=True)
        for s in slugs:
            url = f"/{build.GUIDE_DIR}/{s}.html"
            text = read(url[1:])
            self.assertIn(f"<loc>{build.SITE}{url}</loc>", sitemap, s)
            self.assertIn(f'<link rel="canonical" href="{build.SITE}{url}">', text, s)
            self.assertIn(f'href="{url}"', index, s)
            self.assertIn(f'href="{url}"', research, s)
            bare = re.sub(r"<script.*?</script>", "", text, flags=re.S)
            for t in titles:                                 # a listing title may carry a face value; nothing else may
                bare = bare.replace(t, "")
            self.assertNotIn("$", bare, s)
            self.assertEqual(text.count("<h1>"), 1, s)
            self.assertEqual(len(re.findall(r'<link rel="stylesheet" href="[^"]*modern\.css[^"]*">', text)), 1, s)
            self.assertEqual(text.count("data-cf-beacon="), 1, s)
            for item in re.findall(r'href="/catalog/item/(\d+)\.html', text):
                self.assertIn(item, live, f"{s}: {item} is not on the shelf")
            for key in re.findall(r'href="/catalog/issue/scott-(\w+)\.html"', text):
                self.assertIn(key.upper(), facts, f"{s}: {key}")
                self.assertTrue(os.path.isfile(os.path.join(ROOT, "catalog", build.ISSUE_DIR, f"scott-{key}.html")), key)
            for h3 in re.findall(r"<li><h3>(.*?)</h3>", text):
                self.assertIn(h3, heads, f"{s}: a story headline that is not in data/stories.csv")
            for href in re.findall(r'href="(/[^"#?]+)', text):       # every link on our own site leads somewhere
                target = href[1:] + ("index.html" if href.endswith("/") else "")
                self.assertTrue(os.path.isfile(os.path.join(ROOT, *target.split("/"))), f"{s}: {href}")

    def test_a_guide_gathers_the_right_things_and_an_empty_topic_gets_no_page(self):
        rows = [{"item": "300", "title": "Air Mail cover", "category": "Covers"},
                {"item": "200", "title": "Scott #C10 Lindbergh", "category": "Air Mail"},
                {"item": "100", "title": "Scott #230 Columbian", "category": "1847-1900"}]
        facts = {"C10": {"issue": "Air Post stamp", "issued": "June 18, 1927", "face": "10¢"},
                 "230": {"issue": "Columbian Exposition Issue", "issued": "1893", "face": "1¢"},
                 "R5C": {"issue": "First Issue", "issued": "1862-71", "face": "2¢"}}
        issues = (facts, {"Scott #C10 Lindbergh": ["C10"], "Scott #230 Columbian": ["230"]})
        stories = {"Air Mail cover": {"headline": "H", "story": "S " * 200, "sources": "https://x"}}
        keys, shelf = build.issue_keys(facts), build.issue_shelf(rows, issues)
        by = {g[0]: build.guide_parts(g, rows, issues, stories, keys, shelf) for g in build.GUIDES}
        mine, nums, told = by["airmail"]
        self.assertEqual([r["item"] for r in mine], ["300", "200"])            # newest first
        self.assertEqual(nums, ["C10"])
        self.assertEqual([s["headline"] for _, s in told], ["H"])
        self.assertEqual(by["columbian-exposition"][1], ["230"])
        self.assertEqual(by["revenue-stamps"], ([], ["R5C"], []))             # checked issues alone still make a page
        self.assertFalse(any(by["first-flight-covers"]))                       # nothing to show: main() writes no page
        self.assertLessEqual(len(build.excerpt("S " * 200)), 240)
        self.assertTrue(build.excerpt("S " * 200).endswith(" ..."))
        self.assertEqual(build.excerpt("short"), "short")

    # ---- 1. listings join issue pages through their own checked fact list
    def test_a_us_listing_joins_the_issue_pages_its_fact_list_names_and_no_other(self):
        facts = {"R26C": {"issue": "First Issue"}, "647": {"issue": "Hawaii"}, "10": {"issue": "X"}}
        rows = [{"title": t, "category": c} for t, c in (("lot", "Revenues"), ("mapped", "Revenues"), ("french", "France & Colonies"),
                                                         ("abroad", "Covers"), ("plain", "Covers"))]
        box = lambda *labels: {"rows": json.dumps([[x, "v"] for x in labels])}
        about = {"lot": box("Scott #R26c", "Scott #999", "Scott #647", "Scott #R26c", "Issued"),
                 "mapped": box("Scott #647"), "french": box("Scott #10"),
                 "abroad": {"rows": json.dumps([["Scott #10", "v"], ["Country", "Canada"]])},
                 "plain": box("Issue", "Dated"), "sold": box("Scott #647")}
        got = build.about_titles((facts, {"mapped": ["10"]}), about, rows)
        self.assertIs(got[0], facts)
        self.assertEqual(got[1], {"mapped": ["10"], "lot": ["R26C", "647"]})

    def test_a_listings_own_fact_list_leads_and_links_to_its_issue_pages(self):
        facts, titles = self.issues
        linked = boxed = 0
        for r in self.rows:
            text = read(f"catalog/item/{r['item']}.html")
            a = self.about.get(r["title"])
            has_about = bool(a and json.loads(a["rows"] or "[]"))
            mapped = titles.get(r["title"]) or []
            ok = bool(mapped) and all(s in facts for s in mapped)
            self.assertEqual('<section class="about-issue"' in text, has_about, r["item"])
            self.assertEqual('<section class="issue"' in text, ok and not has_about, r["item"])
            if has_about and ok:
                linked += 1
                sec = text[text.index('<section class="about-issue"'):]
                sec = sec[:sec.index("</section>")]
                for s in mapped:
                    self.assertIn(f'href="{build.issue_url(s)}"', sec, f"{r['item']} {s}")
                    self.assertIn(html.escape(r["title"]), read(build.issue_url(s)[1:]), f"{s} does not show {r['item']}")
            boxed += has_about
        self.assertGreater(linked, 0)
        self.assertGreater(boxed, linked)       # a foreign stamp or an unnumbered cover keeps its box with no link

    def test_the_2026_12_22_catalog_rows_are_in_and_the_doubtful_ones_are_not(self):
        facts = build.load_issues()[0]
        for k in ("C20", "R152", "R155A", "J85A", "1365", "RD104", "RV42"):
            self.assertIn(k, facts)
        self.assertEqual(build.scott_text("R155A"), "R155A")      # the catalog's own capital: a major number
        self.assertEqual(build.scott_text("J85A"), "J85a")
        # left out on purpose: our pane is 2002a, not the catalog's 2002A; the lot's "RB1b" disagrees with the catalog
        for k in ("2002A", "RB1B"):
            self.assertNotIn(k, facts)
        with open(os.path.join(ROOT, "data", "issue_facts.csv"), encoding="utf-8", newline="") as f:
            keys = [r["scott"] for r in csv.DictReader(f)]
        self.assertEqual(len(keys), len(set(keys)))

    # ---- 5. the Home banner's motion
    def test_banner_motion_is_small_optional_and_never_the_picture_the_page_loads_with(self):
        home = read("index.html")
        clip = os.path.join(ROOT, "images", "motion", "storefront-motion.mp4")
        self.assertTrue(os.path.isfile(clip))
        self.assertLess(os.path.getsize(clip), 1_200_000)
        with open(clip, "rb") as f:
            self.assertEqual(f.read(12)[4:8], b"ftyp")
        self.assertNotIn("<video", home)                    # the still is the banner; the clip is added after load
        self.assertNotIn("autoplay", home.lower())
        self.assertEqual(home.count("images/motion/storefront-motion.mp4"), 1)
        script = home[home.index("storefront-motion.mp4") - 2500:home.index("storefront-motion.mp4") + 300]
        for needed in ("(prefers-reduced-motion: reduce)", "(min-width: 44rem)", "saveData", "Pause motion", "Play motion",
                       "v.muted = true", "addEventListener('load'",
                       "'pointermove', 'pointerdown', 'keydown', 'scroll', 'touchstart'"):
            self.assertIn(needed, script)
        self.assertIn('fetchpriority="high"', home[home.index('class="shot banner-photo"'):home.index("</div>", home.index('class="shot banner-photo"'))])
        self.assertIn(".banner .motion-toggle", self.css)


if __name__ == "__main__":
    unittest.main()
