"""Build places.db from two extracted releases.

Usage: python -m pipeline.build --new 2026-12-16.0 --old 2026-11-18.0 [--sample 0.02]
"""
import argparse
import array
import collections
import json
import sqlite3
import statistics
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely

from app import text as T

SCHEMA = """
PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-400000;
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
-- rowid order is evidence order: the best supported places come first.
CREATE TABLE places(n INTEGER PRIMARY KEY, id TEXT NOT NULL, name TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL,
  category TEXT, path TEXT, address TEXT, locality TEXT, postcode TEXT, ward TEXT, province TEXT, brand TEXT,
  phones TEXT, websites TEXT, emails TEXT, socials TEXT, confidence REAL, status TEXT, sources TEXT, dropped INTEGER NOT NULL);
CREATE VIRTUAL TABLE fts USING fts5(name, addr, tag, content='', detail='column', tokenize='ascii');
CREATE TABLE phones(key TEXT, n INTEGER, PRIMARY KEY(key, n)) WITHOUT ROWID;
CREATE TABLE aliases(old_id TEXT PRIMARY KEY, id TEXT) WITHOUT ROWID;
CREATE TABLE areas(key TEXT, name TEXT, kind TEXT, province TEXT, tag TEXT, lat REAL, lng REAL, radius REAL, places INTEGER);
CREATE TABLE categories(category TEXT PRIMARY KEY, path TEXT, places INTEGER);
CREATE TABLE changes(seq INTEGER PRIMARY KEY, type TEXT, id TEXT, name TEXT, category TEXT, lat REAL, lng REAL,
  ward TEXT, province TEXT, before TEXT, after TEXT);
"""


def log(msg, t0=time.time()):
    print(f"[{time.time()-t0:6.1f}s] {msg}", flush=True)


def clean(v):
    v = (v or "").strip()
    return None if not v or v.startswith("<<") else v


def load(path, sample):
    t = pq.read_table(path)
    if sample < 1:
        # Sample by ID so both releases keep the same places.
        cut = f"{int(sample * 65536):04x}"
        t = t.filter(pc.less(pc.utf8_slice_codeunits(t["id"], 0, 4), cut))
    return t


def centers(t):
    b = t["bbox"].combine_chunks()
    x = (b.field("xmin").to_numpy(zero_copy_only=False).astype(float) + b.field("xmax").to_numpy(zero_copy_only=False)) / 2
    y = (b.field("ymin").to_numpy(zero_copy_only=False).astype(float) + b.field("ymax").to_numpy(zero_copy_only=False)) / 2
    return x, y


class Boundaries:
    """New (post-2025) wards and provinces, joined by position."""

    def __init__(self, path):
        rows = [r for r in pq.read_table(path, columns=["geometry", "names", "subtype", "class", "region"]).to_pylist()
                if r["class"] == "land"]
        self.prov = [r for r in rows if r["subtype"] == "region"]
        self.ward = [r for r in rows if r["subtype"] == "locality"]
        self.prov_name = {r["region"]: r["names"]["primary"] for r in self.prov}

    def assign(self, x, y):
        pts = shapely.points(x, y)

        def join(rows, val):
            geo = shapely.from_wkb([r["geometry"] for r in rows])
            shapely.prepare(geo)
            out = np.full(len(pts), None, dtype=object)
            gi, pi = shapely.STRtree(pts).query(geo, predicate="contains")
            vals = np.array([val(r) for r in rows], dtype=object)
            out[pi] = vals[gi]
            return out
        ward = join(self.ward, lambda r: r["names"]["primary"] + "\t" + r["region"])
        reg = join(self.prov, lambda r: r["region"])
        return ward, reg


