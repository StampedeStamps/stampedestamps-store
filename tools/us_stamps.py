"""data/us_stamps.csv: one row per US Scott number the National Postal Museum pictures under CC0.

Source: Smithsonian Open Access (public, no key). Run by hand, rarely:  python tools/us_stamps.py
The daily build only reads the CSV, so it never depends on the Smithsonian being up."""
import csv, json, os, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://smithsonian-open-access.s3-us-west-2.amazonaws.com/metadata/edan/npm/"
SITE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(SITE_DIR, "data", "us_stamps.csv")
PICS = os.path.join(SITE_DIR, "images", "us")
NUM = re.compile(r"Scott Catalog(?:ue)? (?:USA|US) ([A-Z]{0,4}[1-9]\d{0,3}[A-Za-z]?)\b")
# things that are not the issued stamp itself, never used as its picture
NOT_STAMP = re.compile(r"\b(cover|proof|essay|die|artwork|drawing|model|photograph|card|envelope|forger\w*|"
                       r"counterfeit|fake|sketch(es)?|certificate|document|letter|magazine|plate(?! block| number))\b", re.I)
MULTIPLE = re.compile(r"\b(block|pair|strip|sheet|pane|booklet|multiple)\b", re.I)


def shard(n):
    with urllib.request.urlopen(f"{BASE}{n:02x}.txt", timeout=120) as r:
        return r.read().decode("utf-8").splitlines()


def candidate(line):
    d = json.loads(line)
    c = d.get("content", {})
    free, dn = c.get("freetext", {}), c.get("descriptiveNonRepeating", {})
    keys = {m.group(1).upper() for x in free.get("title", []) for m in [NUM.search(x.get("content", ""))] if m}
    if len(keys) != 1:                                   # none, or a mixed lot
        return None
    kind = tuple(c.get("indexedStructured", {}).get("object_type", []))
    if kind not in (("Postage stamps",), ("Tax stamps",), ()):      # covers, stationery, booklets of the museum's own
        return None
    if not kind and not re.search(r"\b(stamp|single|block|pair|strip)\b", d.get("title") or "", re.I):
        return None
    media = [m for m in dn.get("online_media", {}).get("media", [])
             if m.get("type") == "Images" and m.get("usage", {}).get("access") == "CC0" and m.get("idsId")]
    title = " ".join((d.get("title") or "").split())
    if not media or not title or NOT_STAMP.search(title):
        return None
    note = next((x.get("content", "") for x in free.get("notes", []) if x.get("label") == "Description"), "")
    year = next((x.get("content", "") for x in free.get("date", [])), "")
    m = media[0]
    rank = (title.lower() != "revenue stamp", "single" in title.lower(), not MULTIPLE.search(title), (m.get("width") or 0) * (m.get("height") or 0),
            m["idsId"])
    return keys.pop(), rank, {"name": title, "year": year, "note": " ".join(note.split()), "image": m["idsId"],
                              "url": dn.get("record_link", "")}


def picture(row):
    """images/us/<number>.jpg, 500 px on the long side, kept on our own site so a visitor's browser asks nobody else."""
    path = os.path.join(PICS, row["scott"] + ".jpg")
    if os.path.exists(path):
        return
    url = f"https://ids.si.edu/ids/deliveryService?id={row['image']}&max=500"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                data = r.read()
            if data[:2] == b"\xff\xd8":
                with open(path, "wb") as f:
                    f.write(data)
                return
        except OSError:
            pass
        time.sleep(2 * attempt + 1)
    print("no picture:", row["scott"])


def main():
    best = {}
    with ThreadPoolExecutor(16) as pool:
        for lines in pool.map(shard, range(256)):
            for line in lines:
                got = candidate(line) if "Scott Catalog" in line else None
                if got and (got[0] not in best or got[1] > best[got[0]][0]):
                    best[got[0]] = got[1:]
    if len(best) < 800:
        sys.exit(f"STOP: only {len(best)} numbers found; {OUT} left as it was")

    def order(k):
        p, n, s = re.fullmatch(r"([A-Z]*)(\d+)([A-Z]?)", k).groups()
        return p != "", p, int(n), s
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["scott", "name", "year", "note", "image", "url"], lineterminator="\n")
        w.writeheader()
        for k in sorted(best, key=order):
            w.writerow({"scott": k, **best[k][1]})
    os.makedirs(PICS, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(picture, [{"scott": k, **best[k][1]} for k in best]))
    print(f"DONE: {len(best)} numbers -> {OUT}")


if __name__ == "__main__":
    main()
