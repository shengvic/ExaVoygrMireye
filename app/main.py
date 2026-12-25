"""HTTP API, MCP endpoint and website."""
import csv
import hashlib
import html
import ipaddress
import io
import json
import logging
import os
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool as pool
from starlette.exceptions import HTTPException

from . import billing, verify
from .accounts import ANON_BURST, ANON_RATE, FREE_CREDITS, Accounts, Refused
from .engine import Engine, UnknownProvince
from .site import GROUPS, Site
from .tiles import Tiles

VERSION = "1.2.0"
ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("TOADO_DATA", ROOT / "data"))
PLACES = Path(os.environ.get("TOADO_PLACES", DATA / "places.db"))
SITE = os.environ.get("TOADO_SITE", str(PLACES.with_name("site")))
MAX_BODY = 5_000_000
MAX_ROWS = 10_000
log = logging.getLogger("toado")
engine: Engine = None
accounts: Accounts = None
tiles: Tiles = None
sites: Site = None
verifier: verify.Verifier = None
_stop = threading.Event()


def worker():
    swept = 0
    while not _stop.is_set():
        try:
            if time.time() - swept > 3600:
                accounts.sweep()
                swept = time.time()
            if accounts.work(engine, _stop.is_set):
                continue
        except Exception:
            log.exception("job worker error")
        _stop.wait(1)


def warm():
    """Read the data files once so the first requests after a start do not wait for a cold disk."""
    for p in (PLACES, *(Path(SITE + x) for x in (".db", ".elev.npy", ".cover.npy"))):
        with open(p, "rb", buffering=0) as f:
            while not _stop.is_set() and f.read(1 << 22):
                pass


@asynccontextmanager
async def lifespan(_):
    global engine, accounts, tiles, sites, verifier
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    engine = Engine(PLACES)
    accounts = Accounts(os.environ.get("TOADO_APP_DB", DATA / "app.db"))
    tiles = Tiles(PLACES.with_suffix(".points.npy"))
    sites = Site(SITE, engine)
    verifier = verify.Verifier(accounts)
    threading.Thread(target=warm, daemon=True).start()
    _stop.clear()
    t = threading.Thread(target=worker, daemon=True)
    t.start()
    yield
    _stop.set()
    t.join(10)


app = FastAPI(title="Toado API", version=VERSION, docs_url=None, redoc_url=None, lifespan=lifespan,
              description="Search, validate and enrich places in Vietnam. Built for AI agents.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"], expose_headers=["x-request-id", "retry-after"])

CSP = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


@app.middleware("http")
async def envelope(request: Request, call_next):
    rid = "req_" + uuid.uuid4().hex[:20]
    request.state.rid = rid
    t = time.perf_counter()
    try:
        size = int(request.headers.get("content-length") or 0)
    except ValueError:
        size = MAX_BODY + 1
    if size > MAX_BODY or (request.method == "POST" and "content-length" not in request.headers and "transfer-encoding" in request.headers):
        res = fail(rid, 413, "body_too_large", "Send at most 5 MB with a Content-Length header.")
    else:
        try:
            res = await call_next(request)
        except Exception:
            log.exception("%s failed", rid)
            res = fail(rid, 500, "internal_error", "Something went wrong on our side. The call was not charged.")
    res.headers.update({"x-request-id": rid, "x-content-type-options": "nosniff", "referrer-policy": "strict-origin-when-cross-origin",
                        "content-security-policy": CSP, "strict-transport-security": "max-age=31536000"})
    if not request.url.path.startswith(("/static", "/tiles")):
        log.info("%s %s %s %s %.0fms", rid, request.method, request.url.path, res.status_code, (time.perf_counter() - t) * 1000)
    return res


def fail(rid, status, code, message, headers=None):
    return JSONResponse({"error": {"code": code, "message": message}, "request_id": rid}, status, headers)


@app.exception_handler(Refused)
async def _(r: Request, e: Refused):
    return fail(r.state.rid, e.status, e.code, e.message, e.headers)


def explain(e):
    return "; ".join(f"{'.'.join(str(x) for x in d['loc'] if x not in ('body', 'query')) or 'body'}: {d['msg']}" for d in e.errors()[:5])


@app.exception_handler(RequestValidationError)
async def _(r: Request, e: RequestValidationError):
    return fail(r.state.rid, 422, "invalid_request", explain(e))


