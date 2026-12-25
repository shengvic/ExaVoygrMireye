"""Live verification: read a business's own public website for signs that it is still there.

Only GET requests to public addresses on ports 80 and 443. robots.txt is honoured. Social networks, marketplaces and link
shorteners are skipped. A page can lower or raise confidence, but never marks a place closed on its own.

Batch use: python -m app.verify --limit 2000
"""
import argparse
import html
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.robotparser
import zlib
from concurrent.futures import ThreadPoolExecutor

from . import text as T

AGENT = "ToadoVerifier/1.0"
TTL = 30 * 86400
MAX_BYTES = 300_000
BUDGET = 8.0            # seconds for one live check, redirects and robots.txt included
# Not a business's own site: a live page there says nothing about the business.
SKIP = {"facebook.com", "fb.com", "fb.me", "m.me", "messenger.com", "instagram.com", "zalo.me", "tiktok.com", "youtube.com", "youtu.be", "twitter.com", "x.com",
        "linkedin.com", "google.com", "goo.gl", "g.page", "bit.ly", "tinyurl.com", "linktr.ee", "shopee.vn", "shp.ee", "shope.ee", "shopeefood.vn", "lazada.vn",
        "tiki.vn", "sendo.vn", "foody.vn", "grab.com", "booking.com", "agoda.com", "tripadvisor.com", "tripadvisor.com.vn", "traveloka.com", "airbnb.com",
        "blogspot.com", "wordpress.com", "wixsite.com", "weebly.com", "business.site", "sites.google.com", "telegram.me", "t.me", "wa.me", "whatsapp.com"}
CLOSED = re.compile(r"đóng cửa vĩnh viễn|ngừng hoạt động|ngừng kinh doanh|dừng hoạt động|chấm dứt hoạt động|permanently closed|closed permanently|"
                    r"no longer in business|out of business|ceased (?:operations|trading)|dong cua vinh vien|ngung hoat dong|ngung kinh doanh", re.I)
PARKED = re.compile(r"domain (?:name )?(?:is )?for sale|buy this domain|this domain (?:is|may be) (?:for sale|parked|available)|sedoparking|hugedomains|"
                    r"parked (?:free|domain)|account (?:has been )?suspended|website (?:is|has) (?:been )?(?:suspended|expired)|"
                    r"tên miền (?:này )?(?:đang được rao bán|đã hết hạn|chưa được đăng ký|đang chờ)|website (?:đã|đang) (?:hết hạn|bị tạm khóa)", re.I)
REDIRECT = (301, 302, 303, 307, 308)
RETRY = ("unreachable", "blocked", "refused")


class Refusal(Exception):
    """The address may not be fetched, or it answered in a way that settles the result."""

    def __init__(self, result, why=""):
        self.result, self.why = result, why


def site_of(host):
    """Registrable part of a host name, near enough: example.com.vn for www.example.com.vn."""
    p = host.lower().strip(".").split(".")
    n = 3 if len(p) >= 3 and p[-1] == "vn" and p[-2] in ("com", "net", "org", "edu", "gov", "info", "biz", "name", "pro", "ac", "health", "int") else 2
    return ".".join(p[-n:])


def checkable(url):
    """The cleaned URL if it is a business's own site, else None."""
    try:
        u = urllib.parse.urlsplit(url.strip())
        host = (u.hostname or "").encode("idna").decode()
    except (ValueError, UnicodeError):
        return None
    if u.scheme not in ("http", "https") or "." not in host or u.username or site_of(host) in SKIP or host in SKIP:
        return None
    return urllib.parse.urlunsplit((u.scheme, host if u.port is None else f"{host}:{u.port}", u.path or "/", u.query, ""))


CONTROL = ("example.com", "cloudflare.com", "wikipedia.org")
_dns = [0.0, True]      # when name lookups were last tested, and whether they worked


def dns_works():
    """Whether this machine can look names up at all. Without that, a failed lookup says nothing about the domain."""
    if time.time() - _dns[0] > 60:
        ok = False
        for name in CONTROL:
            try:
                socket.getaddrinfo(name, 443, type=socket.SOCK_STREAM)
                ok = True
                break
            except OSError:
                pass
        _dns[:] = [time.time(), ok]
    return _dns[1]


def resolve(host, port, allow_private):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise Refusal("domain_gone" if e.errno == socket.EAI_NONAME and dns_works() else "unreachable", "dns")
    for info in infos:
        if allow_private or ipaddress.ip_address(info[4][0]).is_global:
            return info[4][0]
    raise Refusal("refused", "private address")


