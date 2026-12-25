"""Credit packs sold through a merchant of record. The provider hosts the checkout and tells us about paid orders by webhook.

Settings: TOADO_BILLING (lemonsqueezy or paddle), TOADO_BILLING_SECRET (the webhook signing secret) and TOADO_PACKS, a JSON list of
{"id", "credits", "price_usd", "product", "checkout_url"}. "product" is the provider's variant or price ID. "checkout_url" must contain
{key_id}, which is how a paid order finds its key.
"""
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass

PROVIDER = os.environ.get("TOADO_BILLING", "").lower()
SECRET = os.environ.get("TOADO_BILLING_SECRET", "")
DEFAULT = [{"id": "starter", "credits": 10_000, "price_usd": 19}, {"id": "growth", "credits": 50_000, "price_usd": 79}, {"id": "scale", "credits": 250_000, "price_usd": 299}]
PACKS = json.loads(os.environ.get("TOADO_PACKS") or "null") or DEFAULT
READY = PROVIDER in ("lemonsqueezy", "paddle") and bool(SECRET) and all("{key_id}" in p.get("checkout_url", "") and p.get("product") for p in PACKS)
TOLERANCE = 300     # seconds a signed Paddle notice stays valid


class BadSignature(Exception):
    pass


@dataclass
class Event:
    kind: str                   # paid, refunded or ignored
    id: str = ""
    key_id: str = ""
    product: str = ""
    quantity: int = 1
    amount: int | None = None   # smallest currency unit
    currency: str | None = None


def public_packs():
    return [{"id": p["id"], "credits": p["credits"], "price_usd": p["price_usd"], "usd_per_1000": round(p["price_usd"] * 1000 / p["credits"], 2)} for p in PACKS]


def checkout_url(pack_id, key_id):
    p = next((p for p in PACKS if p["id"] == pack_id), None)
    return p and p["checkout_url"].replace("{key_id}", key_id)


def pack_for(product):
    return next((p for p in PACKS if str(p.get("product")) == str(product)), None)


def _same(a, b):
    return hmac.compare_digest(a.encode(), (b or "").encode())


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def lemonsqueezy(headers, raw, secret):
    if not _same(hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), headers.get("x-signature")):
        raise BadSignature
    body = json.loads(raw)
    meta, data = body.get("meta") or {}, body.get("data") or {}
    a, pid = data.get("attributes") or {}, f"ls_{data.get('id')}"
    if meta.get("event_name") == "order_refunded":
        return Event("refunded", pid)
    if meta.get("event_name") != "order_created" or a.get("status") != "paid":
        return Event("ignored")
    item = a.get("first_order_item") or {}
    return Event("paid", pid, str((meta.get("custom_data") or {}).get("key_id") or ""), str(item.get("variant_id")), _int(item.get("quantity")) or 1,
                 _int(a.get("total")), a.get("currency"))


def paddle(headers, raw, secret, now=None):
    parts = dict(x.split("=", 1) for x in (headers.get("paddle-signature") or "").split(";") if "=" in x)
    ts = _int(parts.get("ts"))
    if ts is None or abs((now or time.time()) - ts) > TOLERANCE or not _same(hmac.new(secret.encode(), f"{ts}:".encode() + raw, hashlib.sha256).hexdigest(), parts.get("h1")):
        raise BadSignature
    body = json.loads(raw)
    kind, data = body.get("event_type"), body.get("data") or {}
    if kind in ("adjustment.created", "adjustment.updated"):
        ok = data.get("action") == "refund" and data.get("status") == "approved"
        return Event("refunded", f"pd_{data.get('transaction_id')}") if ok else Event("ignored")
    if kind != "transaction.completed":
        return Event("ignored")
    item = (data.get("items") or [{}])[0]
    totals = (data.get("details") or {}).get("totals") or {}
    return Event("paid", f"pd_{data.get('id')}", str((data.get("custom_data") or {}).get("key_id") or ""), str((item.get("price") or {}).get("id")),
                 _int(item.get("quantity")) or 1, _int(totals.get("grand_total")), data.get("currency_code"))


def parse(headers, raw):
    """Verify a webhook and say what it means. Raises BadSignature."""
    return {"lemonsqueezy": lemonsqueezy, "paddle": paddle}[PROVIDER]({k.lower(): v for k, v in headers.items()}, raw, SECRET)