def record(r, x, y, ward, region, prov_name):
    a = (r["addresses"] or [{}])[0]
    tax = r["taxonomy"] or {}
    src = [{"dataset": s["dataset"], "updated": (s["update_time"] or "")[:10]}
           for s in r["sources"] or [] if not s["property"]]
    ward_name = None
    if ward:
        ward_name, wreg = ward.split("\t")
        region = region or wreg
    brand = ((r["brand"] or {}).get("names") or {}).get("primary")
    return {
        "id": r["id"], "name": r["names"]["primary"].strip(), "lat": round(float(y), 6), "lng": round(float(x), 6),
        "category": tax.get("primary"), "path": tax.get("hierarchy") or [], "address": clean(a.get("freeform")),
        "locality": clean(a.get("locality")), "postcode": clean(a.get("postcode")), "ward": ward_name,
        "province": prov_name.get(region), "region": region, "brand": clean(brand), "phones": r["phones"] or [],
        "websites": r["websites"] or [], "emails": r["emails"] or [], "socials": r["socials"] or [],
        "confidence": round(r["confidence"] or 0, 4), "status": r["operating_status"], "sources": src}


def tags(p):
    t = ["c" + T.slug(c) for c in {*p["path"], p["category"]} if c]
    t += [T.cell(l, p["lat"], p["lng"]) for l in T.CELL]
    if p["region"]:
        t.append("pv" + T.slug(p["region"]))
        if p["ward"]:
            t.append("wd" + T.slug(p["ward"]) + T.slug(p["region"]))
        if p["locality"]:
            t.append("lc" + T.slug(p["locality"]) + T.slug(p["region"]))
    t += [k for k, v in (("hasphone", p["phones"]), ("haswebsite", p["websites"]), ("hasemail", p["emails"])) if v]
    return " ".join(t)


def name_key(name):
    """Names in other scripts fold to nothing, so they are compared as written."""
    return T.fold_name(name) or T.lower(name)


J = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":")) if v else None


def insert(db, n, p, dropped):
    db.execute("INSERT INTO places VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
        n, p["id"], p["name"], p["lat"], p["lng"], p["category"], " ".join(p["path"]) or None, p["address"], p["locality"],
        p["postcode"], p["ward"], p["province"], p["brand"], J(p["phones"]), J(p["websites"]), J(p["emails"]),
        J(p["socials"]), p["confidence"], p["status"], J(p["sources"]), dropped))
    name = T.fold_name(p["name"])
    if p["brand"] and T.fold_name(p["brand"]) not in name:
        name += " " + T.fold_name(p["brand"])
    addr = " ".join(T.fold_address(x) for x in (p["address"], p["locality"], p["ward"], p["province"]) if x)
    db.execute("INSERT INTO fts(rowid,name,addr,tag) VALUES(?,?,?,?)", (n, name, addr, tags(p) + (" dropped" if dropped else " live")))
    for k in {T.phone_key(x) for x in p["phones"]} - {None}:
        db.execute("INSERT OR IGNORE INTO phones VALUES(?,?)", (k, n))


def quality_order(t):
    q = t["confidence"].combine_chunks().to_numpy(zero_copy_only=False).copy()
    q = np.nan_to_num(q)
    for col, w in (("phones", 0.04), ("websites", 0.05)):
        q += w * (pc.fill_null(pc.list_value_length(t[col]), 0).to_numpy() > 0)
    q += 0.1 * pc.fill_null(pc.equal(t["operating_status"], "open"), False).to_numpy()
    return np.argsort(-q, kind="stable")


