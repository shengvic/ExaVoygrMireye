"""Check a running deployment. Usage: python -m evals.smoke URL"""
import sys

import httpx


def main(url):
    c = httpx.Client(base_url=url.rstrip("/"), timeout=20)
    done = []

    def ok(name, cond):
        done.append(bool(cond))
        print("ok  " if cond else "FAIL", name)
    h = c.get("/healthz").json()
    ok(f"health ({h['places']:,} places, {h['data_release']})", h["ok"])
    for u in ("/", "/playground", "/docs", "/bulk", "/llms.txt", "/openapi.json", "/tiles/12/3261/1924.png"):
        ok(u, c.get(u).status_code == 200)
    ok("no key is refused", c.post("/v1/search", json={"query": "spa"}).status_code == 401)
    k = {"x-api-key": c.post("/v1/keys", json={"label": "smoke"}).json()["api_key"]}
    r = c.post("/v1/search", json={"query": "ca phe gan cho ben thanh", "limit": 5}, headers=k).json()
    ok("search", len(r["results"]) == 5 and "Bến Thành" in r["interpreted"]["near"]["name"])
    p = r["results"][0]
    rec = {"name": p["name"], **p["location"]}
    ok("validate", c.post("/v1/validate", json=rec, headers=k).json()["place"]["id"] == p["id"])
    ok("enrich", c.post("/v1/enrich", json=rec, headers=k).json()["matched"])
    f = c.post("/v1/site", json={"place": "chợ Bến Thành"}, headers=k).json()["fields"]
    ok("site", f["ward"]["value"] == "Phường Bến Thành" and f["elevation"]["status"] == "ok")
    ok("changes", c.get("/v1/changes?type=added&limit=2", headers=k).json()["changes"])
    ok("mcp", c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=k).json()["result"]["tools"])
    j = c.post("/v1/jobs", json={"kind": "validate", "rows": [rec] * 3}, headers=k).json()
    import time
    for _ in range(30):
        j = c.get("/v1/jobs/" + j["id"], headers=k).json()
        if j["status"] == "completed":
            break
        time.sleep(1)
    ok("bulk job", j["done"] == 3)
    ok("usage is counted", c.get("/v1/usage", headers=k).json()["used"] == 7)
    print("PASS" if all(done) else "FAIL")
    return all(done)


if __name__ == "__main__":
    sys.exit(not main(sys.argv[1]))
