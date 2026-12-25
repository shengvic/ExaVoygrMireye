"""API behaviour against the small sample database (data/sample.db)."""
import csv
import io
import os
import re
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["TOADO_PLACES"] = str(ROOT / "data/sample.db")
os.environ["TOADO_SITE"] = str(ROOT / "data/sample-site")
os.environ["TOADO_APP_DB"] = tempfile.mktemp(suffix=".db")
os.environ["TOADO_BILLING"], os.environ["TOADO_BILLING_SECRET"] = "lemonsqueezy", "whsec_test"
os.environ["TOADO_PACKS"] = '[{"id":"starter","credits":10000,"price_usd":19,"product":"111","checkout_url":"https://shop.test/buy/a?checkout[custom][key_id]={key_id}"}]'
import pytest
from fastapi.testclient import TestClient

from app import accounts as A
from app import main
from app import text as T


@pytest.fixture(scope="session")
def c():
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def key(c):
    kid, k = main.accounts.create_key("t")
    return {"x-api-key": k}


def rec(**kw):
    r = main.engine.db.execute("SELECT name,address,lat,lng,id FROM places WHERE address IS NOT NULL AND length(name)>12 AND confidence>.8 AND dropped=0 LIMIT 1 OFFSET ?", (kw.get("skip", 0),)).fetchone()
    return dict(zip(("name", "address", "lat", "lng", "id"), r))


def test_auth(c, key):
    assert c.post("/v1/search", json={"query": "spa"}).status_code == 401
    assert c.post("/v1/search", json={"query": "spa"}, headers={"x-api-key": "td_nope"}).json()["error"]["code"] == "invalid_api_key"
    assert c.post("/v1/search", json={"query": "spa"}, headers={"authorization": "Bearer " + key["x-api-key"]}).status_code == 200


def test_key_is_hashed_and_shown_once(c):
    k = c.post("/v1/keys", json={"label": "x"}).json()["api_key"]
    dump = str(main.accounts.db.execute("SELECT hash,prefix FROM keys").fetchall())
    assert k not in dump and k[9:] not in dump


def test_search_shape_and_charge(c, key):
    r = c.post("/v1/search", json={"query": "khách sạn", "limit": 3}, headers=key)
    b = r.json()
    assert len(b["results"]) == 3 and b["request_id"] == r.headers["x-request-id"]
    p = b["results"][0]
    assert p["sources"][0]["updated"] and 8 < p["location"]["lat"] < 24
    assert c.get("/v1/usage", headers=key).json()["used"] == 1


@pytest.mark.parametrize("radius", [300, 2000, 20000])
def test_radius_is_strict(c, key, radius):
    r = c.post("/v1/search", json={"lat": 10.7725, "lng": 106.698, "radius_m": radius, "limit": 50}, headers=key).json()
    assert all(p["distance_m"] <= radius for p in r["results"])


def test_bbox_is_strict_even_when_query_names_another_area(c, key):
    box = [21.0, 105.8, 21.06, 105.88]
    for q in ("", "spa", "spa Đà Nẵng", "cà phê gần chợ Bến Thành"):
        for p in c.post("/v1/search", json={"query": q, "bbox": box, "limit": 50}, headers=key).json()["results"]:
            assert box[0] <= p["location"]["lat"] <= box[2] and box[1] <= p["location"]["lng"] <= box[3]


def test_accents_do_not_matter(c, key):
    a, b = (c.post("/v1/search", json={"query": q}, headers=key).json()["results"] for q in ("khách sạn Đà Nẵng", "khach san da nang"))
    assert a and [x["id"] for x in a] == [x["id"] for x in b]


@pytest.mark.parametrize("body", [{}, {"query": "x" * 301}, {"query": "a", "lat": 1}, {"query": "a", "limit": 51}, {"query": "a", "radius_m": 5}, {"query": "a", "nope": 1},
                                  {"query": "a", "bbox": [2, 2, 1, 1]}, {"query": "a", "lat": 91, "lng": 0}])
def test_bad_search(c, key, body):
    r = c.post("/v1/search", json=body, headers=key)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"
    assert c.get("/v1/usage", headers=key).json()["used"] == 0


@pytest.mark.parametrize("q", ['"', "'; DROP TABLE places;--", "a AND OR NOT", "name:*", "NEAR(", "(((", "🙂", "日本", "%", "   gần   ", "ở", "near me", "\x00", "-", "đ", "in in in"])
def test_hostile_queries_do_not_break(c, key, q):
    assert c.post("/v1/search", json={"query": q}, headers=key).status_code in (200, 422)
    assert c.post("/v1/validate", json={"name": q, "address": q}, headers=key).status_code in (200, 422)


