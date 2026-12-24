"""Load run: 8 concurrent clients, varied queries. Usage: python -m evals.load URL SECONDS KEY"""
import asyncio
import collections
import random
import sys
import time

import httpx

from evals.intents import CASES

AREAS = ["Quận 1", "Quận 3", "Quận 7", "Quận Tân Bình", "Quận Đống Đa", "Quận Cầu Giấy", "Đà Nẵng", "Hải Phòng", "Cần Thơ", "Huế", "Nha Trang", "Đà Lạt", "Biên Hòa", "Vũng Tàu", "Hà Nội"]
WHAT = ["cà phê", "nhà thuốc", "khách sạn", "phở", "spa", "gym", "Circle K", "Highlands", "Vietcombank", "nha khoa", "quán ăn", "trà sữa", "siêu thị", "Thế Giới Di Động"]


async def main(url, secs, key):
    lat, codes, end, rng = collections.defaultdict(list), collections.Counter(), time.time() + secs, random.Random(1)

    async def client(c):
        while time.time() < end:
            k = rng.random()
            if k < .6:
                p, b = "/v1/search", {"query": rng.choice(CASES)[0] if k < .15 else f"{rng.choice(WHAT)} {rng.choice(AREAS)}"}
            elif k < .7:
                p, b = "/v1/search", {"query": rng.choice(WHAT), "lat": rng.uniform(10.72, 10.85), "lng": rng.uniform(106.6, 106.75), "radius_m": 2000}
            elif k < .8:
                p, b = "/v1/site", {"lat": rng.uniform(10.72, 10.85), "lng": rng.uniform(106.6, 106.75)} if k < .75 else {"lat": rng.uniform(20.9, 21.1), "lng": rng.uniform(105.7, 105.95)}
            else:
                p, b = "/v1/validate", {"name": f"{rng.choice(WHAT)} {rng.choice(['An', 'Phúc', 'Minh', 'Sài Gòn'])}", "address": f"{rng.randint(1, 300)} {rng.choice(['Lê Lợi', 'Nguyễn Trãi', 'Trần Phú'])}, {rng.choice(AREAS)}"}
            t = time.perf_counter()
            r = await c.post(url + p, json=b, headers={"x-api-key": key})
            lat[p].append((time.perf_counter() - t) * 1000)
            codes[r.status_code] += 1
    async with httpx.AsyncClient(timeout=30, trust_env=False) as c:
        await asyncio.gather(*(client(c) for _ in range(8)))
    ok = not any(k != 200 for k in codes)
    for p, v in lat.items():
        v.sort()
        q = lambda x: v[int(len(v) * x)]
        print(f"{p:14} n={len(v):6} p50={q(.5):.0f}ms p95={q(.95):.0f}ms p99={q(.99):.0f}ms max={v[-1]:.0f}ms")
        ok &= q(.95) <= 300
    print("status codes", dict(codes), f"{sum(codes.values())/secs:.0f} req/s", "PASS" if ok else "FAIL")
    return ok

if __name__ == "__main__":
    sys.exit(not asyncio.run(main(sys.argv[1], float(sys.argv[2]), sys.argv[3])))
