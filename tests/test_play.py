"""The lively parts of the site (2026-12-29): Home's stampede and today's stamp, the Play page and the two files it reads.
These tests rebuild the site first, so they never run on the live working copy (see README)."""
import csv
import datetime
import html
import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import build  # noqa: E402


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def block(text, name):
    return text[text.index(f"<!-- {name}:START"):text.index(f"<!-- {name}:END -->")]


class PlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {k: v for k, v in os.environ.items() if k != "STORE_BUILD_NOW"}
        subprocess.run([sys.executable, os.path.join(ROOT, "build.py")], check=True, capture_output=True, env=env)
        cls.rows, cls.imgs, cls.meta = build.load()
        cls.titles = {r["item"]: r["title"] for r in cls.rows}
        cls.pool = json.loads(read("assets/play.json"))["pool"]
        cls.years = json.loads(read("assets/years.json"))
        cls.home, cls.page, cls.js, cls.css = read("index.html"), read("play.html"), read("assets/play.js"), read("assets/play.css")

    def test_every_card_is_a_live_listing_with_its_own_title_photo_and_story(self):
        stories = build.load_stories()
        self.assertGreaterEqual(len(self.pool), 10)
        for e in self.pool:
            self.assertEqual(self.titles.get(e["i"]), e["t"])
            self.assertTrue(os.path.isfile(os.path.join(ROOT, e["p"])), e["p"])
            self.assertEqual(stories[e["t"]]["headline"], e["h"])
            self.assertEqual(e["s"], build.excerpt(stories[e["t"]]["story"], 320))
            self.assertIsNone(build.PLAY_SOMBER.search(e["t"] + " " + e["h"]), e["t"])

    def test_a_quiz_year_is_stated_once_in_the_title_and_not_in_the_clue(self):
        asked = [e for e in self.pool if e.get("y")]
        self.assertGreaterEqual(len({e["y"] for e in asked}), 10)
        for e in asked:
            self.assertEqual(set(build.ANY_YEAR.findall(e["t"])), {str(e["y"])}, e["t"])
            self.assertNotIn(str(e["y"]), e["h"])

    def test_a_doubtful_year_is_never_asked(self):
        y = lambda t, h="A clue", s=(), d={}: build.play_year(t, h, s, d)
        self.assertEqual(y("Scott #1551 (MNH) 1974 10c Christmas Full Sheet of 50"), 1974)
        self.assertEqual(y("Scott #1551 (MNH) 1974 10c Christmas", s=["1551"], d={"1551": "October 23, 1974"}), 1974)
        self.assertEqual(y("Scott #1551 (MNH) 1974 10c Christmas", s=["1551"], d={"1551": "October 23, 1973"}), 0)   # the list disagrees
        self.assertEqual(y("Scott #147 (MNG) 1870-71 3c Washington"), 0)                    # a span
        self.assertEqual(y("Scott #R42a (Used) 1862 20c Inland Exchange Manuscript 1863"), 0)   # two years
        self.assertEqual(y("Scott #620 (MNG) 1925 Norse-American Lot of 3"), 0)
        self.assertEqual(y("Alamo Sheet 1936 3c"), 0)                                       # the year may be the subject's
        self.assertEqual(y("1974 10c Christmas", h="Back in 74"), 0)                        # the clue gives it away
        self.assertEqual(y("Scott #C10 (Used) 1928 Rate Cover", s=["C10"], d={"C10": "June 18, 1927"}), 1928)   # a cover's own year

    def test_home_stampede_and_todays_stamp(self):
        herd = re.findall(r'<li><a href="catalog/item/(\d+)\.html"><span class="st"><img src="([^"]+)" width="\d+" height="\d+" alt="([^"]+)" loading="lazy">',
                          block(self.home, "STAMPEDE"))
        self.assertEqual(len(herd), build.HERD_COUNT)
        self.assertEqual(len({i for i, _, _ in herd}), len(herd))
        for item, img, alt in herd:
            self.assertEqual(html.unescape(alt), self.titles[item])
            self.assertTrue(os.path.isfile(os.path.join(ROOT, img)))
        self.assertLess(sum(os.path.getsize(os.path.join(ROOT, img)) for _, img, _ in herd), 420 * 1024)
        today = block(self.home, "TODAYS-STAMP")
        item = re.search(r'data-item="(\d+)"', today).group(1)
        self.assertNotIn(item, [i for i, _, _ in herd])
        self.assertIn(html.escape(self.titles[item]), today)
        self.assertEqual(today.count(f'href="catalog/item/{item}.html"'), 2)
        self.assertIn('type="button" hidden>Pull another stamp</button>', today)      # shown by the script that makes it work

    def test_the_deal_changes_by_day_and_only_by_day(self):
        days = [datetime.date(2026, 12, 1) + datetime.timedelta(n) for n in range(20)]
        first = [build.dealt(self.pool, d, "today")[0]["i"] for d in days]
        self.assertEqual(first, [build.dealt(list(reversed(self.pool)), d, "today")[0]["i"] for d in days])
        self.assertGreater(len(set(first)), 15)

    def test_birth_years_say_only_what_the_stamp_list_says(self):
        stamps = {e["k"]: e for e in json.loads(read("assets/us_stamps.json"))["stamps"]}
        self.assertGreater(len(self.years["years"]), 100)
        for y, group in self.years["years"].items():
            for k, name, page, pic, by, src in group:
                e = stamps[k]
                self.assertEqual((e["n"], set(build.ANY_YEAR.findall(e["y"]))), (name, {y}))
                self.assertFalse(page and not os.path.isfile(os.path.join(ROOT, page.lstrip("/"))), page)
                if pic:                                       # a picture is of this stamp alone, and is credited
                    self.assertTrue(by, k)
                    self.assertFalse(e.get("grp") or e.get("sh"), k)
                    self.assertTrue(os.path.isfile(os.path.join(ROOT, pic.lstrip("/"))), pic)
        for key, group in self.years["days"].items():
            for k, name, page, y in group:
                d = datetime.datetime.strptime(stamps[k]["y"].strip(), "%B %d, %Y")
                self.assertEqual((f"{d.month}-{d.day}", d.year), (key, y))

    def test_play_page_is_whole(self):
        self.assertIn(f'<link rel="canonical" href="{build.SITE}/play.html">', self.page)
        self.assertIn(f"<loc>{build.SITE}/play.html</loc>", read("sitemap.xml"))
        self.assertEqual(self.page.count("<h1>"), 1)
        self.assertEqual(self.page.count(build.CF_BEACON.strip()), 1)
        self.assertLess(self.page.index("/assets/play.css"), self.page.index("/assets/modern.css"))
        text = re.sub(r"<script\b.*?</script>", "", self.page, flags=re.S)
        self.assertNotIn("$", text)
        self.assertIsNone(re.search(r"(?i)\b(price[sd]?|deal|bargain|bid|shipping)\b", text))

    def test_the_script_keeps_the_privacy_promise_and_calls_nothing_outside(self):
        # privacy.html: no cookies of our own, no local storage; hard rule 8: no outside code
        for banned in ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "sendBeacon", "XMLHttpRequest", "eval("):
            self.assertNotIn(banned, self.js)
        self.assertEqual(set(re.findall(r"https?://[^'\"\s]+", self.js)), {"https://www.stampedestamps.store/play.html"})
        self.assertEqual(self.js.count("fetch("), 1)
        self.assertIn("fetch('/assets/' + name)", self.js)
        self.assertNotIn("http", self.css)

    def test_motion_can_be_stopped(self):
        self.assertIn("prefers-reduced-motion: reduce", self.js)
        self.assertIn("gallop(!calm);", self.js)              # standing still for a visitor who asked for less motion...
        self.assertIn("Giddyup! Start the stampede", self.js)  # ...until that visitor presses Start
        self.assertIn("Whoa! Stop the stampede", self.js)
        self.assertIn(".stampede.halt .run", self.css)
        self.assertIn(".stampede.live:focus-within .run", self.css)


if __name__ == "__main__":
    unittest.main()