def test_validate_and_enrich(c, key):
    p = rec()
    v = c.post("/v1/validate", json={"name": p["name"], "address": p["address"], "lat": p["lat"], "lng": p["lng"]}, headers=key).json()
    assert v["status"] == "likely_open" and v["place"]["id"] == p["id"] and "record_matched" in v["reasons"]
    e = c.post("/v1/enrich", json={"name": p["name"], "lat": p["lat"], "lng": p["lng"], "attributes": ["coordinates", "phone"]}, headers=key).json()
    assert e["matched"] and e["attributes"]["coordinates"]["value"] == {"lat": p["lat"], "lng": p["lng"]}
    assert set(e["attributes"]) | set(e["missing"]) == {"coordinates", "phone"}


def test_no_match_is_free_to_enrich(c, key):
    body = {"name": "Zyxwqa Plombir Kvartz", "address": "999 Nowhere"}
    assert c.post("/v1/validate", json=body, headers=key).json()["status"] == "not_found"
    e = c.post("/v1/enrich", json=body, headers=key).json()
    assert not e["matched"] and e["attributes"] == {}
    assert c.get("/v1/usage", headers=key).json()["used"] == 1


def test_validate_needs_a_place(c, key):
    assert c.post("/v1/validate", json={"name": "Spa"}, headers=key).status_code == 422


def test_place_lookup_and_reissued_id(c, key):
    p = rec()
    assert c.get("/v1/places/" + p["id"], headers=key).json()["place"]["name"] == p["name"]
    assert c.get("/v1/places/none", headers=key).status_code == 404
    alias = main.engine.db.execute("SELECT * FROM aliases LIMIT 1").fetchone()
    if not alias:
        pytest.skip("the sample has no re-issued ID")
    old, new = alias
    r = c.get("/v1/places/" + old, headers=key).json()
    assert r["place"]["id"] == new and r["redirected_from"] == old


def test_changes_paging(c, key):
    a = c.get("/v1/changes?type=added&limit=3", headers=key).json()
    b = c.get(f"/v1/changes?type=added&limit=3&cursor={a['next_cursor']}", headers=key).json()
    assert len(a["changes"]) == len(b["changes"]) == 3 and not {x["place_id"] for x in a["changes"]} & {x["place_id"] for x in b["changes"]}
    assert c.get("/v1/changes?type=nope", headers=key).status_code == 422


def test_dropped_places_stay_out_of_search(c, key):
    n, name, lat, lng = main.engine.db.execute("SELECT id,name,lat,lng FROM places WHERE dropped=1 AND confidence>.6 LIMIT 1").fetchone()
    r = c.post("/v1/search", json={"query": name, "lat": lat, "lng": lng, "radius_m": 100, "limit": 50}, headers=key).json()
    assert n not in {p["id"] for p in r["results"]}
    v = c.post("/v1/validate", json={"name": name, "lat": lat, "lng": lng}, headers=key).json()
    assert v["status"] == "unknown" and "dropped_from_latest_release" in v["reasons"]


def test_credits_hold_under_concurrency(c):
    kid, k = main.accounts.create_key("c", monthly=10)
    row, got = {"id": kid, "monthly": 10}, []

    def hit():
        try:
            main.accounts.charge(row, 1)
            got.append(1)
        except A.Refused as e:
            assert e.status == 402
    ts = [threading.Thread(target=hit) for _ in range(40)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert len(got) == 10 and main.accounts.used(kid)[0] == 10
    r = c.post("/v1/search", json={"query": "spa"}, headers={"x-api-key": k})
    assert r.status_code == 402


def test_rate_limit(c, key):
    codes = [c.get("/v1/usage", headers=key) for _ in range(40)]
    lim = [r for r in codes if r.status_code == 429]
    assert lim and int(lim[0].headers["retry-after"]) >= 1


def wait(c, key, jid):
    for _ in range(200):
        j = c.get("/v1/jobs/" + jid, headers=key)
        if j.status_code == 200 and j.json()["status"] == "completed":
            return j.json()
        time.sleep(0.3)
    raise AssertionError("job did not finish")


def test_csv_job_roundtrip_and_isolation(c, key):
    p = rec()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "address", "latitude", "longitude", "extra"])
    w.writerow([p["name"], p["address"], p["lat"], p["lng"], "ignored"])
    w.writerow(["=HYPERLINK(1)", "999 Nowhere", "", "", ""])
    r = c.post("/v1/jobs?kind=enrich", content=buf.getvalue().encode(), headers={**key, "content-type": "text/csv"})
    assert r.status_code == 202, r.text
    j = wait(c, key, r.json()["id"])
    assert j["done"] == 2 and j["credits"] == 1
    assert c.get("/v1/usage", headers=key).json()["used"] == 1
    out = list(csv.DictReader(io.StringIO(c.get(f"/v1/jobs/{j['id']}/results?format=csv", headers=key).content.decode("utf-8-sig"))))
    assert out[0]["place_id"] == p["id"] and out[1]["status"] == "not_found" and out[1]["name"].startswith("'=")
    assert out[1]["lat"] == "" and out[0]["found_phone"][:1] != "'"
    assert len(c.get(f"/v1/jobs/{j['id']}/results", headers=key).json()["results"]) == 2
    other = {"x-api-key": main.accounts.create_key()[1]}
    assert c.get("/v1/jobs/" + j["id"], headers=other).status_code == 404
    assert c.get(f"/v1/jobs/{j['id']}/results", headers=other).status_code == 404