@app.exception_handler(HTTPException)
async def _(r: Request, e: HTTPException):
    if e.status_code == 404 and "text/html" in r.headers.get("accept", ""):
        return HTMLResponse((ROOT / "web/404.html").read_text(), 404)
    return fail(r.state.rid, e.status_code, {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "http_error"), str(e.detail), e.headers)


# ---------- models ----------
Lat = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Lng = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="after")
    def _pair(self):
        if (getattr(self, "lat", None) is None) != (getattr(self, "lng", None) is None):
            raise ValueError("lat and lng must be sent together")
        return self


class SearchIn(Strict):
    query: str = Field("", max_length=300, description="Plain language, Vietnamese or English. Accents optional.", examples=["cà phê gần chợ Bến Thành"])
    lat: Lat | None = None
    lng: Lng | None = None
    radius_m: float | None = Field(None, gt=0, le=50000, description="Strict limit around lat/lng.")
    bbox: tuple[Lat, Lng, Lat, Lng] | None = Field(None, description="[south, west, north, east], strict.")
    categories: list[str] | None = Field(None, max_length=10, description="Overrides categories read from the query. See GET /v1/categories.")
    province: str | None = Field(None, max_length=60)
    has: list[Literal["phone", "website", "email"]] = Field(default_factory=list, max_length=3)
    min_confidence: float = Field(0, ge=0, le=1)
    limit: int = Field(10, ge=1, le=50)
    offset: int = Field(0, ge=0, le=200)

    @model_validator(mode="after")
    def _some(self):
        if not self.query and self.lat is None and not self.bbox and not self.categories and not self.province:
            raise ValueError("send a query, lat/lng, bbox, categories or province")
        if self.radius_m and self.lat is None:
            raise ValueError("radius_m needs lat and lng")
        if self.bbox and (self.bbox[0] >= self.bbox[2] or self.bbox[1] >= self.bbox[3]):
            raise ValueError("bbox must be [south, west, north, east]")
        return self


class Record(Strict):
    name: str = Field(min_length=1, max_length=200, examples=["Highlands Coffee"])
    address: str | None = Field(None, max_length=300, examples=["Lê Lợi, Quận 1, TP.HCM"])
    lat: Lat | None = None
    lng: Lng | None = None
    phone: str | None = Field(None, max_length=40)

    @model_validator(mode="after")
    def _where(self):
        if not self.address and self.lat is None and not self.phone:
            raise ValueError("send an address, lat/lng or a phone along with the name")
        return self


Attr = Literal["phone", "website", "email", "socials", "category", "coordinates", "address", "brand"]


class EnrichIn(Record):
    attributes: list[Attr] | None = Field(None, min_length=1, max_length=8)


class SiteIn(Strict):
    lat: Lat | None = None
    lng: Lng | None = None
    place: str | None = Field(None, min_length=1, max_length=200, description="A landmark or place name, instead of lat/lng.", examples=["chợ Bến Thành"])
    place_id: str | None = Field(None, min_length=1, max_length=60)
    groups: list[Literal[GROUPS]] | None = Field(None, min_length=1, max_length=len(GROUPS), description="Leave out for all.")

    @model_validator(mode="after")
    def _one(self):
        if sum(x is not None for x in (self.lat, self.place, self.place_id)) != 1:
            raise ValueError("send exactly one of lat with lng, place, or place_id")
        return self


class ValidateIn(Record):
    verify: bool = Field(False, description="Also read the place's own website for signs that it is still there. Costs 2 more credits when a website was checked.")


class CheckoutIn(Strict):
    pack: str = Field(max_length=40)


class JobIn(Strict):
    kind: Literal["validate", "enrich"]
    rows: list[Record] = Field(min_length=1, max_length=MAX_ROWS)
    attributes: list[Attr] | None = Field(None, min_length=1, max_length=8)


class KeyIn(Strict):
    label: str | None = Field(None, max_length=60)


# ---------- auth ----------
def ip(request):
    host = request.client.host if request.client else "?"
    try:
        a = ipaddress.ip_address(host)
        if a.version == 6 and not a.ipv4_mapped:     # one subscriber holds a whole /64
            host = str(ipaddress.ip_network(f"{host}/64", strict=False).network_address)
    except ValueError:
        pass
    return hashlib.sha256(host.encode()).hexdigest()[:20]


