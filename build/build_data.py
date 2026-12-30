"""Build docs/data: private home sales in Kuala Lumpur and Singapore, with map positions.

  pip install pyarrow
  python3 build/build_data.py [--months 36]

Kuala Lumpur: NAPIC/JPPH Open Sales Data. Singapore: URA Data Service, private homes only, which needs a
free access key: set URA_ACCESS_KEY, or save it as a network secret for eservice.ura.gov.sg and set
URA_ACCESS_KEY=proxy. Without a key Singapore is left out.
Positions: Overture Maps (OpenStreetMap) and klpriceskyline. A place that cannot be matched with
confidence is left out and listed in build/missing.txt.
"""
import argparse, collections, csv, difflib, io, json, math, os, pathlib, re, shutil, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "build/cache"
OUT = ROOT / "docs/data"
OVERTURE = "2026-12-16.0"
NAPIC = "https://public.tableau.com/views/NewPublishOpenDataMei2024/OpenTransactionData.csv?:showVizHome=no&State=WP%20Kuala%20Lumpur&Sector="
SITES = "https://raw.githubusercontent.com/likrentai/klpriceskyline/main/docs/data/sites.json"
URA = "https://eservice.ura.gov.sg/uraDataService/"
BOX = {"kl": (101.60, 3.02, 101.77, 3.26), "sg": (103.60, 1.20, 104.05, 1.48)}
CELL = 100  # cells per degree: each about 1.1 km
MONTH = {m: i for i, m in enumerate("January February March April May June July August September October November December".split(), 1)}

def get(url, headers={}, tries=5):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "estate-prices/1.0", **headers}), timeout=120) as r:
                return r.read().decode("utf-8-sig")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or n == tries - 1: raise
        except (urllib.error.URLError, TimeoutError):
            if n == tries - 1: raise
        time.sleep(4 * (n + 1))

def overture(city, theme, kind):
    """Named features as [names, class, x0, x1, y0, y1]; cached, since a release never changes."""
    f = CACHE / f"{OVERTURE}-{city}-{kind}.json"
    if f.exists(): return json.loads(f.read_text())
    import pyarrow.compute as pc, pyarrow.dataset as ds, pyarrow.fs as fs
    ca = os.environ.get("SSL_CERT_FILE")
    s3 = fs.S3FileSystem(anonymous=True, region="us-west-2", proxy_options=os.environ.get("HTTPS_PROXY"), **({"tls_ca_file_path": ca} if ca else {}))
    x0, y0, x1, y1 = BOX[city]; F = pc.field
    cols = {"name": F("names", "primary"), "common": F("names", "common"), "class": F("basic_category" if kind == "place" else "class"), **{k: F("bbox", k) for k in ("xmin", "xmax", "ymin", "ymax")}}
    where = (F("bbox", "xmin") >= x0) & (F("bbox", "xmin") <= x1) & (F("bbox", "ymin") >= y0) & (F("bbox", "ymin") <= y1) & F("names", "primary").is_valid()
    t = ds.dataset(f"overturemaps-us-west-2/release/{OVERTURE}/theme={theme}/type={kind}", filesystem=s3, format="parquet").to_table(filter=where, columns=cols)
    rows = [[sorted({r["name"], *(v for _, v in r["common"] or [])}), r["class"], *(round(r[k], 6) for k in ("xmin", "xmax", "ymin", "ymax"))] for r in t.to_pylist()]
    CACHE.mkdir(exist_ok=True); f.write_text(json.dumps(rows, ensure_ascii=False))
    return rows

def metres(a, b):
    r = math.pi / 180
    return math.hypot((b[1] - a[1]) * r * math.cos((a[0] + b[0]) / 2 * r), (b[0] - a[0]) * r) * 6371000

def clusters(points, gap):
    """Group points that chain together with steps shorter than gap metres."""
    left, out = list(points), []
    while left:
        group, todo = [], [left.pop()]
        while todo:
            p = todo.pop(); group.append(p)
            near = [q for q in left if metres(p, q) < gap]
            left = [q for q in left if metres(p, q) >= gap]; todo += near
        out.append(group)
    return out

def mean(ps): return [round(sum(p[0] for p in ps) / len(ps), 6), round(sum(p[1] for p in ps) / len(ps), 6)]

def thin(points, gap=60):
    """Points along a road, no closer than gap metres, so the app can measure to the nearest part of it."""
    out = []
    for p in sorted(points):
        if all(metres(p, q) >= gap for q in out): out.append([round(p[0], 5), round(p[1], 5)])
    return out