@pytest.mark.parametrize("raw,code", [(b"foo\n1", "invalid_csv"), (b"name,address\n", "invalid_csv"), (b"name,address\nA,", "invalid_row"), (b"name,lat,lng\nA,x,1", "invalid_row"), (b"name,address\n\xff,b", "invalid_csv"),
                                      (b"name,address\n" + b"a,b\n" * 10001, "too_many_rows")])
def test_bad_csv(c, key, raw, code):
    r = c.post("/v1/jobs?kind=validate", content=raw, headers={**key, "content-type": "text/csv"})
    assert r.status_code == 422 and r.json()["error"]["code"] == code


def test_job_survives_restart_without_double_charge(tmp_path):
    acc = A.Accounts(tmp_path / "a.db")
    kid, _ = acc.create_key(monthly=1000)
    key = {"id": kid, "monthly": 1000}
    jid = acc.create_job(key, "validate", [{"name": f"x{i}", "address": "y"} for i in range(230)], {})

    class Eng:
        calls = 0

        def validate(self, **k):
            Eng.calls += 1
            return {"status": "not_found"}
    n = iter(range(99))
    acc.work(Eng(), stop=lambda: next(n) >= 2)       # "crash" after two batches
    assert acc.job(key, jid)["done"] == 100
    acc.db.execute("UPDATE jobs SET lease=0")
    acc2 = A.Accounts(tmp_path / "a.db")
    assert acc2.work(Eng())
    j = acc2.job(key, jid)
    assert (j["status"], j["done"], j["credits"], Eng.calls) == ("completed", 230, 230, 230) and acc2.used(kid)[0] == 230


def test_old_jobs_are_deleted(tmp_path):
    acc = A.Accounts(tmp_path / "a.db")
    kid, _ = acc.create_key()
    acc.create_job({"id": kid, "monthly": 10}, "validate", [{"name": "a"}], {})
    acc.db.execute("UPDATE jobs SET created=created-8*86400")
    acc.sweep()
    assert acc.db.execute("SELECT (SELECT count(*) FROM jobs)+(SELECT count(*) FROM job_rows)").fetchone()[0] == 0


def test_mcp(c, key):
    call = lambda m, p=None, i=1: c.post("/mcp", json={"jsonrpc": "2.0", "id": i, "method": m, "params": p or {}}, headers=key)
    assert call("initialize", {"protocolVersion": "2025-06-18"}).json()["result"]["serverInfo"]["name"] == "toado"
    assert c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=key).status_code == 202
    assert {t["name"] for t in call("tools/list").json()["result"]["tools"]} == {"search_places", "validate_place", "enrich_place", "describe_site"}
    r = call("tools/call", {"name": "search_places", "arguments": {"query": "spa", "limit": 2}}).json()["result"]
    assert len(r["structuredContent"]["results"]) == 2
    assert call("tools/call", {"name": "search_places", "arguments": {"limit": 999}}).json()["result"]["isError"]
    assert call("nope").json()["error"]["code"] == -32601
    assert c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401


def test_site_and_headers(c):
    for u in ("/", "/playground", "/docs", "/bulk", "/llms.txt", "/openapi.json", "/healthz", "/tiles/6/50/29.png"):
        r = c.get(u)
        assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"], u
    assert c.get("/nope", headers={"accept": "text/html"}).status_code == 404
    assert "error" in c.get("/nope").json()
    assert "{BASE}" not in c.get("/llms.txt").text
    for f in ROOT.glob("web/*.html"):
        assert not re.search(r"<script(?! src)", f.read_text()), "inline scripts are blocked by the CSP"


def test_large_body(c, key):
    assert c.post("/v1/jobs?kind=validate", content=b"a" * 5_000_001, headers={**key, "content-type": "text/csv"}).status_code == 413


def test_docs_examples_run(c, key):
    html = (ROOT / "web/docs.html").read_text()
    posts = re.findall(r'data-run="([^"]+)">.*?-d \'(.*?)\'</pre>', html, re.S)
    assert len(posts) == 4
    for path, body in posts:
        assert c.post(path, content=body.encode(), headers={**key, "content-type": "application/json"}).status_code == 200
    for path in re.findall(r'data-get="([^"]+)"', html):
        assert c.get(path.replace("&amp;", "&"), headers=key).status_code == 200