def need_key(x_api_key: Annotated[str | None, Header(description="Your API key.")] = None, authorization: Annotated[str | None, Header(include_in_schema=False)] = None):
    raw = x_api_key or (authorization[7:] if (authorization or "").lower().startswith("bearer ") else None)
    k = accounts.auth(raw)
    accounts.limit(k["id"])
    return k


def anon(request: Request):
    accounts.limit("ip:" + ip(request), ANON_RATE, ANON_BURST)


Key = Annotated[dict, Depends(need_key)]


def paid(key, fn, free=lambda r: False, reserve=1, cost=None):
    """Reserve credits, run, and give back what the result did not cost. cost(result) defaults to 1, or 0 when free(result)."""
    source = accounts.charge(key, reserve)
    try:
        r = fn()
    except BaseException:
        accounts.refund(key["id"], reserve, source)
        raise
    accounts.refund(key["id"], reserve - (cost(r) if cost else 0 if free(r) else 1), source)
    return r


def stamp(request, body):
    return {**body, "data_release": engine.meta["release"], "request_id": request.state.rid}


def record(b):
    return b.model_dump(include={"name", "address", "lat", "lng", "phone"})


# ---------- API ----------
@app.post("/v1/search", tags=["places"], summary="Search places in plain language")
def search(b: SearchIn, key: Key, request: Request):
    return stamp(request, paid(key, lambda: do_search(b)))


@app.post("/v1/validate", tags=["places"], summary="Check a business record against known places")
def validate(b: ValidateIn, key: Key, request: Request):
    return stamp(request, paid(key, lambda: do_validate(b), **verify_cost(b)))


@app.post("/v1/enrich", tags=["places"], summary="Fill in missing details of a business record")
def enrich(b: EnrichIn, key: Key, request: Request):
    return stamp(request, paid(key, lambda: engine.enrich(**record(b), attributes=b.attributes), lambda r: not r["matched"]))


@app.get("/v1/places/{place_id}", tags=["places"], summary="Look up one place")
def place(place_id: str, key: Key, request: Request):
    r = engine.by_id(place_id)
    if not r:
        raise Refused(404, "place_not_found", "No place has this ID.")
    return stamp(request, {"place": engine.public(r), "redirected_from": place_id if r["id"] != place_id else None})


def do_search(b):
    try:
        return engine.search(**b.model_dump())
    except UnknownProvince:
        raise Refused(422, "unknown_province", "This province is not recognised. Use a current or former province name, such as Hà Nội or Bình Dương.")


def verify_cost(b):
    """A validation that also checked a website costs 3 credits, reserved up front."""
    if not getattr(b, "verify", False):
        return {}
    return {"reserve": 3, "cost": lambda r: 3 if (r.get("verification") or {}).get("checked_at") else 1}


def do_validate(b):
    r = engine.validate(**record(b))
    if getattr(b, "verify", False) and r["place"]:
        r = verify.apply(r, verifier.check(r["place"]))
        r["place"]["status"] = r["status"]
    return r


def site_report(b):
    area = None
    if b.place_id is not None:
        hit, how = engine.by_id(b.place_id), "place_id"
        if not hit:
            raise Refused(404, "place_not_found", "No place has this ID.")
    elif b.place:
        p = engine.parse("gần " + b.place)
        hit, fit = engine.landmark(p["near"], p["area"]) if p["near"] else (None, 0)
        if (not hit or fit < 0.6) and p.get("split"):
            hit, fit = engine.landmark(*p["split"])
        how = "name"
        if (not hit or fit < 0.6) and p["area"] and not p["near"]:
            hit, area, how = None, p["area"], "area"       # a city, district or ward: use its centre
        elif not hit or fit < 0.6:
            raise Refused(404, "place_not_found", "No well-matching landmark. Try a fuller name, or find the place with /v1/search and send its place_id.")
    else:
        hit, how = None, "coordinates"
    lat, lng = (hit["lat"], hit["lng"]) if hit else (area["lat"], area["lng"]) if area else (b.lat, b.lng)
    if not sites.covered(lat, lng):
        raise Refused(422, "outside_coverage", "There is no site data here. Coverage is mainland Vietnam and its nearby islands.")
    return {"location": {"lat": lat, "lng": lng, "resolved_by": how, "place": {"id": hit["id"], "name": hit["name"]} if hit else None,
                         **({"area": area["name"], "note": "Centre of the places in this area, not an official centre."} if area else {})}, "fields": sites.report(lat, lng, b.groups)}


