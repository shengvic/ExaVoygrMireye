"""What is physically at and around a point, one sourced fact per field."""
import json
import math
import sqlite3
import threading

import numpy as np
import shapely

from . import text as T

NODATA = -32768
OSM = "OpenStreetMap via Overture Maps"
DEM = "Copernicus GLO-90 (surface model)"
COVER = "ESA WorldCover 2021 via Overture Maps"
GROUPS = ("admin", "terrain", "water", "land", "power", "access", "places")
# field -> (group, kind, furthest distance searched in metres)
NEAREST = {
    "nearest_waterway": ("water", "waterway", 20000), "nearest_waterbody": ("water", "waterbody", 20000), "nearest_sea": ("water", "sea", 50000),
    "nearest_substation": ("power", "substation", 50000), "nearest_power_line": ("power", "power_line", 30000), "nearest_power_plant": ("power", "power_plant", 50000),
    "nearest_bus_stop": ("access", "bus_stop", 10000), "nearest_airport": ("access", "airport", 100000),
}


class Site:
    def __init__(self, prefix, engine):
        self.prefix, self.engine, self.local = str(prefix), engine, threading.local()
        self.meta = dict(self.db.execute("SELECT key,value FROM meta"))
        self.top, self.left, self.res = int(self.meta["top"]), int(self.meta["left"]), int(self.meta["res"])
        self.classes = json.loads(self.meta["cover_classes"])
        self.elev = np.load(f"{prefix}.elev.npy", mmap_mode="r")
        self.cover = np.load(f"{prefix}.cover.npy", mmap_mode="r")

    @property
    def db(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = self.local.c = sqlite3.connect(f"file:{self.prefix}.db?mode=ro&immutable=1", uri=True, check_same_thread=False)
            c.execute("PRAGMA mmap_size=2000000000")
        return c

    def window(self, grid, lat, lng, metres):
        """Grid values around a point and their distance from it in metres."""
        kx, ky = 111320 * math.cos(math.radians(lat)) / self.res, 111320 / self.res
        r, c = (self.top - lat) * self.res, (lng - self.left) * self.res
        dr, dc = metres / ky + 1, metres / kx + 1
        r0, r1 = max(0, math.floor(r - dr)), min(grid.shape[0], math.ceil(r + dr) + 1)
        c0, c1 = max(0, math.floor(c - dc)), min(grid.shape[1], math.ceil(c + dc) + 1)
        a = np.asarray(grid[r0:r1, c0:c1])
        yy, xx = np.mgrid[r0:r1, c0:c1]
        return a, np.hypot((yy - r) * ky, (xx - c) * kx)

    def shapes(self, kind, lat, lng, m):
        dla, dlo = m / 111320, m / (111320 * math.cos(math.radians(lat)))
        return self.db.execute(f"SELECT class,name,voltage,region,source,updated,geom FROM features WHERE n IN (SELECT n FROM rt_{kind} "
                               "WHERE x1>=? AND x0<=? AND y1>=? AND y0<=?)", (lng - dlo, lng + dlo, lat - dla, lat + dla)).fetchall()

    def containing(self, kind, lat, lng):
        p = shapely.Point(lng, lat)
        hit = [(shapely.area(g), r) for r in self.shapes(kind, lat, lng, 0.5) if shapely.intersects(g := shapely.from_wkb(r[6]), p)]
        return min(hit, key=lambda x: x[0])[1] if hit else None

    def nearest(self, kind, lat, lng, limit):
        k = math.cos(math.radians(lat))
        here = shapely.Point(0, 0)
        m = 400
        while True:
            m = min(m, limit)
            rows = self.shapes(kind, lat, lng, m)
            if rows:
                g = shapely.from_wkb([r[6] for r in rows])
                g = shapely.transform(g, lambda a: (a - [lng, lat]) * [111320 * k, 111320])     # flat metres around the point
                d = shapely.distance(g, here)
                i = int(np.argmin(d))
                if d[i] <= m:
                    return rows[i], float(d[i])
            if m >= limit:
                return None
            m *= 4

    def covered(self, lat, lng):
        r, c = round((self.top - lat) * self.res), round((lng - self.left) * self.res)
        inside = 0 <= r < self.elev.shape[0] and 0 <= c < self.elev.shape[1]
        return inside and self.nearest("province", lat, lng, 10000) is not None     # the grid also spans parts of neighbouring countries

    def report(self, lat, lng, groups=None):
        groups = groups or GROUPS
        out = {}

        def ok(name, value, source, as_of=None, unit=None, note=None):
            out[name] = {"status": "ok", "value": value, "source": source, "as_of": as_of,
                         **({"unit": unit} if unit else {}), **({"note": note} if note else {})}

        def absent(name, note, source):
            out[name] = {"status": "absent", "value": None, "source": source, "note": note}

        if "admin" in groups:
            for f in ("ward", "province"):
                r = self.containing(f, lat, lng)
                ok(f, r[1], f"Overture Maps ({r[4]})", r[5]) if r else absent(f, "The point is outside every mapped area.", "Overture Maps")
        if "terrain" in groups:
            a, d = self.window(self.elev, lat, lng, 1000)
            here = int(a.flat[np.argmin(d)]) if a.size else NODATA
            if here == NODATA:
                absent("elevation", "No elevation data at this point.", DEM)
            else:
                ok("elevation", here / 10, DEM, "2011-2015", "m", "Height of the surface, including buildings and trees. One value per 90 m cell, not a survey.")
                ring = a[(d <= 1000) & (a != NODATA)] / 10
                ok("height_above_surroundings", round(here / 10 - float(np.median(ring)), 1), DEM, "2011-2015", "m",
                   "Compared with the median within 1 km. Negative means lower than its surroundings. This is not a flood assessment.")
                near = a[(d <= 300) & (a != NODATA)] / 10
                ok("relief_300m", round(float(near.max() - near.min()), 1), DEM, "2011-2015", "m", "Highest minus lowest surface within 300 m.")
        if "land" in groups:
            a, d = self.window(self.cover, lat, lng, 500)
            v = int(a.flat[np.argmin(d)]) if a.size else 0
            ok("land_cover", self.classes[v], COVER, "2021") if v else absent("land_cover", "No land class here. Open water is not classed in this layer.", COVER)
            ring = a[d <= 500]
            if ring.size and ring.any():
                n = np.bincount(ring, minlength=len(self.classes))
                ok("land_cover_mix_500m", {(self.classes[i] or "unclassed_or_water"): round(float(n[i] / n.sum()), 2) for i in np.argsort(-n) if n[i] / n.sum() >= 0.01}, COVER, "2021", "share")
            r = self.containing("land_use", lat, lng)
            ok("land_use", {"class": r[0], "name": r[1]}, OSM, r[5]) if r else absent("land_use", "No land use is mapped at this point.", OSM)
        for f, (g, kind, limit) in NEAREST.items():
            if g in groups:
                hit = self.nearest(kind, lat, lng, limit)
                if hit:
                    r, m = hit
                    v = {"class": r[0], "name": r[1], "distance_m": round(m)}
                    if g == "power":
                        v["voltage"] = r[2]
                    ok(f, v, OSM, r[5], note="Straight-line distance to the nearest mapped feature. OpenStreetMap is incomplete, so a closer one may exist.")
                else:
                    absent(f, f"None mapped within {limit // 1000} km. That does not prove there is none.", OSM)
        if "places" in groups:
            dla, dlo = 500 / 111320, 500 / (111320 * math.cos(math.radians(lat)))
            cells = T.cells_for_box(lat - dla, lng - dlo, lat + dla, lng + dlo)
            count, total = {}, 0
            for la, lo, path in () if not cells else self.engine.db.execute(
                    "SELECT lat,lng,path FROM places WHERE n IN (SELECT rowid FROM fts WHERE fts MATCH ? AND rowid<=?)", (f"tag:({' OR '.join(cells)})", self.engine.total)):
                if T.distance_m(lat, lng, la, lo) <= 500:
                    total += 1
                    top = (path or "uncategorised").split()[0]
                    count[top] = count.get(top, 0) + 1
            ok("places_500m", {"total": total, "by_group": dict(sorted(count.items(), key=lambda x: -x[1])[:8])}, "Overture Maps places", self.engine.meta["release"][:10],
               note="Known places within 500 m.")
        return out