def test_demo_is_limited(c):
    codes = {c.post("/demo/search", json={"query": "spa", "limit": 1}).status_code for _ in range(45)}
    assert codes == {200, 429}


def test_site_fields_are_sourced(c, key):
    r = c.post("/v1/site", json={"lat": 10.7725, "lng": 106.698}, headers=key).json()
    f = r["fields"]
    assert f["ward"]["value"] == "Phường Bến Thành" and f["province"]["value"] == "Thành phố Hồ Chí Minh"
    assert 0 < f["elevation"]["value"] < 60 and f["elevation"]["unit"] == "m"
    assert f["land_cover"]["value"] == "urban"
    assert f["nearest_waterway"]["value"]["distance_m"] < 3000
    for v in f.values():
        assert v["source"] and v["status"] in ("ok", "absent") and (v["status"] == "ok" or (v["value"] is None and v["note"]))
    assert c.get("/v1/usage", headers=key).json()["used"] == 1


def test_site_groups_and_place_id(c, key):
    pid = c.post("/v1/search", json={"lat": 10.7725, "lng": 106.698, "radius_m": 3000, "limit": 1}, headers=key).json()["results"][0]["id"]
    r = c.post("/v1/site", json={"place_id": pid, "groups": ["terrain"]}, headers=key).json()
    assert set(r["fields"]) == {"elevation", "height_above_surroundings", "relief_300m"} and r["location"]["place"]["id"] == pid


@pytest.mark.parametrize("body,code", [({"lat": 48.85, "lng": 2.35}, 422), ({"lat": 11.5564, "lng": 104.9282}, 422), ({}, 422), ({"lat": 10.7}, 422), ({"lat": 10.7, "lng": 106.7, "place": "x"}, 422), ({"place_id": "none"}, 404),
                                       ({"place": "zzqx plombir kvartz"}, 404), ({"lat": 10.7, "lng": 106.7, "groups": ["nope"]}, 422)])
def test_site_refusals_are_free(c, key, body, code):
    assert c.post("/v1/site", json=body, headers=key).status_code == code
    assert c.get("/v1/usage", headers=key).json()["used"] == 0


def test_nearest_distance_matches_brute_force(c):
    import shapely
    import shapely.ops
    s = main.sites
    for lat, lng in ((10.7725, 106.698), (10.85, 106.60), (10.60, 106.90)):
        got = s.nearest("substation", lat, lng, 50000)[1]
        best = min(T.distance_m(lat, lng, *reversed(shapely.ops.nearest_points(shapely.Point(lng, lat), shapely.from_wkb(g))[1].coords[0]))
                   for (g,) in s.db.execute("SELECT geom FROM features WHERE kind='substation'"))
        assert abs(got - best) < max(5, best * 0.01)


@pytest.mark.parametrize("body", [{"query": "coffee", "lat": 40.7, "lng": -74.0}, {"query": "cafe", "lat": -33.9, "lng": 18.4, "radius_m": 500},
                                  {"query": "cafe", "bbox": [-10, -20, -5, -10]}])
def test_search_far_from_vietnam_is_empty_not_an_error(c, key, body):
    r = c.post("/v1/search", json=body, headers=key)
    assert r.status_code == 200 and r.json()["results"] == []


def test_validate_far_from_vietnam_is_not_found(c, key):
    r = c.post("/v1/validate", json={"name": "Highlands Coffee", "lat": -33.9, "lng": -70.6}, headers=key)
    assert r.status_code == 200 and r.json()["status"] == "not_found"


def test_unknown_province_is_refused_and_free(c, key):
    r = c.post("/v1/search", json={"province": "Ha Nooi", "categories": ["hotel"]}, headers=key)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_province"
    assert c.get("/v1/usage", headers=key).json()["used"] == 0
    ok = c.post("/v1/search", json={"province": "Hồ Chí Minh", "categories": ["hotel"]}, headers=key).json()
    assert ok["results"] and all("Hồ Chí Minh" in x["address"]["province"] for x in ok["results"])


def test_search_by_house_number_and_street(c, key):
    seed = next(x for x in c.post("/v1/search", json={"query": "cafe", "lat": 10.7725, "lng": 106.698, "radius_m": 5000, "limit": 50}, headers=key).json()["results"]
                if re.match(r"\d+/\d+ ", x["address"]["street"] or ""))
    r = c.post("/v1/search", json={"query": seed["address"]["street"]}, headers=key).json()
    assert not r["relaxed"] and seed["address"]["street"] in [x["address"]["street"] for x in r["results"]]


def test_site_accepts_an_area_name_and_rejects_empty_id(c, key):
    r = c.post("/v1/site", json={"place": "Quận 1", "groups": ["admin"]}, headers=key)
    assert r.status_code == 200 and r.json()["location"]["resolved_by"] == "area" and "Hồ Chí Minh" in r.json()["fields"]["province"]["value"]
    assert c.post("/v1/site", json={"place_id": ""}, headers=key).status_code == 422