SHORT = {"TMN": "TAMAN", "BKT": "BUKIT", "BT": "BUKIT", "JLN": "JALAN", "LRG": "LORONG", "LOR": "LORONG", "KG": "KAMPUNG", "KAMPONG": "KAMPUNG", "SG": "SUNGAI",
         "BDR": "BANDAR", "PSRN": "PERSIARAN", "LEB": "LEBUH", "LEBOH": "LEBUH", "ST": "STREET", "AVE": "AVENUE", "RD": "ROAD", "DR": "DRIVE", "MOHD": "MOHAMED", "DATO": "DATUK", "SERI": "SRI"}
def words(s):
    s = re.sub(r"[^A-Z0-9 ]", " ", re.sub(r"['’.]", "", str(s).upper()))
    return " ".join(SHORT.get(w, w) for w in s.split())

# The rules for comparing scheme names, and kl_names.json, follow klpriceskyline (MIT, see LICENSE-klpriceskyline.txt).
GENERIC = re.compile(r"\b(THE|RESIDENSI|RESIDEN|RESIDENCES?|RESIDENCY|CONDOMINIUMS?|KONDOMINIUM|CONDO|KONDO|APARTMENTS?|APARTMEN|APT|PANGSAPURI|SERVIS|SERVICED?|SUITES?|KLCC|KUALA LUMPUR|KL|CITY CENTRE)\b")
AREA = re.compile(r"DESA PARK ?CITY|MONT KIARA|BUKIT JALIL|SRI HARTAMAS|BANGSAR( SOUTH)?|SETAPAK|KEPONG|SENTUL|CHERAS|SEGAMBUT|MENJALARA|TAMAN TUN DR ISMAIL|TTDI|DAMANSARA( HEIGHTS)?|KAMPUNG BARU|AMPANG|OUG|SUNGAI BESI|KUCHAI LAMA|SEPUTEH|WANGSA MAJU|TITIWANGSA|BRICKFIELDS|KL SENTRAL")
def key(s): return " ".join(GENERIC.sub(" ", words(s)).split())
def keys(name):
    out = [key(name)]
    m = re.match(r"^(.*?)\s*\((.*?)\)?\s*$", name)
    if m: out += [key(m[1])] if AREA.fullmatch(words(m[2])) else [key(m[1]), key(m[2])] if not AREA.search(words(m[1] + " " + m[2])) else []
    return [k for k in dict.fromkeys(out) if len(k) > 1]
def numbers(k): return {t for t in k.split() if re.search(r"\d", t) or re.fullmatch(r"I{1,3}|IV|V|VI{1,3}|ONE|TWO|THREE", t)}
def score(a, b):
    if a == b: return 1.0
    if numbers(a) != numbers(b) or a.startswith("TAMAN ") != b.startswith("TAMAN ") or min(len(a), len(b)) < 5: return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()

NOT_HOMES = set("train_station transportation school kindergarten university college mosque temple church hospital industrial warehouse parking garage garages "
                "service shed government public civic works park pitch playground cemetery recreation_ground golf_course office hotel".split())