@app.post("/v1/site", tags=["places"], summary="What is physically at and around a point")
def site(b: SiteIn, key: Key, request: Request):
    return stamp(request, paid(key, lambda: site_report(b)))


ChangeType = Literal["added", "removed", "closed", "reopened", "moved", "renamed", "contact_changed"]


def _changes(request, type, province, category, lat, lng, radius_m, cursor, limit):
    if (lat is None) != (lng is None) or (radius_m and lat is None):
        raise Refused(422, "invalid_request", "lat and lng must be sent together, and radius_m needs both")
    return stamp(request, engine.changes(type, province, category, lat, lng, radius_m, cursor, limit))


@app.get("/v1/changes", tags=["places"], summary="What changed between the two latest data releases")
def changes(key: Key, request: Request, type: Annotated[list[ChangeType] | None, Query()] = None, province: Annotated[str | None, Query(max_length=60)] = None,
            category: Annotated[str | None, Query(max_length=60)] = None, lat: Annotated[float | None, Query(ge=-90, le=90)] = None, lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
            radius_m: Annotated[float | None, Query(gt=0, le=50000)] = None, cursor: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    return _changes(request, type, province, category, lat, lng, radius_m, cursor, limit)


@app.get("/v1/categories", tags=["places"], summary="Categories and how many places each has")
def categories():
    return {"categories": [{"category": c, "path": p.split(), "places": n} for c, (p, n) in sorted(engine.categories.items(), key=lambda x: -x[1][1])]}


@app.post("/v1/keys", tags=["account"], status_code=201, summary="Create a free API key")
def create_key(b: KeyIn, request: Request):
    accounts.limit("signup:" + ip(request), 20 / 86400, 20)
    kid, key = accounts.create_key(b.label)
    return {"api_key": key, "key_id": kid, "monthly_credits": FREE_CREDITS, "note": "Store this key now. It is shown once and cannot be recovered."}


@app.get("/v1/usage", tags=["account"], summary="Credits used this month")
def usage(key: Key):
    used, reqs, bought = accounts.used(key["id"])
    return {"key_id": key["id"], "label": key["label"], "monthly_credits": key["monthly"], "used": used, "remaining": key["monthly"] - used, "requests": reqs,
            "purchased_balance": accounts.balance(key["id"]), "purchased_used_this_month": bought, "purchases": accounts.purchases(key["id"])}


@app.post("/v1/keys/rotate", tags=["account"], summary="Replace this key's secret")
def rotate_key(key: Key):
    return {"api_key": accounts.rotate(key["id"]), "key_id": key["id"], "note": "The old key stopped working. Store this one now; it is shown once."}


@app.get("/v1/billing/packs", tags=["account"], summary="Credit packs for sale")
def packs():
    return {"enabled": billing.READY, "packs": billing.public_packs(), "note": "Purchased credits do not expire and are used after the month's free credits."}


@app.post("/v1/billing/checkout", tags=["account"], summary="Get a checkout link for a credit pack")
def checkout(b: CheckoutIn, key: Key):
    if not billing.READY:
        raise Refused(503, "billing_unavailable", "Credit packs are not on sale yet.")
    url = billing.checkout_url(b.pack, key["id"])
    if not url:
        raise Refused(404, "unknown_pack", "No such pack. See GET /v1/billing/packs.")
    return {"url": url, "pack": b.pack, "key_id": key["id"]}


@app.post("/webhooks/billing", include_in_schema=False)
async def billing_webhook(request: Request):
    if not billing.READY:
        raise Refused(404, "not_found", "Not found.")
    try:
        ev = billing.parse(request.headers, await request.body())
    except billing.BadSignature:
        raise Refused(401, "bad_signature", "The signature does not match.")
    except (ValueError, AttributeError, TypeError):
        raise Refused(400, "bad_payload", "The notice could not be read.")
    outcome = "ignored"
    if ev.kind == "paid":
        pack = billing.pack_for(ev.product)
        outcome = await pool(accounts.add_purchase, ev.id, ev.key_id, billing.PROVIDER, pack["id"], pack["credits"] * ev.quantity, ev.amount, ev.currency) if pack else "unknown_product"
    elif ev.kind == "refunded":
        outcome = await pool(accounts.refund_purchase, ev.id)
    # Orders that cannot be credited are logged for the owner; the provider is still told the notice arrived, or it would retry for days.
    (log.error if outcome in ("unknown_product", "unknown_key") else log.info)("billing %s %s -> %s", ev.kind, ev.id, outcome)
    return {"received": True, "outcome": outcome}


CSV_COLS = {"name", "address", "lat", "lng", "phone"}


def read_csv(raw: bytes):
    try:
        t = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Refused(422, "invalid_csv", "Save the file as UTF-8 CSV.")
    r = csv.reader(io.StringIO(t, newline=""), strict=True)
    try:
        head = [h.strip().lower() for h in next(r, [])]
        head = [{"latitude": "lat", "longitude": "lng", "lon": "lng"}.get(h, h) for h in head]
        if "name" not in head:
            raise Refused(422, "invalid_csv", "The first line must name the columns and include 'name'.")
        if len([h for h in head if h in CSV_COLS]) != len({h for h in head if h in CSV_COLS}):
            raise Refused(422, "invalid_csv", "A column appears twice.")
        out = []
        for row in r:
            if not any(c.strip() for c in row):
                continue
            if len(out) >= MAX_ROWS:
                raise Refused(422, "too_many_rows", f"Send at most {MAX_ROWS:,} rows per job.")
            d = {h: v.strip() for h, v in zip(head, row) if h in CSV_COLS and v.strip()}
            try:
                out.append(Record(**d))
            except ValidationError as e:
                raise Refused(422, "invalid_row", f"Line {r.line_num}: {explain(e)}")
    except csv.Error as e:
        raise Refused(422, "invalid_csv", f"Line {r.line_num}: {e}")
    if not out:
        raise Refused(422, "invalid_csv", "The file has no rows.")
    return out


@app.post("/v1/jobs", tags=["bulk"], status_code=202, summary="Start a bulk job (JSON body, or text/csv with ?kind=)",
          openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": JobIn.model_json_schema(ref_template="#/components/schemas/{model}")}, "text/csv": {"schema": {"type": "string"}}}}})
async def create_job(request: Request, kind: Literal["validate", "enrich"] | None = None):
    key = await pool(need_key, request.headers.get("x-api-key"), request.headers.get("authorization"))
    raw = await request.body()

    def go():
        if request.headers.get("content-type", "").startswith("text/csv"):
            if not kind:
                raise Refused(422, "invalid_request", "Add ?kind=validate or ?kind=enrich")
            rows, k, opt = read_csv(raw), kind, {}
        else:
            try:
                b = JobIn.model_validate_json(raw)
            except ValidationError as e:
                raise Refused(422, "invalid_request", explain(e))
            rows, k, opt = b.rows, b.kind, {"attributes": b.attributes} if b.attributes and b.kind == "enrich" else {}
        return accounts.job(key, accounts.create_job(key, k, [record(r) for r in rows], opt))
    return await pool(go)


@app.get("/v1/jobs/{job_id}", tags=["bulk"], summary="Job progress")
def job(job_id: str, key: Key):
    return accounts.job(key, job_id)


def cell(v):
    """Keep spreadsheet apps from running a cell as a formula; phone numbers and coordinates stay as they are."""
    s = "" if v is None else str(v)
    return "'" + s if s and s[0] in "=+-@\t\r" and not re.fullmatch(r"[+-]?[\d .()-]+(; \+?[\d .()-]+)*", s) else s


def flat(kind, inp, out):
    row = {**inp}
    if out is None:
        return {**row, "status": "pending"}
    if "error" in out:
        return {**row, "status": "error"}
    if kind == "validate":
        p = out["place"] or {}
        return {**row, "status": out["status"], "match_score": (out["match"] or {}).get("score"), "existence_confidence": out["existence_confidence"],
                "reasons": " ".join(out["reasons"]), "as_of": out["as_of"], "place_id": p.get("id"), "matched_name": p.get("name")}
    a = {k: v["value"] for k, v in out["attributes"].items()}
    j = lambda k: " ".join(a.get(k) or [])
    ad, co = a.get("address") or {}, a.get("coordinates") or {}
    return {**row, "status": "matched" if out["matched"] else "not_found", "match_score": (out["match"] or {}).get("score"), "place_id": out["place_id"],
            "found_phone": "; ".join(a.get("phone") or []), "found_website": j("website"), "found_email": j("email"), "found_socials": j("socials"), "found_category": a.get("category"),
            "found_lat": co.get("lat"), "found_lng": co.get("lng"), "ward": ad.get("ward"), "province": ad.get("province")}


@app.get("/v1/jobs/{job_id}/results", tags=["bulk"], summary="Job results, JSON pages or a full CSV")
def job_results(job_id: str, key: Key, format: Literal["json", "csv"] = "json", cursor: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=1000)] = 500):
    j = accounts.job(key, job_id)
    if format == "json":
        rows = accounts.results(job_id, cursor - 1, limit)
        nxt = rows[-1][0] + 1 if rows else cursor
        return {"job": j, "results": [{"row": i, "input": a, "output": b} for i, a, b in rows], "next_cursor": nxt if nxt < j["total"] else None}

    def lines():
        buf, w, after = io.StringIO(), None, -1
        buf.write("\ufeff")     # lets Excel read Vietnamese correctly
        while rows := accounts.results(job_id, after):
            for i, a, b in rows:
                f = flat(j["kind"], a, b)
                if w is None:
                    probe = {"validate": engine.validate, "enrich": engine.enrich}[j["kind"]]("zzqx", phone="000000000")
                    w = csv.DictWriter(buf, list(flat(j["kind"], a, probe)), extrasaction="ignore")
                    w.writeheader()
                w.writerow({k: cell(v) for k, v in f.items()})
                after = i
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate()
    return StreamingResponse(lines(), media_type="text/csv; charset=utf-8", headers={"content-disposition": f'attachment; filename="{job_id}.csv"'})