def build(new, old, raw: Path, out: Path, sample):
    tn = load(raw / f"places-VN-{new}.parquet", sample)
    tn = tn.take(pa.array(quality_order(tn)))
    free = pa.default_memory_pool().release_unused
    free()
    log(f"loaded new={tn.num_rows:,}")
    bounds = Boundaries(raw / f"areas-VN-{new}.parquet")
    xn, yn = centers(tn)
    wn, rn = bounds.assign(xn, yn)
    log(f"boundary join: ward for {sum(w is not None for w in wn):,}, province for {sum(r is not None for r in rn):,}")

    to = load(raw / f"places-VN-{old}.parquet", sample)      # only now, to keep the peak low
    log(f"loaded old={to.num_rows:,}")
    # Position of each new place in the old release, or -1. Old values are read in batches: as Python objects they need gigabytes.
    was = pc.fill_null(pc.index_in(tn["id"], value_set=to["id"].combine_chunks()), -1).to_numpy()
    gone = to.filter(pc.invert(pc.is_in(to["id"], value_set=tn["id"].combine_chunks())))
    ox, oy = centers(to)
    to = to.select(["names", "phones", "websites", "operating_status"]).combine_chunks()
    free()
    gx, gy = centers(gone)
    gw, gr = bounds.assign(gx, gy)
    gone_rec, by_name = [], collections.defaultdict(list)
    for r, x, y, w, g in zip(gone.to_pylist(), gx, gy, gw, gr):
        p = record(r, x, y, w, g, bounds.prov_name)
        by_name[name_key(p["name"])].append(len(gone_rec))
        gone_rec.append(p)
    del gone
    free()
    log(f"dropped from latest release: {len(gone_rec):,}")

    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    n_changes, reissued = 0, set()
    cats, areas = collections.Counter(), collections.defaultdict(lambda: (array.array("d"), array.array("d")))
    cat_path = {}

    def change(kind, p, b=None, a=None):
        nonlocal n_changes
        n_changes += 1
        db.execute("INSERT INTO changes(type,id,name,category,lat,lng,ward,province,before,after) VALUES(?,?,?,?,?,?,?,?,?,?)", (
            kind, p["id"], p["name"], p["category"], p["lat"], p["lng"], p["ward"], p["province"], J(b), J(a)))

    def spot(key, p):
        la, lo = areas[key]
        la.append(p["lat"])
        lo.append(p["lng"])

    n, step = 0, 20000
    for start in range(0, tn.num_rows, step):
        prev = to.take(pa.array(np.maximum(was[start:start + step], 0))).to_pylist()
        for r, w, b in zip(tn.slice(start, step).to_pylist(), was[start:start + step], prev):
            p = record(r, xn[n], yn[n], wn[n], rn[n], bounds.prov_name)
            n += 1
            insert(db, n, p, 0)
            if p["category"]:
                cats[p["category"]] += 1
                cat_path[p["category"]] = " ".join(p["path"])
            if p["region"]:
                if p["ward"]:
                    spot(("ward", p["ward"], p["region"]), p)
                if p["locality"]:
                    spot(("locality", p["locality"], p["region"]), p)
                spot(("province", p["province"], p["region"]), p)
            if w < 0:
                # The source sometimes re-issues the same place under a new ID; that is not an opening.
                for gi in by_name.get(name_key(p["name"]), ()):
                    g = gone_rec[gi]
                    d = T.distance_m(p["lat"], p["lng"], g["lat"], g["lng"])
                    # Chains share one hotline nationwide, so a phone only links records that are also close.
                    if gi not in reissued and (d < 150 or (d < 2000 and set(g["phones"]) & set(p["phones"]))):
                        reissued.add(gi)
                        db.execute("INSERT INTO aliases VALUES(?,?)", (g["id"], p["id"]))
                        break
                else:
                    change("added", p)
                continue
            nm, ph, web, st = b["names"]["primary"].strip(), b["phones"] or [], b["websites"] or [], b["operating_status"]
            la, lo = float(oy[w]), float(ox[w])
            moved = T.distance_m(la, lo, p["lat"], p["lng"])
            if moved > 50:
                change("moved", p, {"lat": round(la, 6), "lng": round(lo, 6)}, {"lat": p["lat"], "lng": p["lng"], "meters": round(moved)})
            if T.fold(nm) != T.fold(p["name"]):
                change("renamed", p, {"name": nm}, {"name": p["name"]})
            if {T.phone_key(v) for v in ph} != {T.phone_key(v) for v in p["phones"]} or set(web) != set(p["websites"]):
                change("contact_changed", p, {"phones": ph, "websites": web}, {"phones": p["phones"], "websites": p["websites"]})
            is_closed, was_closed = "closed" in (p["status"] or ""), "closed" in (st or "")
            if is_closed != was_closed:
                change("closed" if is_closed else "reopened", p, {"status": st}, {"status": p["status"]})
        if start % 400000 == 0:
            log(f"inserted {n:,}")
    live = n
    for gi, p in enumerate(gone_rec):
        if gi not in reissued:
            n += 1
            insert(db, n, p, 1)
            change("removed", p)
    log(f"re-issued IDs linked: {len(reissued):,}; changes: {n_changes:,}")
    db.executemany("INSERT INTO categories VALUES(?,?,?)", [(c, cat_path[c], k) for c, k in cats.items()])

    min_places = 20 if sample == 1 else 1
    for (kind, name, region), (lats, lngs) in areas.items():
        if kind != "province" and len(lats) < (3 if kind == "ward" else min_places):
            continue
        la, lo = statistics.median(lats), statistics.median(lngs)
        d = sorted(T.distance_m(la, lo, *p) for p in zip(lats[:5000], lngs[:5000]))
        tag = {"province": "pv" + T.slug(region)}.get(kind) or ("wd" if kind == "ward" else "lc") + T.slug(name) + T.slug(region)
        db.execute("INSERT INTO areas VALUES(?,?,?,?,?,?,?,?,?)", (
            T.fold_address(name), name, kind, bounds.prov_name.get(region), tag, round(la, 5), round(lo, 5),
            round(d[int(len(d) * 0.9)]), len(lats)))
    log("indexing")
    db.executescript("""
      CREATE UNIQUE INDEX places_id ON places(id);
      CREATE INDEX changes_type ON changes(type, seq); CREATE INDEX changes_lat ON changes(lat);
      CREATE INDEX changes_province ON changes(province, seq); CREATE INDEX areas_key ON areas(key);
      CREATE VIRTUAL TABLE vocab USING fts5vocab(fts, 'col');
      CREATE TABLE terms AS SELECT term, col, doc FROM vocab WHERE col IN ('name','addr');
      DROP TABLE vocab; CREATE INDEX terms_term ON terms(term, col);
      INSERT INTO fts(fts) VALUES('optimize');""")
    for k, v in {"release": new, "previous_release": old, "places": live, "dropped": n - live, "reissued": len(reissued),
                 "country": "VN", "cells": len(T.CELL), "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}.items():
        db.execute("INSERT INTO meta VALUES(?,?)", (k, str(v)))
    db.commit()
    db.execute("ANALYZE")
    db.commit()
    ok = db.execute("PRAGMA quick_check").fetchone()[0]
    cnt = db.execute("SELECT count(*) FROM places WHERE dropped=0").fetchone()[0]
    db.close()
    if ok != "ok" or cnt != tn.num_rows:
        raise SystemExit(f"build check failed: {ok}, {cnt} of {tn.num_rows}")
    # Web-mercator points sorted by x, for drawing the map from the data itself.
    mx = (xn + 180) / 360
    my = (1 - np.arcsinh(np.tan(np.radians(yn))) / np.pi) / 2
    o = np.argsort(mx)
    np.save(out.with_suffix(".points.npy"), np.stack([mx[o], my[o]]))
    tmp.replace(out)
    log(f"{out}: {out.stat().st_size/1e6:.0f} MB, {live:,} live + {n-live:,} dropped")


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--new", required=True)
    a.add_argument("--old", required=True)
    a.add_argument("--raw", type=Path, default=Path("data/raw"))
    a.add_argument("--out", type=Path, default=Path("data/places.db"))
    a.add_argument("--sample", type=float, default=1)
    o = a.parse_args()
    build(o.new, o.old, o.raw, o.out, o.sample)