def test_ipv6_clients_are_limited_by_their_64():
    class R:
        def __init__(self, h):
            self.client = type("C", (), {"host": h})
    assert main.ip(R("2001:db8:1:2::1")) == main.ip(R("2001:db8:1:2:ffff::9")) != main.ip(R("2001:db8:1:3::1"))
    assert main.ip(R("203.0.113.7")) != main.ip(R("203.0.113.8"))


def hotline_pair(e):
    """Two same-named places over 1.5 km apart that share a phone used by more than three places."""
    for key, _ in e.db.execute("SELECT key, count(*) FROM phones GROUP BY key HAVING count(*) > 3 ORDER BY 2 DESC LIMIT 300"):
        rows = e.fetch([x[0] for x in e.db.execute("SELECT n FROM phones WHERE key=? ORDER BY n", (key,))])
        for a in rows[:20]:
            for b in rows:
                if b["n"] > a["n"] and not b["dropped"] and T.fold_name(a["name"]) and T.fold_name(a["name"]) == T.fold_name(b["name"]) and T.distance_m(a["lat"], a["lng"], b["lat"], b["lng"]) > 1500:
                    return key, a, b


def test_shared_hotline_does_not_pick_a_branch_elsewhere():
    e = main.engine
    found = hotline_pair(e)
    if not found:
        pytest.skip("the sample has no chain with a shared hotline")
    key, a, b = found
    assert e.match(b["name"], lat=b["lat"], lng=b["lng"], phone="0" + key)[1]["id"] == b["id"]
    assert e.match(a["name"], lat=a["lat"] + 0.5, lng=a["lng"], phone="0" + key)[0] < 0.68


# ---------- billing ----------
import hashlib
import hmac
import http.server
import json

from app import billing, verify


def ls_order(key_id, order="1001", event="order_created", status="paid", variant=111, secret="whsec_test"):
    raw = json.dumps({"meta": {"event_name": event, "custom_data": {"key_id": key_id}},
                      "data": {"id": order, "attributes": {"status": status, "total": 1900, "currency": "USD", "first_order_item": {"variant_id": variant, "quantity": 1}}}}).encode()
    return raw, {"x-signature": hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), "content-type": "application/json"}


def kid_of(c, key):
    return c.get("/v1/usage", headers=key).json()["key_id"]


def test_purchase_credits_the_key_once(c, key):
    kid = kid_of(c, key)
    url = c.post("/v1/billing/checkout", json={"pack": "starter"}, headers=key).json()["url"]
    assert url.endswith("[key_id]=" + kid) and c.post("/v1/billing/checkout", json={"pack": "nope"}, headers=key).status_code == 404
    raw, h = ls_order(kid, "2001")
    assert c.post("/webhooks/billing", content=raw, headers=h).json()["outcome"] == "added"
    assert c.post("/webhooks/billing", content=raw, headers=h).json()["outcome"] == "duplicate"
    u = c.get("/v1/usage", headers=key).json()
    assert u["purchased_balance"] == 10000 and u["purchases"][0]["pack"] == "starter" and u["purchases"][0]["amount"] == 1900


def test_webhook_needs_a_valid_signature(c, key):
    kid = kid_of(c, key)
    raw, h = ls_order(kid, "2002", secret="wrong")
    assert c.post("/webhooks/billing", content=raw, headers=h).status_code == 401
    raw, h = ls_order(kid, "2002")
    assert c.post("/webhooks/billing", content=raw + b" ", headers=h).status_code == 401
    assert c.post("/webhooks/billing", content=raw, headers={"content-type": "application/json"}).status_code == 401
    assert c.get("/v1/usage", headers=key).json()["purchased_balance"] == 0


def test_webhook_odd_orders_are_acknowledged_but_not_credited(c, key):
    kid = kid_of(c, key)
    for args, want in (((kid, "2003"), "ignored"), (("key_missing", "2004"), "unknown_key"), ((kid, "2005"), "unknown_product")):
        raw, h = ls_order(*args, status="pending" if want == "ignored" else "paid", variant=999 if want == "unknown_product" else 111)
        r = c.post("/webhooks/billing", content=raw, headers=h)
        assert r.status_code == 200 and r.json()["outcome"] == want
    assert c.get("/v1/usage", headers=key).json()["purchased_balance"] == 0


