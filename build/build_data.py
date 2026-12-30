"""Build docs/data from HDB open data on data.gov.sg. Run: python3 build/build_data.py [--months 24]"""
import argparse, collections, csv, io, json, math, os, pathlib, re, shutil, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESALE = "d_8b84c4ee58e3cfc0ece0d773c8ca6abc"
BUILDINGS = "d_16b157c52ed637edd6ba1232e026258d"
PROPERTY = "d_17f5382f26140b1fdae0ba2ef6239d2f"
CARPARKS = "d_23f946fa557947f93a8043bbef41dd09"
CELL = 100  # cells per degree: each about 1.1 km

def get(url, tries=6):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "estate-prices/1.0"}), timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or n == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if n == tries - 1:
                raise
        time.sleep(5 * (n + 1))

def download(dataset):
    api = f"https://api-open.data.gov.sg/v1/public/api/datasets/{dataset}/poll-download"
    for _ in range(20):
        data = json.loads(get(api)).get("data") or {}
        if data.get("url"):
            return get(data["url"]).decode("utf-8-sig")
        time.sleep(3)
    raise SystemExit("data.gov.sg did not provide a download")

ABBR = {"AVE":"AVENUE","ST":"STREET","RD":"ROAD","DR":"DRIVE","CRES":"CRESCENT","CL":"CLOSE","PL":"PLACE",
        "TER":"TERRACE","CTRL":"CENTRAL","NTH":"NORTH","STH":"SOUTH","BT":"BUKIT","JLN":"JALAN","LOR":"LORONG",
        "KG":"KAMPONG","TG":"TANJONG","UPP":"UPPER","GDNS":"GARDENS","HTS":"HEIGHTS","PK":"PARK","C'WEALTH":"COMMONWEALTH",
        "CTR":"CENTRE","MKT":"MARKET"}
def full(street):
    if street.startswith("ST. "):
        return "SAINT " + full(street[4:])
    return " ".join(ABBR.get(w, w) for w in street.split())
def norm(s):
    return full(s.upper().replace("ST. ", "SAINT ")).replace("'", "").replace(".", "")

def centre(g):
    ring = (g["coordinates"] if g["type"] == "Polygon" else max(g["coordinates"], key=lambda p: len(p[0])))[0]
    lng, lat = [p[0] for p in ring], [p[1] for p in ring]
    return [round((min(lat) + max(lat)) / 2, 6), round((min(lng) + max(lng)) / 2, 6)]

def locate(buildings, properties):
    """{"block|street": [lat, lng]}. The outlines carry a street code but no name, so pair each code
    with the street whose set of block numbers it matches; ties go to the more similar name."""
    codes, streets = collections.defaultdict(dict), collections.defaultdict(set)
    for f in buildings["features"]:
        p = f["properties"]
        codes[p["ST_COD"]][p["BLK_NO"].strip().upper()] = centre(f["geometry"])
    for r in properties:
        streets[r["street"]].add(r["blk_no"].upper())
    pairs = []
    for s, a in streets.items():
        for k, c in codes.items():
            same = len(a & set(c))
            if same and same / len(a | set(c)) >= 0.5:
                pairs.append((same / len(a | set(c)), len(os.path.commonprefix([s.replace(" ", ""), k])), s, k))
    out, seen = {}, set()
    for _, _, s, k in sorted(pairs, reverse=True):
        if s not in seen and k not in seen:
            seen |= {s, k}
            out.update({f"{b}|{s}": c for b, c in codes[k].items()})
    return out

def check(coords, carparks):
    """Independent check: a car park named after a block should be close to it."""
    names, near, far = {norm(k.split("|")[1]): k.split("|")[1] for k in coords}, 0, []
    for r in carparks:
        m = re.match(r"(?:BLK|BLOCK)S? (\d+[A-Z]?)\S* (.+)", r["address"])
        c = m and coords.get(f"{m[1]}|{names.get(norm(m[2].strip()))}")
        if not c or not r["x_coord"]:
            continue
        x = 28001.642 + (c[1] - 103.8333333) * 111319.49 * math.cos(math.radians(c[0]))  # approximate SVY21
        y = 38744.572 + (c[0] - 1.3666667) * 110574.3
        d = math.hypot(x - float(r["x_coord"]), y - float(r["y_coord"]))
        if d <= 300: near += 1
        else: far.append(f"{r['address']} ({d:.0f} m)")
    print(f"car park check: {near} within 300 m, {len(far)} further", far[:12])
    if len(far) > 0.05 * (near + len(far)):
        raise SystemExit("Too many blocks look misplaced; nothing written")

def write(rows, coords, months, out):
    latest = max(r["month"] for r in rows)
    y, m = map(int, latest.split("-")); k = y * 12 + m - months
    first = f"{k // 12}-{k % 12 + 1:02d}"
    blocks = collections.defaultdict(list)
    for r in rows:
        if r["month"] >= first:
            blocks[r["block"], r["street_name"]].append(r)
    cells, index, missing = collections.defaultdict(list), [], []
    for (b, s), rs in sorted(blocks.items()):
        c = coords.get(f"{b}|{s}")
        if not c:
            missing.append(f"{b} {s}"); continue
        rs.sort(key=lambda r: r["month"], reverse=True)
        tx = [[r["month"], r["flat_type"], r["storey_range"], float(r["floor_area_sqm"]), round(float(r["resale_price"])),
               r["remaining_lease"]] for r in rs]
        cells[f"{math.floor(c[0] * CELL)}_{math.floor(c[1] * CELL)}"].append([b, s, *c, tx])
        index.append([b, s, *c])
    shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True)
    dump = lambda name, x: (out / name).write_text(json.dumps(x, separators=(",", ":")))
    for name, v in cells.items():
        dump(f"{name}.json", v)
    dump("index.json", index)
    dump("meta.json", {"first": first, "latest": latest, "cells": sorted(cells), "missing": len(missing),
                       "sales": sum(len(b[4]) for v in cells.values() for b in v)})
    (ROOT / "build/missing.txt").write_text("\n".join(missing))
    print(f"{first} to {latest}: {len(index)} blocks written, {len(missing)} without a location")
    return first

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--months", type=int, default=24); a = a.parse_args()
    with ThreadPoolExecutor(4) as ex:
        resale, buildings, prop, car = ex.map(download, (RESALE, BUILDINGS, PROPERTY, CARPARKS))
    table = lambda t: list(csv.DictReader(io.StringIO(t)))
    coords = locate(json.loads(buildings), table(prop))
    check(coords, table(car))
    write(table(resale), coords, a.months, ROOT / "docs/data")