def kl(months):
    with ThreadPoolExecutor(3) as ex:
        sheets = list(ex.map(lambda s: get(NAPIC + s), ("Residential", "Commercial")))
        sites = json.loads(get(SITES))
        land, roads, builds, pois = ex.map(lambda a: overture("kl", *a), (("base", "land_use"), ("transportation", "segment"), ("buildings", "building"), ("places", "place")))
    rows = []
    for text in sheets:
        for r in csv.DictReader(io.StringIO(text)):
            r = {k.strip(): v.strip() for k, v in r.items()}
            kind = r["Property Type"]
            strata = kind in ("Condominium/Apartment", "Serviced Apartment", "SOHO/SOFO/SOVO")
            if not strata and not re.search(r"Terraced|Detached|Cluster|Town House", kind): continue
            num = lambda s: float(s.replace(",", "")) if re.fullmatch(r"[\d.,]+", s) else 0
            m, y = r["Month, Year of Transaction Date"].split()
            land_area, built, price = num(r["Land/Parcel Area"]), num(r["Main Floor Area"]), round(num(r["Transaction Price"]))
            if price: rows.append(dict(strata=strata, mukim=r["Mukim"].title(), month=f"{y}-{MONTH[m]:02d}", scheme=" ".join(r["Scheme Name/Area"].split()), road=" ".join(r["Road Name"].split()),
                                       tx=[f"{y}-{MONTH[m]:02d}", kind, r["Unit Level"].strip("- "), round(land_area), round(built), price, r["Tenure"]]))
    first = window(rows, months)
    rows = [r for r in rows if r["month"] >= first]

    fix = json.loads((ROOT / "build/kl_names.json").read_text())
    names, full, size, spare = (collections.defaultdict(list) for _ in range(4))
    def add(n, c): names[key(n)].append(c); full[words(n)].append(c)
    for s in sites: add(s["name"], (s["lat"], s["lon"]))
    for ns, cls, x0, x1, y0, y1 in land + builds:
        if cls in NOT_HOMES: continue
        c = ((y0 + y1) / 2, (x0 + x1) / 2); size[c] = metres((y0, x0), (y1, x1))
        for n in ns:
            if key(n): add(n, c)
    for ns, cls, x0, x1, y0, y1 in pois:
        for n in ns: spare[key(n)].append((y0, x0))
    by_word = collections.defaultdict(set)
    for k in names:
        for w in k.split(): by_word[w].add(k)
    def one(points, gap=500):
        groups = clusters(set(points), gap)
        if len(groups) == 1: return mean(groups[0]), max([size.get(p) or 0 for p in groups[0]] + [metres(p, groups[0][0]) for p in groups[0]])
    def find(name):
        """(position, extent in metres) of a scheme, or None when unknown or found in two places."""
        if name in fix["manual"]: return fix["manual"][name], 0
        if name in fix["skip"]: return None
        options = fix["alias"].get(name, name).split("|")
        for o in options:
            if words(o) in full and (at := one(full[words(o)])): return at
        for k in dict.fromkeys(k for o in options for k in keys(o)):
            ranked = sorted(((score(k, c), c) for c in {c for w in k.split() for c in by_word.get(w, ())}), reverse=True)
            if ranked and ranked[0][0] >= 0.9:
                if at := one([p for s, c in ranked if s == ranked[0][0] for p in names[c]]): return at
            elif len(k) > 4 and k in spare and (at := one(spare[k], 300)): return at  # a point of interest: exact name only
        return None
    mukim = {}
    for r in rows: mukim.setdefault(r["scheme"], r["mukim"])
    located = {s: at for s in mukim if s and (at := find(s))}
    # Independent check: the registered district must also occur among the ten nearest schemes.
    wrong = [s for s, at in located.items()
             if mukim[s] not in {mukim[o] for o in sorted((o for o in located if o != s), key=lambda o: metres(at[0], located[o][0]))[:10]}]
    print(f"{len(located)} of {len(mukim)} schemes found; {len(wrong)} dropped by the district check:", ", ".join(wrong[:12]))
    for s in wrong: del located[s]
    scheme_at = located.get

    street = collections.defaultdict(set)
    for ns, cls, x0, x1, y0, y1 in roads:
        for n in ns: street[words(n)].add(((y0 + y1) / 2, (x0 + x1) / 2))
    street = {k: clusters(v, 400) for k, v in street.items()}
    groups = collections.defaultdict(list)
    spelt = {}  # the records spell a name several ways (JLN, JALAN): join them under the longest, located one if any
    for r in rows:
        for n in (r["scheme"], r["road"]): spelt[words(n)] = max(spelt.get(words(n), n), n, key=lambda x: (x in located, len(x), x))
    for r in rows: groups[spelt[words(r["scheme"])], "" if r["strata"] else spelt[words(r["road"])]].append(r["tx"])
    places, missing = [], []
    for (scheme, road), tx in groups.items():
        at = scheme_at(scheme) if scheme else None
        spots = None
        if road:
            found = street.get(words(road), [])
            near = [g for g in found if at and min(metres(p, at[0]) for p in g) < 2000]
            if len(near) == 1: spots = thin(near[0])
            elif len(found) == 1 and not at: spots = thin(found[0])
        elif at and at[1] < 1200 and tx[0][1] in ("Condominium/Apartment", "Serviced Apartment", "SOHO/SOFO/SOVO"): spots = [at[0]]
        elif at and at[1] < 600: spots = [at[0]]
        if spots: places.append([road or scheme, scheme if road else "", spots, tx])
        else: missing.append(("KL", scheme, road, len(tx)))
    return dict(id="kl", name="Kuala Lumpur", cur="RM", box=BOX["kl"]), places, missing

