"""Build the site layers: what is physically at and around a point.

Sources: Overture base theme (water, land use, infrastructure: OpenStreetMap; land cover: ESA WorldCover 2021),
Overture division areas, and the Copernicus GLO-90 surface model. All are public buckets.

Usage: python -m pipeline.site --release 2026-12-16.0 [--bbox W,S,E,N] [--out data/site]
Writes OUT.db, OUT.elev.npy and OUT.cover.npy.
"""
import argparse
import json
import math
import sqlite3
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import rasterio
import rasterio.features
import shapely
from rasterio.transform import from_origin
from shapely.geometry import box

from pipeline.extract import BBOX, BUCKET, bbox_filter, s3

RES = 1200          # grid cells per degree, the native GLO-90 spacing (about 92 m)
DEM = "https://copernicus-dem-90m.s3.amazonaws.com/{0}/{0}.tif"
COVER = ["", "forest", "shrub", "grass", "crop", "urban", "barren", "snow", "wetland", "mangrove", "moss"]
NODATA = -32768
T0 = time.time()

# kind -> (layer, subtypes or None, classes or None)
KINDS = {
    "waterway": ("water", {"river", "canal", "stream"}, None),
    "waterbody": ("water", {"lake", "reservoir", "pond", "water"}, None),
    "sea": ("water", {"ocean"}, None),
    "substation": ("infrastructure", {"power"}, {"substation"}),
    "power_line": ("infrastructure", {"power"}, {"power_line"}),
    "power_plant": ("infrastructure", {"power"}, {"plant"}),
    "bus_stop": ("infrastructure", {"transit"}, {"bus_stop", "bus_station"}),
    "airport": ("infrastructure", {"airport"}, {"airport", "international_airport", "regional_airport", "municipal_airport", "private_airport"}),
    "land_use": ("land_use", None, None),
}


def log(*a):
    print(f"[{time.time() - T0:5.0f}s]", *a, flush=True)


def layer(release, name, cols, bbox):
    d = ds.dataset(f"{BUCKET}/{release}/theme=base/type={name}/", filesystem=s3(), format="parquet")
    return d.to_table(columns=cols, filter=bbox_filter(bbox))


def pieces(g, step=0.25):
    """Cut very detailed shapes (the sea, large lakes) into tiles so nearest-distance stays fast."""
    if shapely.get_num_coordinates(g) < 2000:
        return [g]
    w, s, e, n = g.bounds
    out = []
    for i in range(math.floor(w / step), math.floor(e / step) + 1):
        for j in range(math.floor(s / step), math.floor(n / step) + 1):
            c = shapely.intersection(g, box(i * step, j * step, (i + 1) * step, (j + 1) * step))
            if not c.is_empty:
                out.append(c)
    return out


def dem_tile(lat, lng, cache):
    name = f"Copernicus_DSM_COG_30_N{lat:02d}_00_E{lng:03d}_00_DEM"
    f = cache / f"{name}.tif"
    if not f.exists():
        try:
            raw = urllib.request.urlopen(DEM.format(name), timeout=120).read()
        except urllib.error.HTTPError as e:
            if e.code == 404:       # open sea has no tile
                return lat, lng, None
            raise
        f.with_suffix(".part").write_bytes(raw)
        f.with_suffix(".part").rename(f)
    with rasterio.open(f) as r:
        assert r.shape == (RES, RES), (name, r.shape)
        return lat, lng, r.read(1)