def test_free_credits_first_then_purchased_and_refunds_go_back(c):
    kid, k = main.accounts.create_key("small", monthly=2)
    key = {"x-api-key": k}
    assert c.post("/v1/search", json={"query": "cafe"}, headers=key).status_code == 200
    assert c.post("/v1/search", json={"query": "cafe"}, headers=key).status_code == 200
    r = c.post("/v1/search", json={"query": "cafe"}, headers=key)
    assert r.status_code == 402 and "pricing" in r.json()["error"]["message"]
    assert main.accounts.add_purchase("t_1", kid, "manual", "manual", 5) == "added"
    assert c.post("/v1/search", json={"query": "cafe"}, headers=key).status_code == 200
    assert c.post("/v1/search", json={"province": "Nowhere"}, headers=key).status_code == 422       # refused: goes back to the balance
    assert c.post("/v1/enrich", json={"name": "Zzqx Plombir", "address": "1 Nowhere"}, headers=key).json()["matched"] is False
    u = c.get("/v1/usage", headers=key).json()
    assert (u["remaining"], u["purchased_balance"], u["purchased_used_this_month"]) == (0, 4, 1)


def test_refunded_order_takes_unused_credits_back(c, key):
    kid = kid_of(c, key)
    raw, h = ls_order(kid, "2006")
    c.post("/webhooks/billing", content=raw, headers=h)
    raw, h = ls_order(kid, "2006", event="order_refunded", status="refunded")
    assert c.post("/webhooks/billing", content=raw, headers=h).json()["outcome"] == "refunded"
    assert c.post("/webhooks/billing", content=raw, headers=h).json()["outcome"] == "duplicate"
    u = c.get("/v1/usage", headers=key).json()
    assert u["purchased_balance"] == 0 and u["purchases"][0]["refunded_at"]


def test_bulk_job_paid_from_balance_refunds_to_balance(c):
    kid, k = main.accounts.create_key("bulk", monthly=1)
    key = {"x-api-key": k}
    main.accounts.add_purchase("t_2", kid, "manual", "manual", 10)
    rows = [{"name": "Zzqx Plombir Kvartz", "address": "1 Nowhere"}, {"name": rec()["name"], "address": rec()["address"]}]
    j = c.post("/v1/jobs", json={"kind": "enrich", "rows": rows}, headers=key).json()
    for _ in range(100):
        if c.get("/v1/jobs/" + j["id"], headers=key).json()["status"] == "completed":
            break
        time.sleep(0.1)
    u = c.get("/v1/usage", headers=key).json()
    assert u["purchased_balance"] == 9 and u["purchased_used_this_month"] == 1 and u["remaining"] == 1


def test_paddle_signature_and_events():
    body = json.dumps({"event_type": "transaction.completed", "data": {"id": "txn_1", "custom_data": {"key_id": "key_x"}, "currency_code": "USD",
                                                                       "items": [{"price": {"id": "pri_1"}, "quantity": 2}], "details": {"totals": {"grand_total": "3800"}}}}).encode()
    sig = lambda ts, raw: {"paddle-signature": f"ts={ts};h1=" + hmac.new(b"s", f"{ts}:".encode() + raw, hashlib.sha256).hexdigest()}
    ev = billing.paddle(sig(1000, body), body, "s", now=1100)
    assert (ev.kind, ev.id, ev.key_id, ev.product, ev.quantity, ev.amount) == ("paid", "pd_txn_1", "key_x", "pri_1", 2, 3800)
    for headers, raw, now in ((sig(1000, body), body, 2000), (sig(1000, body), body + b" ", 1100), ({}, body, 1100)):      # stale, altered, unsigned
        with pytest.raises(billing.BadSignature):
            billing.paddle(headers, raw, "s", now=now)
    refund = json.dumps({"event_type": "adjustment.updated", "data": {"action": "refund", "status": "approved", "transaction_id": "txn_1"}}).encode()
    assert billing.paddle(sig(1000, refund), refund, "s", now=1000).id == "pd_txn_1"


def test_key_rotation_keeps_the_account(c, key):
    kid = kid_of(c, key)
    new = c.post("/v1/keys/rotate", headers=key).json()["api_key"]
    assert c.get("/v1/usage", headers=key).status_code == 401
    assert c.get("/v1/usage", headers={"x-api-key": new}).json()["key_id"] == kid