def get(url, deadline, allow_private=False, limit=MAX_BYTES):
    """One GET to a pinned, public address. Returns (status, headers, body bytes)."""
    u = urllib.parse.urlsplit(url)
    port = u.port or (443 if u.scheme == "https" else 80)
    if u.scheme not in ("http", "https") or (port not in (80, 443) and not allow_private) or not u.hostname:
        raise Refusal("refused", "address not allowed")
    left = deadline - time.monotonic()
    if left <= 0.2:
        raise Refusal("unreachable", "timeout")
    host = u.hostname.encode("idna").decode()
    ip = resolve(host, port, allow_private)      # connect to exactly the address that was checked
    sock = None
    try:
        sock = socket.create_connection((ip, port), timeout=min(left, 5))
        if u.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        sock.settimeout(max(0.2, min(deadline - time.monotonic(), 5)))
        c = http.client.HTTPConnection(host, port)
        c.sock = sock
        c.request("GET", (u.path or "/") + ("?" + u.query if u.query else ""), headers={
            "User-Agent": AGENT, "Accept": "text/html,*/*;q=0.5", "Accept-Language": "vi,en;q=0.8", "Accept-Encoding": "identity", "Connection": "close"})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read(limit)
    except ssl.SSLError:
        raise Refusal("unreachable", "tls")
    except (OSError, http.client.HTTPException):
        raise Refusal("unreachable", "connection")
    finally:
        if sock:
            sock.close()


def allowed_by_robots(url, deadline, allow_private):
    u = urllib.parse.urlsplit(url)
    try:
        status, _, body = get(f"{u.scheme}://{u.netloc}/robots.txt", min(deadline, time.monotonic() + 3), allow_private, 100_000)
    except Refusal:
        return True
    if status != 200:
        return True
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(body.decode("utf-8", "replace").splitlines())
    return rp.can_fetch(AGENT, url)


def read(body, headers):
    """Title and visible text of an HTML page."""
    m = re.search(r"charset=([\w-]+)", headers.get("content-type", ""))
    try:
        s = body.decode(m.group(1) if m else "utf-8", "replace")
    except LookupError:
        s = body.decode("utf-8", "replace")
    t = re.search(r"<title[^>]*>(.*?)</title>", s, re.I | re.S)
    s = re.sub(r"<(script|style|noscript)\b.*?</\1>|<!--.*?-->", " ", s, flags=re.I | re.S)
    return html.unescape(re.sub(r"\s+", " ", t.group(1))).strip()[:200] if t else "", html.unescape(re.sub(r"<[^>]+>|\s+", " ", s))


def fetch(url, allow_private=False, budget=BUDGET):
    """Look at one website. Returns {"result", ...}; never raises for anything the network does."""
    deadline, start, out = time.monotonic() + budget, urllib.parse.urlsplit(url), {"result": "unreachable"}
    try:
        if not allowed_by_robots(url, deadline, allow_private):
            return {"result": "blocked", "why": "robots.txt"}
        tried_root = False
        for _ in range(6):
            status, headers, body = get(url, deadline, allow_private)
            if status in REDIRECT and headers.get("location"):
                url = urllib.parse.urljoin(url, headers["location"])
                continue
            if status in (404, 410) and not tried_root and urllib.parse.urlsplit(url).path not in ("", "/"):
                tried_root, url = True, urllib.parse.urljoin(url, "/")      # the page moved; the business may still be there
                continue
            break
        else:
            return {"result": "unreachable", "why": "too many redirects"}
        end = urllib.parse.urlsplit(url)
        out = {"http_status": status, "final_url": url[:300], "moved_to_other_site": site_of(end.hostname or "") != site_of(start.hostname or ""), "page_moved": tried_root}
        if status in (404, 410):
            return {**out, "result": "page_missing"}
        if status in (401, 403, 429):
            return {**out, "result": "blocked", "why": f"http {status}"}
        if not 200 <= status < 300:
            return {**out, "result": "unreachable", "why": f"http {status}"}
        title, text = read(body, headers)
        head = title + " " + text[:6000]
        folded = T.fold(title + " " + text[:40000])
        return {**out, "result": "parked" if PARKED.search(head) else "live", "title": title, "closed_notice": bool(CLOSED.search(head)),
                "text": folded[:4000], "digits": re.sub(r"\D", "", text[:40000])[:4000]}
    except Refusal as e:
        return {**out, "result": e.result, "why": e.why}


GENERIC = set("cong ty tnhh co phan cua hang quan nha shop store the and viet nam vn chi nhanh".split())