# ---------- website playground: same engine, limited per address ----------
Anon = Annotated[None, Depends(anon)]


@app.post("/demo/search", include_in_schema=False)
def demo_search(b: SearchIn, _: Anon, request: Request):
    return stamp(request, do_search(b))


@app.post("/demo/validate", include_in_schema=False)
def demo_validate(b: ValidateIn, _: Anon, request: Request):
    return stamp(request, do_validate(b))


@app.post("/demo/enrich", include_in_schema=False)
def demo_enrich(b: EnrichIn, _: Anon, request: Request):
    return stamp(request, engine.enrich(**record(b), attributes=b.attributes))


@app.post("/demo/site", include_in_schema=False)
def demo_site(b: SiteIn, _: Anon, request: Request):
    return stamp(request, site_report(b))


@app.get("/tiles/{z}/{x}/{y}.png", include_in_schema=False)
def tile(z: int, x: int, y: int):
    if not (4 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise Refused(404, "not_found", "No such tile.")
    return Response(tiles.png(z, x, y), media_type="image/png", headers={"cache-control": "public, max-age=86400"})


# ---------- MCP (streamable HTTP, stateless) ----------
def schema(m):
    s = m.model_json_schema()
    s.pop("title", None)
    return s


TOOLS = {
    "search_places": (SearchIn, "Search places in Vietnam in plain Vietnamese or English, e.g. 'nhà thuốc quận 3' or 'coffee near Ben Thanh market'. Returns name, address, phone, website, coordinates and how the query was understood.",
                      lambda b: do_search(b), None),
    "validate_place": (ValidateIn, "Check whether a Vietnamese business record matches a known place. status is likely_open, closed, unknown or not_found. not_found does not prove the business does not exist. "
                       "Set verify to true to also read the place's own website; it costs 2 more credits and can take a few seconds.",
                       do_validate, None),
    "enrich_place": (EnrichIn, "Fill in phone, website, email, socials, category, coordinates and address for a Vietnamese business record. Lists what is missing instead of guessing.",
                     lambda b: engine.enrich(**record(b), attributes=b.attributes), lambda r: not r["matched"]),
    "describe_site": (SiteIn, "Physical facts at a point in Vietnam, from lat/lng, a landmark name or a place_id: elevation, nearest water and sea, land cover and use, power grid, transport and places nearby. "
                      "Each field has a source, date and status. absent means nothing is mapped, not that nothing is there. It is not a flood or engineering assessment.", site_report, None),
}


@app.post("/mcp", include_in_schema=False)
async def mcp(request: Request):
    key = await pool(need_key, request.headers.get("x-api-key"), request.headers.get("authorization"))
    try:
        msg = json.loads(await request.body())
    except (ValueError, RecursionError):
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, 400)
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}, 400)
    if "id" not in msg:
        return Response(status_code=202)
    ok = lambda r: JSONResponse({"jsonrpc": "2.0", "id": msg["id"], "result": r})
    err = lambda c, m: JSONResponse({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": c, "message": m}})
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    m = msg["method"]
    if m == "initialize":
        want = params.get("protocolVersion")
        return ok({"protocolVersion": want if want in ("2025-03-26", "2025-06-18", "2025-11-25") else "2025-06-18", "capabilities": {"tools": {}},
                   "serverInfo": {"name": "toado", "version": VERSION}, "instructions": "Places in Vietnam. Prefer one search_places call with the user's own words. Use describe_site for terrain, water, land and power. Keep the source and any caveat when you report a value."})
    if m == "ping":
        return ok({})
    if m == "tools/list":
        return ok({"tools": [{"name": n, "description": d, "inputSchema": schema(c), "annotations": {"readOnlyHint": True}} for n, (c, d, _, _) in TOOLS.items()]})
    if m == "tools/call":
        t = TOOLS.get(params.get("name"))
        if not t:
            return err(-32602, "Unknown tool")
        try:
            body = t[0].model_validate(params.get("arguments") or {})
            res = await pool(paid, key, lambda: t[2](body), t[3] or (lambda r: False), **verify_cost(body))
        except ValidationError as e:
            return ok({"isError": True, "content": [{"type": "text", "text": "Invalid arguments: " + explain(e)}]})
        except Refused as e:
            return ok({"isError": True, "content": [{"type": "text", "text": e.message}]})
        return ok({"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "structuredContent": res})
    return err(-32601, "Method not found")


# ---------- site ----------
@app.get("/healthz", include_in_schema=False)
def healthz():
    n = engine.db.execute("SELECT count(*) FROM (SELECT 1 FROM places LIMIT 1)").fetchone()[0]
    accounts.db.execute("SELECT 1 FROM keys LIMIT 1")
    return {"ok": n == 1, "version": VERSION, "data_release": engine.meta["release"], "places": engine.total}


@app.get("/v1/stats", tags=["account"], summary="Size and dates of the dataset")
def stats():
    c = dict(engine.db.execute("SELECT type,count(*) FROM changes GROUP BY 1"))
    return {"places": engine.total, "release": engine.meta["release"], "previous_release": engine.meta["previous_release"], "country": "VN", "changes": c}


@app.get("/llms.txt", include_in_schema=False)
def llms(request: Request):
    base = os.environ.get("TOADO_URL") or str(request.base_url).rstrip("/")
    return PlainTextResponse((ROOT / "web/llms.txt").read_text().replace("{BASE}", base))


@app.get("/robots.txt", include_in_schema=False)
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /demo/\nDisallow: /tiles/\n")


def page(name):
    def serve():
        return FileResponse(ROOT / f"web/{name}.html", headers={"cache-control": "no-cache"})
    return serve


LEGAL = {"{OPERATOR}": os.environ.get("TOADO_LEGAL_NAME", ""), "{CONTACT}": os.environ.get("TOADO_CONTACT", "")}


def legal(name):
    """Terms and privacy pages. Without an operator name and contact address they say they are drafts."""
    def serve():
        s = (ROOT / f"web/{name}.html").read_text()
        ready = all(LEGAL.values())
        for k, v in LEGAL.items():
            s = s.replace(k, html.escape(v) if ready else "[not set]")
        return HTMLResponse(s.replace("{DRAFT}", "" if ready else '<p class="err" role="note">Draft. The operator has not published final terms yet.</p>'), headers={"cache-control": "no-cache"})
    return serve


for route in ("terms", "privacy"):
    app.add_api_route("/" + route, legal(route), methods=["GET", "HEAD"], include_in_schema=False)
for route, name in (("/", "index"), ("/playground", "playground"), ("/docs", "docs"), ("/bulk", "bulk"), ("/pricing", "pricing"), ("/dashboard", "dashboard")):
    app.add_api_route(route, page(name), methods=["GET", "HEAD"], include_in_schema=False)
app.mount("/static", StaticFiles(directory=ROOT / "web/static", check_dir=False), name="static")