def test_old_account_database_is_upgraded():
    path = tempfile.mktemp(suffix=".db")
    import sqlite3
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE keys(id TEXT PRIMARY KEY, hash TEXT UNIQUE NOT NULL, prefix TEXT NOT NULL, label TEXT, monthly INTEGER NOT NULL, created REAL NOT NULL, revoked REAL);
      CREATE TABLE usage(key_id TEXT, month TEXT, credits INTEGER NOT NULL, requests INTEGER NOT NULL, PRIMARY KEY(key_id, month));
      INSERT INTO keys VALUES('key_old','h','td_x',NULL,1000,0,NULL); INSERT INTO usage VALUES('key_old','%s',7,7);""" % A.month())
    db.close()
    a = A.Accounts(path)
    assert a.charge({"id": "key_old", "monthly": 1000}, 1) == "monthly" and a.used("key_old") == (8, 8, 0) and a.balance("key_old") == 0


def test_pages_and_legal_drafts(c):
    for path in ("/pricing", "/dashboard", "/terms", "/privacy"):
        r = c.get(path)
        assert r.status_code == 200 and "<h1>" in r.text
    assert "Draft." in c.get("/terms").text and "{OPERATOR}" not in c.get("/privacy").text
    assert c.get("/v1/billing/packs").json()["enabled"] is True


# ---------- live verification ----------
PAGES = {"/": (200, "<html><head><title>Phở Thìn Lò Đúc</title><script>var x='ngừng hoạt động'</script></head><body>Phở Thìn, 13 Lò Đúc. Gọi 024 3821 2709</body></html>"),
         "/closed": (200, "<title>Quán Cũ</title><body>Quán Cũ đã ngừng hoạt động từ tháng 6.</body>"),
         "/parked": (200, "<title>quancu.vn</title><body>This domain is for sale. Buy this domain today.</body>"),
         "/old": (301, "/"), "/gone/page": (404, "nope"), "/secret": (200, "hidden"), "/loop": (302, "/loop"), "/away": (302, "http://169.254.169.254/latest/meta-data"),
         "/robots.txt": (200, "User-agent: ToadoVerifier\nDisallow: /secret\n")}


@pytest.fixture(scope="module")
def web():
    class H(http.server.BaseHTTPRequestHandler):
        hits = []

        def do_GET(self):
            H.hits.append(self.path)
            status, body = PAGES.get(self.path, (404, "missing"))
            self.send_response(status)
            if status in (301, 302):
                self.send_header("Location", body)
                body = ""
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://localhost.test-toado.invalid:{s.server_port}", H
    s.shutdown()


@pytest.fixture
def local(web, monkeypatch):
    """Resolve the test host to this machine, and let the verifier reach it."""
    real = verify.socket.getaddrinfo
    monkeypatch.setattr(verify.socket, "getaddrinfo", lambda h, *a, **k: real("127.0.0.1" if h.endswith(".invalid") else h, *a, **k))
    return web[0]


def test_fetch_reads_a_live_page(local):
    p = verify.fetch(local + "/old", allow_private=True)
    assert p["result"] == "live" and p["title"] == "Phở Thìn Lò Đúc" and not p["closed_notice"] and "pho thin" in p["text"]
    s = verify.signals({"name": "Phở Thìn", "phones": ["+842438212709"]}, p)
    assert s["names_business"] and s["phone_on_page"] and not s["moved_to_other_site"]
    assert not verify.signals({"name": "Bún Chả Hương Liên", "phones": []}, p)["names_business"]


@pytest.mark.parametrize("path,result", [("/closed", "live"), ("/parked", "parked"), ("/gone/page", "live"), ("/secret", "blocked"), ("/loop", "unreachable"), ("/away", "refused")])
def test_fetch_outcomes(local, path, result):
    p = verify.fetch(local + path, allow_private=path != "/away")
    assert p["result"] == result
    if path == "/closed":
        assert p["closed_notice"]
    if path == "/gone/page":
        assert p["page_moved"]


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://10.0.0.5/", "http://169.254.169.254/latest", "http://[::1]/", "http://localhost/", "https://192.168.1.1/",
                                 "http://example.com:8080/", "ftp://example.com/", "http://0.0.0.0/", "http://[::ffff:127.0.0.1]/", "http://2130706433/"])
def test_private_and_odd_addresses_are_never_fetched(url):
    with pytest.raises(verify.Refusal) as e:
        verify.get(url, time.monotonic() + 3)
    assert e.value.result in ("refused", "domain_gone", "unreachable") and e.value.why != "connection"


def test_redirect_to_a_private_address_is_refused(local, web, monkeypatch):
    real, asked = verify.resolve, []

    def only_the_test_host(host, port, allow_private):
        asked.append(host)
        return real(host, port, host.endswith(".invalid"))
    monkeypatch.setattr(verify, "resolve", only_the_test_host)
    web[1].hits.clear()
    p = verify.fetch(local + "/away", allow_private=True)
    assert p["result"] == "refused" and p["why"] == "private address" and asked[-1] == "169.254.169.254" and "/away" in web[1].hits


@pytest.mark.parametrize("url,ok", [("https://www.phothin.vn/menu", True), ("https://www.facebook.com/phothin", False), ("https://shopee.vn/x", False), ("http://user:pw@a.vn/", False),
                                    ("javascript:alert(1)", False), ("https://phothin.blogspot.com", False), ("http://nodot/", False)])
def test_only_a_business_own_site_is_checkable(url, ok):
    assert bool(verify.checkable(url)) is ok


def test_validate_with_verify_charges_and_caches(c, key, local, web, monkeypatch):
    monkeypatch.setattr(main, "verifier", verify.Verifier(main.accounts, allow_private=True))
    p = rec()
    real = main.engine.validate

    def with_site(**kw):
        r = real(**kw)
        if r["place"]:
            r["place"]["websites"], r["place"]["name"] = [local + "/", "https://facebook.com/x"], "Phở Thìn"
        return r
    monkeypatch.setattr(main.engine, "validate", with_site)
    body = {"name": p["name"], "address": p["address"], "verify": True}
    web[1].hits.clear()
    r = c.post("/v1/validate", json=body, headers=key).json()
    assert r["verification"]["result"] == "live" and r["verification"]["signals"]["names_business"] and "website_live_and_names_business" in r["reasons"]
    assert c.get("/v1/usage", headers=key).json()["used"] == 3
    first = len(web[1].hits)
    c.post("/v1/validate", json=body, headers=key)
    assert len(web[1].hits) == first and c.get("/v1/usage", headers=key).json()["used"] == 6      # reused, not fetched again
    c.post("/v1/validate", json={**body, "verify": False}, headers=key)
    assert c.get("/v1/usage", headers=key).json()["used"] == 7


def test_verify_without_a_checkable_site_costs_one(c, key, monkeypatch):
    p = rec()
    real = main.engine.validate

    def social_only(**kw):
        r = real(**kw)
        if r["place"]:
            r["place"]["websites"] = ["https://facebook.com/x"]
        return r
    monkeypatch.setattr(main.engine, "validate", social_only)
    r = c.post("/v1/validate", json={"name": p["name"], "address": p["address"], "verify": True}, headers=key).json()
    assert r["verification"]["result"] == "not_checkable" and c.get("/v1/usage", headers=key).json()["used"] == 1
    r = c.post("/v1/validate", json={"name": "Zzqx Plombir Kvartz", "address": "1 Nowhere", "verify": True}, headers=key).json()
    assert r["status"] == "not_found" and "verification" not in r and c.get("/v1/usage", headers=key).json()["used"] == 2


@pytest.mark.parametrize("status,check,want,reason", [
    ("likely_open", {"result": "domain_gone"}, "unknown", "website_gone"),
    ("likely_open", {"result": "parked"}, "unknown", "website_gone"),
    ("likely_open", {"result": "live", "signals": {"closed_notice": True, "names_business": True, "phone_on_page": False, "moved_to_other_site": False}}, "unknown", "website_has_closed_notice"),
    ("unknown", {"result": "live", "signals": {"closed_notice": False, "names_business": True, "phone_on_page": False, "moved_to_other_site": False}}, "likely_open", "website_live_and_names_business"),
    ("unknown", {"result": "live", "signals": {"closed_notice": False, "names_business": False, "phone_on_page": False, "moved_to_other_site": False}}, "unknown", "website_live_but_does_not_name_business"),
    ("unknown", {"result": "live", "signals": {"closed_notice": False, "names_business": True, "phone_on_page": False, "moved_to_other_site": True}}, "unknown", "website_live_but_does_not_name_business"),
    ("closed", {"result": "live", "signals": {"closed_notice": False, "names_business": True, "phone_on_page": True, "moved_to_other_site": False}}, "closed", "website_live_and_names_business"),
    ("likely_open", {"result": "unreachable"}, "likely_open", None), ("likely_open", {"result": "page_missing"}, "likely_open", "website_page_missing")])
def test_how_a_website_check_changes_the_status(status, check, want, reason):
    v = verify.apply({"status": status, "reasons": ["record_matched"]}, check)
    assert v["status"] == want and (reason is None or reason in v["reasons"])


def test_dropped_place_is_not_revived_by_its_website():
    live = {"result": "live", "signals": {"closed_notice": False, "names_business": True, "phone_on_page": False, "moved_to_other_site": False}}
    assert verify.apply({"status": "unknown", "reasons": ["dropped_from_latest_release"]}, live)["status"] == "unknown"


def test_broken_dns_is_not_read_as_a_dead_domain(monkeypatch):
    def no_dns(*a, **k):
        raise verify.socket.gaierror(verify.socket.EAI_NONAME, "nope")
    monkeypatch.setattr(verify.socket, "getaddrinfo", no_dns)
    monkeypatch.setattr(verify, "_dns", [0.0, True])
    assert verify.fetch("https://some-shop.vn/")["result"] == "unreachable"
    monkeypatch.setattr(verify, "_dns", [time.time(), True])       # lookups work, this one name does not exist
    assert verify.fetch("https://some-shop.vn/")["result"] == "domain_gone"


def test_a_site_that_was_down_is_retried_next_day(local, monkeypatch):
    v = verify.Verifier(main.accounts, fetcher=lambda u, p: {"result": "unreachable"})
    place = {"name": "X", "websites": ["https://down-shop.vn/"], "phones": []}
    v.check(place)
    assert v.check(place, live=False)["result"] == "unreachable"
    main.accounts.db.execute("UPDATE checks SET at=at-2*86400 WHERE url='https://down-shop.vn/'")
    assert v.check(place, live=False)["result"] == "not_checked"
