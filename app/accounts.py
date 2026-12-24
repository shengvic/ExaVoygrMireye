"""Keys, credits, rate limits and bulk jobs in app.db."""
import contextlib
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time

FREE_CREDITS = int(os.environ.get("TOADO_FREE_CREDITS", 1000))
RATE = float(os.environ.get("TOADO_RATE", 5))            # requests per second for a key
BURST = float(os.environ.get("TOADO_BURST", 20))
ANON_RATE, ANON_BURST = 1.0, 30.0                        # website playground, per address
JOB_TTL = 7 * 86400
LEASE = 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS keys(id TEXT PRIMARY KEY, hash TEXT UNIQUE NOT NULL, prefix TEXT NOT NULL, label TEXT, monthly INTEGER NOT NULL,
  created REAL NOT NULL, revoked REAL);
CREATE TABLE IF NOT EXISTS usage(key_id TEXT, month TEXT, credits INTEGER NOT NULL, requests INTEGER NOT NULL, PRIMARY KEY(key_id, month));
CREATE TABLE IF NOT EXISTS buckets(k TEXT PRIMARY KEY, tokens REAL NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, key_id TEXT NOT NULL, kind TEXT NOT NULL, options TEXT, status TEXT NOT NULL, total INTEGER NOT NULL,
  done INTEGER NOT NULL DEFAULT 0, credits INTEGER NOT NULL DEFAULT 0, error TEXT, created REAL NOT NULL, finished REAL, lease REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS job_rows(job_id TEXT, i INTEGER, input TEXT NOT NULL, output TEXT, PRIMARY KEY(job_id, i)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS jobs_open ON jobs(status, lease);
"""


class Refused(Exception):
    def __init__(self, status, code, message, headers=None):
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}


def month(at=None):
    return time.strftime("%Y-%m", time.gmtime(at))


def _hash(key):
    # Keys carry 192 random bits, so a fast hash is enough; there is nothing to brute-force.
    return hashlib.sha256(key.encode()).hexdigest()


class Accounts:
    def __init__(self, path):
        self.path, self.local = str(path), threading.local()
        self.db.executescript("PRAGMA journal_mode=WAL;" + SCHEMA)

    @property
    def db(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = self.local.c = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
            c.execute("PRAGMA synchronous=NORMAL")
        return c

    @contextlib.contextmanager
    def tx(self):
        """Write transaction: takes the lock first so read-then-write is safe across threads and processes."""
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    # keys
    def create_key(self, label=None, monthly=None):
        key = "td_" + secrets.token_urlsafe(24)
        kid = "key_" + secrets.token_hex(8)
        self.db.execute("INSERT INTO keys VALUES(?,?,?,?,?,?,NULL)", (kid, _hash(key), key[:9], label, monthly or FREE_CREDITS, time.time()))
        return kid, key

    def auth(self, key):
        r = self.db.execute("SELECT id,monthly,label,prefix FROM keys WHERE hash=? AND revoked IS NULL", (_hash(key),)).fetchone() if key else None
        if not r:
            raise Refused(401, "invalid_api_key", "Send a valid key in the x-api-key header. Get a free one at POST /v1/keys.")
        return dict(zip(("id", "monthly", "label", "prefix"), r))

    def revoke(self, kid):
        self.db.execute("UPDATE keys SET revoked=? WHERE id=?", (time.time(), kid))

    def limit(self, bucket, rate=None, burst=None):
        rate, burst, now = rate or RATE, burst or BURST, time.time()
        with self.tx() as db:
            r = db.execute("SELECT tokens,at FROM buckets WHERE k=?", (bucket,)).fetchone()
            tokens = min(burst, r[0] + (now - r[1]) * rate) if r else burst
            ok = tokens >= 1
            db.execute("INSERT OR REPLACE INTO buckets VALUES(?,?,?)", (bucket, tokens - ok, now))
        if not ok:
            wait = max(1, round((1 - tokens) / rate + 0.5))
            raise Refused(429, "rate_limited", f"Too many requests. Retry in {wait} s.", {"Retry-After": str(wait)})

    # credits
    def used(self, kid):
        r = self.db.execute("SELECT credits,requests FROM usage WHERE key_id=? AND month=?", (kid, month())).fetchone()
        return r or (0, 0)

    def charge(self, key, credits, db=None):
        """Reserve credits before the work; refund() gives them back when the call turns out to be free."""
        def go(db):
            have = db.execute("SELECT credits FROM usage WHERE key_id=? AND month=?", (key["id"], month())).fetchone()
            if (have[0] if have else 0) + credits > key["monthly"]:
                raise Refused(402, "out_of_credits", "This month's credits are used up. They reset on the 1st (UTC).")
            db.execute("INSERT INTO usage VALUES(?,?,?,1) ON CONFLICT(key_id,month) DO UPDATE SET credits=credits+?, requests=requests+1",
                       (key["id"], month(), credits, credits))
        if db is not None:
            return go(db)
        with self.tx() as db:
            go(db)

    def refund(self, kid, credits):
        if credits:
            self.db.execute("UPDATE usage SET credits=max(0,credits-?) WHERE key_id=? AND month=?", (credits, kid, month()))

    # jobs
    def create_job(self, key, kind, rows, options):
        jid = "job_" + secrets.token_hex(12)
        with self.tx() as db:
            self.charge(key, len(rows), db)     # reserved now, unmatched enrich rows are refunded
            db.execute("INSERT INTO jobs(id,key_id,kind,options,status,total,created) VALUES(?,?,?,?,'queued',?,?)",
                       (jid, key["id"], kind, json.dumps(options), len(rows), time.time()))
            db.executemany("INSERT INTO job_rows VALUES(?,?,?,NULL)", [(jid, i, json.dumps(r, ensure_ascii=False)) for i, r in enumerate(rows)])
        return jid

    def job(self, key, jid):
        r = self.db.execute("SELECT id,kind,status,total,done,credits,error,created,finished FROM jobs WHERE id=? AND key_id=?", (jid, key["id"])).fetchone()
        if not r:
            raise Refused(404, "job_not_found", "No such job for this key. Results are kept for 7 days.")
        d = dict(zip(("id", "kind", "status", "total", "done", "credits", "error", "created", "finished"), r))
        for k in ("created", "finished"):
            d[k] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(d[k])) if d[k] else None
        return d

    def results(self, jid, after=-1, limit=1000):
        return [(i, json.loads(a), json.loads(b) if b else None) for i, a, b in self.db.execute(
            "SELECT i,input,output FROM job_rows WHERE job_id=? AND i>? ORDER BY i LIMIT ?", (jid, after, limit))]

    def claim(self):
        """Take one unfinished job. A dead worker's lease runs out and another worker continues where it stopped."""
        now = time.time()
        with self.tx() as db:
            r = db.execute("SELECT id,key_id,kind,options,created FROM jobs WHERE status IN ('queued','running') AND lease<? ORDER BY created LIMIT 1", (now,)).fetchone()
            if r:
                db.execute("UPDATE jobs SET status='running', lease=? WHERE id=?", (now + LEASE, r[0]))
        return r

    def work(self, engine, stop=lambda: False, batch=50):
        """Run one job if there is one. Returns True when it did something."""
        j = self.claim()
        if not j:
            return False
        jid, kid, kind, options = j[0], j[1], j[2], json.loads(j[3] or "{}")
        fn = getattr(engine, kind)
        while not stop():
            rows = self.db.execute("SELECT i,input FROM job_rows WHERE job_id=? AND output IS NULL ORDER BY i LIMIT ?", (jid, batch)).fetchall()
            if not rows:
                self.db.execute("UPDATE jobs SET status='completed', finished=?, lease=0 WHERE id=?", (time.time(), jid))
                return True
            done, free = [], 0
            for i, raw in rows:
                inp = json.loads(raw)
                try:
                    res = fn(**{k: inp.get(k) for k in ("name", "address", "lat", "lng", "phone")}, **options)
                except Exception as e:      # one bad row must not sink the job
                    res = {"error": {"code": "row_failed", "message": type(e).__name__}}
                free += "error" in res or (kind == "enrich" and not res["matched"])
                done.append((json.dumps(res, ensure_ascii=False), jid, i))
            with self.tx() as db:       # results, progress and refund land together or not at all
                changed = db.executemany("UPDATE job_rows SET output=? WHERE job_id=? AND i=? AND output IS NULL", done).rowcount
                if changed == len(done):
                    db.execute("UPDATE jobs SET done=done+?, credits=credits+?, lease=? WHERE id=?", (len(done), len(done) - free, time.time() + LEASE, jid))
                    db.execute("UPDATE usage SET credits=max(0,credits-?) WHERE key_id=? AND month=?", (free, kid, month(j[4])))
                else:
                    raise RuntimeError("another worker holds this job")
        self.db.execute("UPDATE jobs SET lease=0 WHERE id=?", (jid,))
        return True

    def sweep(self):
        cut = time.time() - JOB_TTL
        with self.tx() as db:
            db.execute("DELETE FROM job_rows WHERE job_id IN (SELECT id FROM jobs WHERE created<?)", (cut,))
            db.execute("DELETE FROM jobs WHERE created<?", (cut,))
            db.execute("DELETE FROM buckets WHERE at<?", (time.time() - 2 * 86400,))
