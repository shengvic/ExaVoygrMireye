"""Site facts against well-known geography. Expected ranges come from general knowledge, not from the data.

Land cover is judged on the main class within 500 m: one 90 m cell in a green town can rightly be trees.
Fansipan's summit is on the Lào Cai and Lai Châu border, so either province counts.

Usage: python -m evals.site [places.db] [site prefix]
"""
import sys
import time

from app.engine import Engine
from app.site import Site

# name, lat, lng, province, elevation range in m, land cover allowed or None, sea distance range in km or None
KNOWN = [
    ("Fansipan summit", 22.3033, 103.7750, ("Lào Cai", "Lai Châu"), (2950, 3200), None, None),
    ("Đà Lạt, Xuân Hương lake", 11.9420, 108.4450, "Lâm Đồng", (1440, 1530), None, (50, 50)),
    ("Sa Pa town", 22.3364, 103.8438, "Lào Cai", (1400, 1650), None, None),
    ("Buôn Ma Thuột centre", 12.6797, 108.0447, "Đắk Lắk", (400, 540), {"urban"}, None),
    ("Pleiku centre", 13.9833, 108.0000, "Gia Lai", (700, 820), {"urban"}, None),
    ("Hà Nội, Hoàn Kiếm", 21.0285, 105.8500, "Hà Nội", (5, 45), {"urban"}, None),
    ("HCMC, Bến Thành", 10.7725, 106.6980, "Hồ Chí Minh", (0, 50), {"urban"}, None),
    ("Cần Thơ, Ninh Kiều", 10.0340, 105.7850, "Cần Thơ", (0, 25), {"urban"}, None),
    ("Đà Nẵng, Mỹ Khê beach", 16.0610, 108.2460, "Đà Nẵng", (0, 40), None, (0, 1)),
    ("Vũng Tàu centre", 10.3460, 107.0843, "Hồ Chí Minh", (0, 40), {"urban"}, (0, 3)),
    ("Nha Trang centre", 12.2388, 109.1967, "Khánh Hòa", (0, 45), {"urban"}, (0, 2)),
    ("Huế citadel", 16.4698, 107.5796, "Huế", (0, 30), None, (5, 20)),
    ("Cần Giờ mangroves", 10.5000, 106.8800, "Hồ Chí Minh", (-5, 25), {"mangrove", "forest", "wetland", ""}, None),
]


def main(places="data/places.db", prefix="data/site"):
    s, ok, slow = Site(prefix, Engine(places)), 0, []
    for name, lat, lng, prov, el, cover, sea in KNOWN:
        t = time.perf_counter()
        f = s.report(lat, lng)
        slow.append((time.perf_counter() - t) * 1000)
        bad = []
        main_cover = next((k for k in f["land_cover_mix_500m"]["value"]), "")
        if not any(p in (f["province"]["value"] or "") for p in ([prov] if isinstance(prov, str) else prov)):
            bad.append(f["province"]["value"])
        if not el[0] <= (f["elevation"]["value"] if f["elevation"]["value"] is not None else -999) <= el[1]:
            bad.append(f["elevation"]["value"])
        if cover and main_cover not in cover:
            bad.append(main_cover)
        if sea:
            v = f["nearest_sea"]["value"]
            if (v is None) != (sea == (50, 50)) or (v and not sea[0] <= v["distance_m"] / 1000 <= sea[1]):
                bad.append(("sea", v))
        ok += not bad
        g = lambda k: (f[k]["value"] or {}).get("distance_m")
        print("ok  " if not bad else "FAIL", f"{name:26} {f['elevation']['value']} m, {main_cover}, sea {g('nearest_sea')}, water {g('nearest_waterway')}, "
              f"substation {g('nearest_substation')}, places {f['places_500m']['value']['total']}", bad or "")
    print(f"{ok}/{len(KNOWN)}; slowest report {max(slow):.0f} ms")
    return ok == len(KNOWN)


if __name__ == "__main__":
    sys.exit(not main(*sys.argv[1:]))
