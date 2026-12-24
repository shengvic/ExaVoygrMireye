"""Lookup and matching accuracy on generated cases. Truth = the source record itself, so this measures
finding the right record, not whether the record is right in the real world.

Usage: python -m evals.accuracy [db] [n] [seed]
"""
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from app import text as T
from app.engine import Engine


def typo(rng, s):
    """One swap, drop or double inside a word of five letters or more."""
    w = s.split()
    idx = [i for i, x in enumerate(w) if len(x) >= 5 and x.isalpha()]
    if not idx:
        return s
    i = rng.choice(idx)
    x, k = w[i], rng.randrange(1, len(w[i]) - 1)
    w[i] = rng.choice([x[:k] + x[k + 1:], x[:k] + x[k + 1] + x[k] + x[k + 2:], x[:k] + x[k] + x[k:]])
    return " ".join(w)


def same(e, a, b):
    """Same place, allowing for the source's own duplicate listings of it."""
    return a["id"] == b["id"] or (e.name_score(T.fold_name(a["name"]), T.fold_name(b["name"])) > 0.85
                                  and T.distance_m(a["lat"], a["lng"], b["lat"], b["lng"]) < 150)


def answers(e, a, b):
    """For a "name, district" lookup, another branch with the identical name in that district is an equally right answer."""
    return same(e, a, b) or (T.fold_name(a["name"]) == T.fold_name(b["name"]) and T.fold(a["locality"]) == T.fold(b["locality"] or ""))


def main(db="data/places.db", n=400, seed=7):
    e, rng = Engine(db), random.Random(seed)
    top = e.db.execute("SELECT max(n) FROM places WHERE dropped=0").fetchone()[0]
    rows = []
    while len(rows) < n:
        r = e.fetch([rng.randint(1, top)])
        if r and r[0]["address"] and r[0]["locality"] and 2 <= len(T.fold_name(r[0]["name"]).split()) <= 8:
            rows.append(r[0])

    kinds = {"accents dropped": lambda s: T.strip_accents(s), "accents dropped + typo": lambda s: typo(rng, T.strip_accents(s)), "exact": lambda s: s}

    def loc(r):
        return {"id": r["id"], "name": r["name"], "locality": r["address"]["former_district"], **r["location"]}
    ok_all = True
    print(f"release {e.meta['release']}, {n} places, seed {seed}")
    for label, f in kinds.items():
        qs = [(r, f(r["name"]) + ", " + (T.strip_accents(r["locality"]) if label != "exact" else r["locality"])) for r in rows]
        with ThreadPoolExecutor(4) as ex:
            hits = list(ex.map(lambda q: any(answers(e, q[0], loc(x)) for x in e.search(q[1], limit=5)["results"]), qs))
        print(f"search top-5   {label:24} {sum(hits)/n:.1%}")
        for (r, q), h in list(zip(qs, hits)):
            if not h:
                print("   miss:", q)
        ok_all &= sum(hits) / n >= 0.9 or label == "exact"

    def distort(r):
        name = rng.choice([T.strip_accents, str.upper, str.lower, lambda s: typo(rng, T.strip_accents(s))])(r["name"])
        d = {"name": name}
        k = rng.choice(["address", "coords", "both"])
        if k != "coords":
            d["address"] = rng.choice([str, T.strip_accents])(f"{r['address']}, {r['locality']}")
        if k != "address":
            d["lat"], d["lng"] = r["lat"] + rng.uniform(-.0009, .0009), r["lng"] + rng.uniform(-.0009, .0009)
        return d
    cases = [(r, distort(r)) for r in rows]
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda c: e.validate(**c[1]), cases))
    good = sum(bool(v["place"]) and same(e, r, loc(v["place"])) for (r, _), v in zip(cases, res))
    wrong = sum(bool(v["place"]) and not same(e, r, loc(v["place"])) for (r, _), v in zip(cases, res))
    print(f"validate       distorted, right place   {good/n:.1%}   wrong place {wrong/n:.1%}   not found {(n-good-wrong)/n:.1%}")

    # Fabricated: a real name attached to an address in another part of the country, and invented names at real addresses.
    syl = "khoa vinh bao ngan tram quyen lam hieu dat nhien thao son kiet uyen loc phat hung trieu diep mai".split()
    fake = []
    for i in range(n):
        a, b = rows[i], rows[(i + 137) % n]
        if i % 2:
            fake.append({"name": " ".join(rng.sample(syl, 3)).title() + rng.choice([" Shop", " Cafe", " Studio", " Spa"]), "address": f"{b['address']}, {b['locality']}"})
        elif T.distance_m(a["lat"], a["lng"], b["lat"], b["lng"]) > 20000 and len(T.fold_name(a["name"]).split()) >= 3:
            fake.append({"name": a["name"], "address": f"{b['address']}, {b['locality']}"})
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda c: e.validate(**c), fake))
    fp = [(c, v) for c, v in zip(fake, res) if v["place"]]
    print(f"validate       fabricated, matched anything   {len(fp)/len(fake):.1%} of {len(fake)}")
    for c, v in fp[:12]:
        print("   ", c, "→", v["place"]["name"], "|", v["place"]["address"]["street"], v["match"])
    ok_all &= good / n >= 0.9 and len(fp) / len(fake) <= 0.05
    print("PASS" if ok_all else "FAIL")
    return ok_all


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(not main(a[0] if a else "data/places.db", int(a[1]) if len(a) > 1 else 400, int(a[2]) if len(a) > 2 else 7))