def signals(place, page):
    """What a fetched page says about this place."""
    words = [w for w in T.fold_name(place["name"]).split() if len(w) > 1 and w not in GENERIC]
    have = set((page.get("text") or "").split())
    named = bool(words) and sum(w in have for w in words) / len(words) >= 0.7
    phones = {T.phone_key(p) for p in place.get("phones") or []} - {None}
    return {"names_business": named, "phone_on_page": any(k in (page.get("digits") or "") for k in phones),
            "closed_notice": bool(page.get("closed_notice")), "moved_to_other_site": bool(page.get("moved_to_other_site"))}


class Verifier:
    def __init__(self, accounts, fetcher=fetch, allow_private=False, parallel=6):
        self.accounts, self.fetcher, self.allow_private, self.slots = accounts, fetcher, allow_private, threading.BoundedSemaphore(parallel)

    def cached(self, url, max_age=TTL):
        r = self.accounts.db.execute("SELECT at,detail,result FROM checks WHERE url=? AND at>?", (url, time.time() - max_age)).fetchone()
        if r and r[2] in RETRY and r[0] < time.time() - 86400:      # a site that was down or busy is tried again the next day
            return None
        return r and (r[0], json.loads(zlib.decompress(r[1])))

    def check(self, place, live=True, max_age=TTL):
        """Verification of one place (the public record from the engine). live=False only reads earlier checks."""
        url = next((u for u in map(checkable, place.get("websites") or []) if u), None)
        if not url:
            return {"result": "not_checkable", "why": "social or marketplace link" if place.get("websites") else "no website on record"}
        hit = self.cached(url, max_age)
        if not hit:
            if not live:
                return {"result": "not_checked", "website": url}
            if not self.slots.acquire(timeout=2):
                return {"result": "not_checked", "website": url, "why": "busy, try again"}
            try:
                page = self.fetcher(url, self.allow_private)
            finally:
                self.slots.release()
            hit = (time.time(), page)
            self.accounts.db.execute("INSERT OR REPLACE INTO checks VALUES(?,?,?,?)", (url, hit[0], page["result"], zlib.compress(json.dumps(page, ensure_ascii=False).encode())))
        at, page = hit
        out = {"result": page["result"], "website": url, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)),
               **{k: page[k] for k in ("http_status", "final_url", "title", "why") if page.get(k) not in (None, "")}}
        if page["result"] == "live":
            out["signals"] = signals(place, page)
        return out


def apply(validation, check):
    """Fold a website check into a validate result. The web can move a place between likely_open and unknown, never to closed."""
    v = {**validation, "verification": check, "reasons": list(validation["reasons"])}
    s, dropped = check.get("signals") or {}, "dropped_from_latest_release" in v["reasons"]
    if check["result"] in ("domain_gone", "parked"):
        v["reasons"].append("website_gone")
        if v["status"] == "likely_open":
            v["status"] = "unknown"
    elif check["result"] == "live" and s["closed_notice"]:
        v["reasons"].append("website_has_closed_notice")
        if v["status"] == "likely_open":
            v["status"] = "unknown"
    elif check["result"] == "live" and (s["names_business"] or s["phone_on_page"]) and not s["moved_to_other_site"]:
        v["reasons"].append("website_live_and_names_business")
        if v["status"] == "unknown" and not dropped:
            v["status"] = "likely_open"
    elif check["result"] == "live":
        v["reasons"].append("website_live_but_does_not_name_business")
    elif check["result"] == "page_missing":
        v["reasons"].append("website_page_missing")
    return v


def batch(places_db, app_db, limit, workers):
    """Check the best-evidenced places whose site has no recent check. Each site is fetched once however many branches share it."""
    from .accounts import Accounts
    from .engine import Engine
    e, v = Engine(places_db), Verifier(Accounts(app_db), parallel=workers)
    todo, seen = [], set()
    for n, in e.db.execute("SELECT n FROM places WHERE websites IS NOT NULL AND n<=? ORDER BY n", (e.total,)):
        p = e.public(e.fetch([n])[0])
        url = next((u for u in map(checkable, p["websites"]) if u), None)
        if url and url not in seen and not v.cached(url):
            seen.add(url)
            todo.append(p)
            if len(todo) >= limit:
                break
    count = {}
    with ThreadPoolExecutor(workers) as ex:
        for r in ex.map(v.check, todo):
            count[r["result"]] = count.get(r["result"], 0) + 1
    print(f"checked {len(todo)} sites:", dict(sorted(count.items(), key=lambda x: -x[1])))


if __name__ == "__main__":
    import os
    a = argparse.ArgumentParser()
    a.add_argument("--limit", type=int, default=1000)
    a.add_argument("--workers", type=int, default=8)
    o = a.parse_args()
    batch(os.environ.get("TOADO_PLACES", "data/places.db"), os.environ.get("TOADO_APP_DB", "data/app.db"), o.limit, o.workers)