def build(release, bbox, raw: Path, out: Path):
    w, s, e, n = bbox
    top, left = math.ceil(n), math.floor(w)
    rows, cols = (top - math.floor(s)) * RES, (math.ceil(e) - left) * RES
    areas = pq.read_table(raw / f"areas-VN-{release}.parquet").to_pylist()
    country = shapely.union_all([shapely.from_wkb(a["geometry"]) for a in areas if a["subtype"] == "region" and a["class"] == "land"])
    country = shapely.intersection(country, box(*bbox))
    zone = shapely.buffer(shapely.simplify(country, 0.01), 0.1)      # keep what is just across the border: it can be the nearest
    shapely.prepare(zone)
    log("country shape ready")

    tmp = Path(f"{out}.building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;"
                     "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);"
                     "CREATE TABLE features(n INTEGER PRIMARY KEY, kind TEXT, class TEXT, name TEXT, voltage TEXT, region TEXT, source TEXT, updated TEXT, geom BLOB);")
    n_id, counts = 0, {}
    for k in [*KINDS, "ward", "province"]:
        db.execute(f"CREATE VIRTUAL TABLE rt_{k} USING rtree(n,x0,x1,y0,y1)")

    def add(kind, cls, name, volt, region, src, upd, g):
        nonlocal n_id
        for p in pieces(shapely.simplify(g, 0.00001)):
            n_id += 1
            x0, y0, x1, y1 = p.bounds
            db.execute("INSERT INTO features VALUES(?,?,?,?,?,?,?,?,?)", (n_id, kind, cls, name, volt, region, src, upd, shapely.to_wkb(p)))
            db.execute(f"INSERT INTO rt_{kind} VALUES(?,?,?,?,?)", (n_id, x0, x1, y0, y1))
        counts[kind] = counts.get(kind, 0) + 1

    zb = zone.bounds
    for name in ("water", "infrastructure", "land_use"):
        t = layer(release, name, ["geometry", "names", "subtype", "class", "sources", "source_tags"], zb)
        geo = shapely.clip_by_rect(shapely.from_wkb(t["geometry"].to_numpy(zero_copy_only=False)), *zb)     # seas reach far outside
        keep = shapely.intersects(zone, geo)
        for i, r in enumerate(t.drop(["geometry"]).to_pylist()):
            if not keep[i]:
                continue
            for kind, (lay, subs, classes) in KINDS.items():
                if lay == name and (subs is None or r["subtype"] in subs) and (classes is None or r["class"] in classes):
                    if kind == "land_use" and geo[i].geom_type not in ("Polygon", "MultiPolygon"):
                        continue
                    src = next((x for x in r["sources"] if not x["property"]), r["sources"][0])
                    tags = dict(r["source_tags"] or [])
                    add(kind, r["class"], (r["names"] or {}).get("primary"), tags.get("voltage"), None, src["dataset"], (src["update_time"] or "")[:10], geo[i])
        log(name, {k: v for k, v in counts.items() if KINDS[k][0] == name})
    for a in areas:
        kind = {"region": "province", "locality": "ward"}.get(a["subtype"])
        if kind and a["class"] == "land":
            g = shapely.from_wkb(a["geometry"])
            if g.intersects(country):
                src = a["sources"][0]
                add(kind, None, a["names"]["primary"], None, a["region"], src["dataset"], (src["update_time"] or "")[:10], g)

    # Elevation
    cache = raw / "dem90"
    cache.mkdir(parents=True, exist_ok=True)
    elev = np.full((rows, cols), NODATA, np.int16)        # decimetres
    want = [(la, lo) for la in range(math.floor(s), top) for lo in range(left, math.ceil(e)) if zone.intersects(box(lo, la, lo + 1, la + 1))]
    with ThreadPoolExecutor(8) as ex:
        for la, lo, a in ex.map(lambda q: dem_tile(*q, cache), want):
            if a is not None:
                r, c = (top - la - 1) * RES, (lo - left) * RES
                elev[r:r + RES, c:c + RES] = np.clip(np.round(a * 10), -32000, 32000)
    log(f"elevation from {len(want)} tiles")

    # Land cover. Pixel centres sit on the grid points, as in the elevation tiles.
    # One band of latitude at a time: the whole country at once needs several gigabytes.
    cover, seen = np.zeros((rows, cols), np.uint8), 0
    f = ds.field
    d = ds.dataset(f"{BUCKET}/{release}/theme=base/type=land_cover/", filesystem=s3(), format="parquet")

    def burn(la, lo, tree, geo, code):
        idx = np.sort(tree.query(box(lo - 0.01, la - 0.01, lo + 1.01, la + 1.01)))
        if len(idx):
            a = rasterio.features.rasterize(zip(geo[idx], code[idx].tolist()), (RES, RES), transform=from_origin(lo - 0.5 / RES, la + 1 + 0.5 / RES, 1 / RES, 1 / RES), dtype="uint8")
            r, c = (top - la - 1) * RES, (lo - left) * RES
            cover[r:r + RES, c:c + RES] = a

    for la in sorted({q[0] for q in want}):
        t = d.to_table(columns=["geometry", "subtype", "cartography"],
                       filter=bbox_filter(zb) & (f("bbox", "ymin") <= la + 1.01) & (f("bbox", "ymax") >= la - 0.01))
        t = t.filter(f("cartography", "max_zoom") == 15)
        geo = shapely.from_wkb(t["geometry"].to_numpy(zero_copy_only=False))
        code = np.array([COVER.index(x) for x in t["subtype"].to_pylist()], np.uint8)
        keep = shapely.intersects(zone, geo)
        geo, code = geo[keep], code[keep]
        order = np.argsort(-shapely.area(geo), kind="stable")      # small patches drawn last win over large ones
        geo, code = geo[order], code[order]
        tree = shapely.STRtree(geo)
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda q: burn(*q, tree, geo, code), [q for q in want if q[0] == la]))
        seen += len(geo)
        del t, geo, code, tree
    log(f"land cover from {seen:,} shapes, counting those in two bands twice")
    cover_as_of = "2021"

    for k, v in {"release": release, "top": top, "left": left, "res": RES, "cover_classes": json.dumps(COVER), "cover_as_of": cover_as_of, **{f"count_{k}": v for k, v in counts.items()}}.items():
        db.execute("INSERT INTO meta VALUES(?,?)", (k, str(v)))
    db.commit()
    db.close()
    np.save(f"{out}.elev.npy", elev)
    np.save(f"{out}.cover.npy", cover)
    tmp.rename(f"{out}.db")
    log(f"done, {n_id:,} shapes, {sum(Path(f'{out}{x}').stat().st_size for x in ('.db', '.elev.npy', '.cover.npy')) / 1e6:.0f} MB")


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--release", required=True)
    a.add_argument("--bbox", type=lambda v: tuple(float(x) for x in v.split(",")), default=BBOX["VN"])
    a.add_argument("--raw", type=Path, default=Path("data/raw"))
    a.add_argument("--out", type=Path, default=Path("data/site"))
    o = a.parse_args()
    build(o.release, o.bbox, o.raw, o.out)
