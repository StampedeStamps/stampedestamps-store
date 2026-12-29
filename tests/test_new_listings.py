"""tools/new_listings.py, on a throwaway copy of the build and its data."""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TITLE = "Zzz Test Cover New Listing"
GOOD = {"title": TITLE, "headline": "A Test", "story": "The post office opened in 1901.",
        "sources": ["https://en.wikipedia.org/wiki/Post_office"], "about": [["Country", "United States"]],
        "about_sources": ["https://www.usps.com/"]}


class NewListings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for d in ("data", "tools", "images/catalog"):
            os.makedirs(os.path.join(self.tmp, d))
        for rel in (("build.py",), ("tools", "new_listings.py")):
            with open(os.path.join(ROOT, *rel), "rb") as src, open(os.path.join(self.tmp, *rel), "wb") as dst:
                dst.write(src.read())
        for name, text in {
            "listings.csv": "item,title,category,condition,format,ebay_url,ends\n"
                            f"111,{TITLE},Covers,,AUCTION,https://www.ebay.com/itm/111,\n",
            "catalog_images.csv": "item,image\n",
            "feed_meta.json": "{}",
            "ebay_photos.csv": "item,image\n",
            "stories.csv": "title,headline,story,sources\n",
            "about.csv": "title,rows,sources,catalog\n",
        }.items():
            with open(os.path.join(self.tmp, "data", name), "w", newline="\n") as f:
                f.write(text)

    def run_tool(self, *args, draft=None):
        if draft is not None:
            path = os.path.join(self.tmp, "drafts.json")
            with open(path, "w") as f:
                json.dump([draft], f)
            args += (path,)
        return subprocess.run([sys.executable, os.path.join(self.tmp, "tools", "new_listings.py"), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def read(self, name):
        with open(os.path.join(self.tmp, "data", name), "rb") as f:
            return f.read()

    def test_find_then_apply_leaves_only_the_photo_missing(self):
        self.assertEqual(json.loads(self.run_tool("find").stdout)[0]["need"], ["story", "about", "photo"])
        self.assertEqual(self.run_tool("apply", draft=GOOD).returncode, 0)
        self.assertEqual(json.loads(self.run_tool("find").stdout)[0]["need"], ["photo"])
        self.assertNotIn(b"\r\n", self.read("stories.csv"))

    def test_find_proves_itself_and_dates_its_data(self):
        def meta(day):
            with open(os.path.join(self.tmp, "data", "feed_meta.json"), "w") as f:
                json.dump({"as_of": day.isoformat()}, f)
        today = datetime.date.today()
        meta(today)
        done = self.run_tool("find")
        self.assertEqual(done.returncode, 0)
        self.assertIn("SELF-TEST PASS: with every story hidden, 1 of 1", done.stderr)
        self.assertNotIn("INPUT STALE", done.stderr)
        meta(today - datetime.timedelta(days=3))
        self.assertIn("INPUT STALE", self.run_tool("find").stderr)

    def test_find_fails_on_an_empty_listings_file(self):
        with open(os.path.join(self.tmp, "data", "listings.csv"), "w", newline="\n") as f:
            f.write("item,title,category,condition,format,ebay_url,ends\n")
        done = self.run_tool("find")
        self.assertEqual(json.loads(done.stdout), [])
        self.assertEqual(done.returncode, 1)
        self.assertIn("SELF-TEST FAIL", done.stderr)

    def test_find_fails_when_the_check_is_broken(self):
        with open(os.path.join(self.tmp, "build.py"), "a", newline="\n") as f:
            f.write("\n\ndef story_box(title, stories):\n    return 'always there'\n")
        done = self.run_tool("find")
        self.assertEqual(done.returncode, 1)
        self.assertIn("SELF-TEST FAIL", done.stderr)

    def test_bad_drafts_write_nothing(self):
        before = self.read("stories.csv"), self.read("about.csv")
        for change in ({"story": "A rare one."}, {"story": "It cost $5."}, {"headline": "Great value"},
                       {"sources": ["https://www.mysticstamp.com/x"]}, {"sources": ["https://www.ebay.com/itm/1"]},
                       {"sources": ["https://evilwikipedia.org/x"]}, {"sources": []},
                       {"title": TITLE.lower()}, {"about": [["Face value", "3 cents"]]}):
            with self.subTest(change=change):
                self.assertEqual(self.run_tool("apply", draft={**GOOD, **change}).returncode, 1)
                self.assertEqual((self.read("stories.csv"), self.read("about.csv")), before)

    def test_photo_only_from_ebay_photo_server(self):
        done = self.run_tool("photo", "111", "https://example.com/a.jpg")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.read("ebay_photos.csv"), b"item,image\n")


if __name__ == "__main__":
    unittest.main()
