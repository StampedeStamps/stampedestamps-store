"""Guards for the US stamp list (research page). Each one names a fault that reached the live page on 2026-12-29."""
import csv
import hashlib
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PICS = os.path.join(ROOT, "images", "us")


def read(name):
    with open(os.path.join(ROOT, *name.split("/")), encoding="utf-8") as fh:
        return fh.read()


def sha1(path):
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()


class UsPictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stamps = json.loads(read("assets/us_stamps.json"))["stamps"]
        cls.files = set(os.listdir(PICS))

    def refs(self):
        return [s for s in self.stamps if s.get("p", "").startswith("/images/us/")]

    def test_picture_address_is_spelled_as_the_file_is(self):
        # six pictures were 404 live: 1379A.jpg asked for, 1379a.jpg on disk. os.path.exists cannot see this on Windows.
        self.assertEqual([s["p"] for s in self.refs() if s["p"].rsplit("/", 1)[1] not in self.files], [])

    def test_a_picture_shared_by_several_numbers_says_so(self):
        same = {}
        for s in self.refs():
            if not s.get("like"):           # a borrowed design picture says so itself, below
                same.setdefault(sha1(os.path.join(PICS, s["p"].rsplit("/", 1)[1])), []).append(s)
        self.assertEqual([s["k"] for g in same.values() if len(g) > 1 for s in g if not s.get("sh")], [])

    def test_a_borrowed_design_picture_says_whose_and_how_it_differs(self):
        page = {s["k"]: s for s in self.stamps}
        borrowed = [s for s in self.stamps if s.get("like")]
        self.assertEqual([s["k"] for s in borrowed if not s.get("diff") or page[s["like"]].get("like")
                          or page[s["like"]].get("p") != s["p"]], [])

    def test_every_picture_has_been_looked_at(self):
        # a gum side, a condition report, a booklet cover and the 1936 Army stamp (as Scott #1936) were published unseen.
        # A new or changed picture goes into data/us_reviewed.csv only after someone has looked at it.
        with open(os.path.join(ROOT, "data", "us_reviewed.csv"), encoding="utf-8", newline="") as fh:
            seen = {r["file"]: r["sha1"] for r in csv.DictReader(fh)}
        self.assertEqual(sorted(f for f in self.files if seen.get(f) != sha1(os.path.join(PICS, f))), [])

    def test_a_listing_photo_used_for_several_numbers_is_called_a_group(self):
        seen = {}
        for s in self.stamps:
            if s.get("own"):
                seen.setdefault(s["p"], []).append(s)
        self.assertEqual([s["k"] for g in seen.values() if len(g) > 1 for s in g if not s.get("grp")], [])

    def test_the_names_file_holds_names_not_prices(self):
        with open(os.path.join(ROOT, "data", "us_names.csv"), encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), len({r["scott"] for r in rows}))
        self.assertEqual([r["scott"] for r in rows if not r["name"] or re.search(r"\$?\d+\.\d\d$", r["name"])], [])

    def test_every_pictured_number_has_a_name(self):
        # 136 cards read "Scott #2513" twice and held nothing to research
        self.assertEqual([s["k"] for s in self.refs() if not s["n"]], [])

    def test_every_picture_is_credited(self):
        self.assertEqual([s["k"] for s in self.refs() if not s.get("by")], [])

    def test_shared_art_is_on_the_page_and_credited(self):
        with open(os.path.join(ROOT, "data", "us_art.csv"), encoding="utf-8", newline="") as fh:
            art = {r["scott"].lower(): r for r in csv.DictReader(fh)}
        page = {s["k"].lower(): s for s in self.stamps}
        self.assertEqual([k for k, r in art.items() if page.get(k, {}).get("p") != "/images/us/" + r["file"]
                          or page[k].get("by") != r["credit"]], [])

    def test_every_data_row_is_on_the_page(self):
        # rows written 1379a were silently dropped: the number pattern takes an upper-case suffix only
        listed = {s["k"].lower() for s in self.stamps}
        lost = []
        for name in ("us_stamps.csv", "us_more.csv", "us_names.csv"):
            with open(os.path.join(ROOT, "data", name), encoding="utf-8", newline="") as fh:
                lost += [r["scott"] for r in csv.DictReader(fh) if r["scott"].lower() not in listed]
        self.assertEqual(lost, [])

    def test_no_possession_listing_under_a_us_number(self):
        with open(os.path.join(ROOT, "data", "listings.csv"), encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.reader(fh))
        abroad = {r[0] for r in rows if "Possessions" in r}
        self.assertEqual([s["k"] for s in self.stamps for i, _ in s.get("s", []) if i in abroad], [])

    def test_usps_links_are_labelled_usps(self):
        # the pattern sat in a raw string with a doubled backslash, so it never matched
        found = re.search(r"/(\(usps[^\n]*?)/\.test\(r\.m\) \? 'USPS page'", read("research.html"))
        self.assertTrue(found)
        pattern = re.compile(found.group(1).replace("\\/", "/"))
        links = [s["m"] for s in self.stamps if "Postal Service" in s.get("by", "") and s.get("m")]
        self.assertTrue(links)
        self.assertEqual([u for u in links if not pattern.search(u)], [])

    def test_the_page_does_not_claim_every_stamp(self):
        self.assertNotIn("'Every US stamp here'", read("research.html"))


if __name__ == "__main__":
    unittest.main()