def sg(months, access):
    token = json.loads(get(URA + "insertNewToken/v1", {"AccessKey": access}))
    if token.get("Status") != "Success": raise SystemExit("URA did not accept the access key: " + str(token.get("Message")))
    projects = []
    for batch in range(1, 5):
        d = json.loads(get(URA + f"invokeUraDS/v1?service=PMI_Resi_Transaction&batch={batch}", {"AccessKey": access, "Token": token["Result"]}))
        if d.get("Status") != "Success": raise SystemExit(f"URA batch {batch} failed: {d.get('Message')}")
        projects += d["Result"]
    return ura(projects, overture("sg", "transportation", "segment"), months)

def ura(projects, roads, months):
    street = collections.defaultdict(set)
    for ns, cls, x0, x1, y0, y1 in roads:
        for n in ns: street[words(n)].add(((y0 + y1) / 2, (x0 + x1) / 2))
    rows = []
    for p in projects:
        for t in p["transaction"]:
            m = f"20{t['contractDate'][2:]}-{t['contractDate'][:2]}"
            if t.get("noOfUnits", "1") != "1": continue  # a bulk sale is not the price of one home
            landed = "Terrace" in t["propertyType"] or "etached" in t["propertyType"]
            area = round(float(t["area"]))
            floor = "" if t.get("floorRange", "-") == "-" else t["floorRange"]
            rows.append(dict(month=m, p=p, landed=landed, tx=[m, t["propertyType"], floor, area, 0, round(float(t["price"])), t["tenure"]]))
    first = window(rows, months)
    groups = collections.defaultdict(list)
    for r in rows:
        if r["month"] >= first:
            p = r["p"]; plain = "LANDED HOUSING" in p["project"].upper() or not p["project"].strip()
            groups["" if plain else p["project"], p["street"], p.get("x") or "", p.get("y") or ""].append(r["tx"])
    places, missing = [], []
    for (project, road, x, y), tx in groups.items():
        spots = None
        if x and y:  # SVY21 to degrees; the straight-line approximation is good to a few metres here
            lat = 1.3666667 + (float(y) - 38744.572) / 110574.3
            spots = [[round(lat, 5), round(103.8333333 + (float(x) - 28001.642) / (111319.49 * math.cos(math.radians(lat))), 5)]]
        else:
            g = clusters(street.get(words(road), ()), 700)
            if len(g) == 1: spots = thin(g[0])
        if spots: places.append([project or road, road if project else "", spots, tx])
        else: missing.append(("SG", project, road, len(tx)))
    return dict(id="sg", name="Singapore", cur="S$", box=BOX["sg"]), places, missing

def window(rows, months):
    y, m = map(int, max(r["month"] for r in rows).split("-")); k = y * 12 + m - months
    return f"{k // 12}-{k % 12 + 1:02d}"

def write(results, out=OUT):
    """A place is written to every cell it touches; its number lets the app show it once."""
    cells, index, regions, lost, n = collections.defaultdict(list), [], [], [], 0
    for region, places, missing in results:
        for title, sub, spots, tx in sorted(places, key=lambda p: p[:2]):
            tx.sort(key=lambda t: t[0], reverse=True)
            for c in sorted({(math.floor(a * CELL), math.floor(b * CELL)) for a, b in spots}):
                cells["%d_%d" % c].append([n, region["id"], title, sub, spots, tx])
            index.append([n, region["id"], title, sub, *spots[len(spots) // 2]]); n += 1
        got, gone = sum(len(p[3]) for p in places), sum(m[3] for m in missing)
        months = [t[0] for p in places for t in p[3]]
        regions.append({**region, "first": min(months), "latest": max(months), "sales": got, "unplaced": gone})
        lost += sorted(missing, key=lambda m: -m[3])
        print(f"{region['name']}: {len(places)} places, {got} sales placed, {gone} left out ({gone / (got + gone):.0%})")
    shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True)
    dump = lambda name, x: (out / name).write_text(json.dumps(x, separators=(",", ":"), ensure_ascii=False))
    for name, v in cells.items(): dump(f"{name}.json", v)
    dump("index.json", index); dump("meta.json", {"regions": regions, "cells": sorted(cells)})
    (ROOT / "build/missing.txt").write_text("\n".join("\t".join(map(str, m)) for m in lost))

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--months", type=int, default=36); a = a.parse_args()
    results = [kl(a.months)]
    if os.environ.get("URA_ACCESS_KEY"): results.append(sg(a.months, os.environ["URA_ACCESS_KEY"]))
    else: print("No URA_ACCESS_KEY: Singapore left out", file=sys.stderr)
    write(results)
