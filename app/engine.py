"""Search, matching and evidence over places.db."""
import functools
import json
import math
import re
import sqlite3
import threading
from collections import OrderedDict

from rapidfuzz import fuzz, process
from rapidfuzz.distance import DamerauLevenshtein

from . import lexicon as L
from . import text as T

COLS = ("n,id,name,lat,lng,category,path,address,locality,postcode,ward,province,brand,phones,websites,emails,"
        "socials,confidence,status,sources,dropped")
# Ranking looks at hundreds of rows but returns a few, so it reads only what it scores on.
RANK_COLS = "n,name,lat,lng,category,path,confidence"
MATCH_COLS = "n,name,lat,lng,address,locality,ward,province,phones,dropped"
LIKELY_OPEN = 0.5      # existence confidence needed to call a place likely open
MATCH_MIN = 0.68       # match score needed to treat two records as the same place
CANDIDATES = 1200
FOOD = "food_and_drink"
LANDMARK = {"historic_site", "shopping_mall", "market", "farmers_market", "night_market", "flea_market", "park", "airport",
            "train_station", "bus_station", "stadium_arena", "museum", "lake", "beach", "bridge", "monument", "public_plaza",
            "hospital", "college_university", "christian_place_of_worship", "buddhist_place_of_worship", "mountain",
            "amusement_park", "tourist_attraction", "landmark_and_historical_building", "department_store", "theatre_venue"}
EN_LANDMARK = {"market": "cho", "lake": "ho", "airport": "san bay", "bridge": "cau", "park": "cong vien", "museum": "bao tang",
               "university": "dai hoc", "hospital": "benh vien", "pagoda": "chua", "church": "nha tho", "station": "ga",
               "train station": "ga", "bus station": "ben xe", "beach": "bai bien", "stadium": "san van dong"}
VI_BBOX = (8.0, 102.0, 23.6, 110.0)


def _phrases():
    accented, folded = {}, {}
    for keys, cats in L.VI.items():
        for k in keys.split("|"):
            accented[T.lower(k)] = cats.split()
            folded.setdefault(T.fold(k), cats.split())
    return accented, folded


class UnknownProvince(ValueError):
    pass


STREET_WORDS = {"duong", "pho", "d", "street", "st"}
HOUSE = re.compile(r"\d+[a-z]?(?:x\d+[a-z]?)+")


class Engine:
    def __init__(self, path):
        self.path = str(path)
        self.local = threading.local()
        self.meta = dict(self.db.execute("SELECT key,value FROM meta"))
        self.total = int(self.meta["places"])
        self.coarse = int(self.meta.get("cells", 4)) > 4      # datasets built before the 1-degree cells lack them
        self.areas = {}
        for r in self.db.execute("SELECT key,name,kind,province,tag,lat,lng,radius,places FROM areas ORDER BY places DESC"):
            a = dict(zip(("key", "name", "kind", "province", "tag", "lat", "lng", "radius", "places"), r))
            self.areas.setdefault(a["key"], []).append(a)
            bare = T.bare_area(a["key"])
            if bare != a["key"] and not bare.isdigit():
                self.areas.setdefault(bare, []).append(a)
        for v in self.areas.values():
            # "Tân An" means the city before any of the wards that share its name.
            v.sort(key=lambda a: (a["kind"] != "province", not (a["kind"] == "locality" and a["places"] >= self.total / 2200), -a["places"]))
        for old, cap in L.OLD_PROVINCES.items():
            hit = next((a for a in self.areas.get(T.fold_address(cap), []) if a["kind"] == "locality"), None)
            if hit:
                a = {**hit, "name": old, "kind": "former_province", "tag": None, "radius": 30000}
                for k in {T.fold_address(old), T.bare_area(T.fold_address(old))}:
                    # A capital with the same name (Bến Tre) is the better reading; a hamlet is not.
                    if not any(x["kind"] == "locality" and x["places"] >= self.total / 600 for x in self.areas.get(k, [])):
                        self.areas.setdefault(k, []).insert(0, a)
        for name, (la, lo, rad) in L.OLD_DISTRICTS.items():
            self.areas.setdefault(T.fold_address(name), []).insert(0, {
                "key": T.fold_address(name), "name": name, "kind": "former_district", "province": "Thành phố Hồ Chí Minh",
                "tag": None, "lat": la, "lng": lo, "radius": rad, "places": self.total // 100})
        self.accented, self.folded = _phrases()
        self.categories = {c: (p or c, k) for c, p, k in self.db.execute("SELECT category,path,places FROM categories")}
        self.known_cats = {x for p, _ in self.categories.values() for x in p.split()} | set(self.categories)
        for c in self.known_cats:
            w = c.replace("_", " ")
            for form in (w, w + "s", re.sub(r"y$", "ies", w), re.sub(r"(ch|s|x)$", r"\1es", w)):
                self.folded.setdefault(form, [c])
        for k in list(self.folded):  # English plurals of curated phrases
            if len(k) > 2:
                self.folded.setdefault(re.sub(r"(ch|s|x)$", r"\1e", k) + "s", self.folded[k])
        self.dish_acc = {T.lower(d) for d in L.DISHES}
        self.dish_fold = {T.fold(d) for d in L.DISHES}
        self.df = dict(self.db.execute("SELECT term,doc FROM terms WHERE col='name'"))
        self.vocab = [t for t, c in self.df.items() if c >= 2 and len(t) > 3 and not t[0].isdigit()]
        self.by_len = {}
        for t in self.vocab:
            self.by_len.setdefault(len(t), []).append(t)
        self.areas_max_words = max(len(k.split()) for k in self.areas)

    @property
    def db(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = self.local.c = sqlite3.connect(f"file:{self.path}?mode=ro&immutable=1", uri=True, check_same_thread=False)
            c.execute("PRAGMA mmap_size=4000000000")
            c.execute("PRAGMA cache_size=-4000")
        return c

    # ---------- helpers ----------
    def idf(self, t):
        return math.log(1 + self.total / (1 + self.df.get(t, 0)))

    @functools.lru_cache(20000)
    def spell(self, tok):
        """Closest indexed words for a word that is unknown or very rare."""
        if len(tok) < 4 or tok[0].isdigit() or self.df.get(tok, 0) >= 25:
            return ()
        pool = [t for n in (len(tok) - 1, len(tok), len(tok) + 1) for t in self.by_len.get(n, ())]
        hits = process.extract(tok, pool, scorer=DamerauLevenshtein.distance, score_cutoff=1 if len(tok) < 8 else 2, limit=12)
        hits.sort(key=lambda h: (h[1], -self.df[h[0]]))
        return tuple(h[0] for h in hits[:4] if h[0] != tok)

    def rows(self, match, limit=CANDIDATES, cols=RANK_COLS, dropped=False):
        """Best-evidence-first rows for an FTS expression. Dropped places are stored after all live ones."""
        ns = [r[0] for r in self.db.execute("SELECT rowid FROM fts WHERE fts MATCH ? AND rowid<=? ORDER BY rowid LIMIT ?",
                                               (match or "tag:live", 1 << 60 if dropped else self.total, limit))]
        return self.fetch(ns, cols)

    def fetch(self, ns, cols=COLS):
        out = []
        for i in range(0, len(ns), 900):
            part = ns[i:i + 900]
            out += self.db.execute(f"SELECT {cols} FROM places WHERE n IN ({','.join('?' * len(part))}) ORDER BY n", part).fetchall()
        keys = cols.split(",")
        return [dict(zip(keys, r)) for r in out]

    def by_id(self, pid):
        keys = COLS.split(",")
        r = self.db.execute(f"SELECT {COLS} FROM places WHERE id=?", (pid,)).fetchone()
        if not r:
            a = self.db.execute("SELECT id FROM aliases WHERE old_id=?", (pid,)).fetchone()
            r = a and self.db.execute(f"SELECT {COLS} FROM places WHERE id=?", a).fetchone()
        return dict(zip(keys, r)) if r else None

    # ---------- presentation ----------
    def public(self, r, dist=None, score=None):
        j = lambda k: json.loads(r[k]) if r[k] else []
        out = {"id": r["id"], "name": r["name"], "category": r["category"],
               "location": {"lat": r["lat"], "lng": r["lng"]},
               "address": {"street": r["address"], "former_district": r["locality"], "ward": r["ward"],
                           "province": r["province"], "postcode": r["postcode"], "country": "VN"},
               "phones": j("phones"), "websites": j("websites"), "emails": j("emails"), "socials": j("socials"),
               "brand": r["brand"], "existence_confidence": round(r["confidence"], 3), "status": self.status(r)[0],
               "sources": j("sources")}
        if dist is not None:
            out["distance_m"] = round(dist)
        if score is not None:
            out["score"] = round(score, 3)
        return out

    def status(self, r):
        src = json.loads(r["sources"] or "[]")
        why = ["multiple_sources" if len({s["dataset"] for s in src}) > 1 else "single_source",
               "dropped_from_latest_release" if r["dropped"] else "in_latest_release"]
        if r["status"] and "closed" in r["status"]:
            return "closed", why + ["source_marks_" + r["status"]]
        if r["status"] == "open":
            why.append("source_marks_open")
        strong = r["confidence"] >= LIKELY_OPEN
        why.append("existence_confidence_ok" if strong else "existence_confidence_low")
        return ("likely_open" if strong and not r["dropped"] else "unknown"), why

    # ---------- query understanding ----------
    def _area(self, words, hint=None):
        """Area whose name is exactly these words."""
        c = self.areas.get(" ".join(words))
        if not c:
            return None
        if hint:
            c = [a for a in c if a["province"] == hint["province"]] or c
        return c[0]

    def _tail_area(self, words, min_places):
        """Longest area name at the end of the words, e.g. "... quan 1 ho chi minh"."""
        for size in range(min(self.areas_max_words, len(words)), 0, -1):
            a = self._area(words[-size:])
            if a and a["places"] >= min_places * (3 if a["kind"] == "ward" else 1):
                rest = words[:-size]
                if a["kind"] in ("province", "former_province") and rest:
                    for s2 in range(min(5, len(rest)), 0, -1):
                        inner = self.areas.get(" ".join(rest[-s2:]))
                        inner = inner and [x for x in inner if x["province"] == a["province"] and x["kind"] != "province"]
                        if inner:
                            return inner[0], rest[:-s2]
                return a, rest
        return None, words

    def parse(self, q):
        low = T.lower(q)
        accents = T.has_accents(low)
        s = " " + re.sub(r"[?!\"“”();:]", " ", low) + " "
        s = re.sub(r"\s+", " ", s)
        s = re.sub(r"(?<!thành) (?:đường|phố|street)(?= )", "", s)
        plain = T.strip_accents(s)
        out = {"categories": [], "text": "", "area": None, "near": None, "near_me": False, "ignored": [], "dish": None}

        def take(phrases):
            """Remove the first phrase present (longest first); respects accents when the user typed them."""
            nonlocal s, plain
            for p in sorted(phrases, key=len, reverse=True):
                f = T.strip_accents(p)
                hay, needle = (s, p) if accents and p != f else (plain, f)
                if accents and p == f:
                    hay = s
                i = hay.find(f" {needle} ")
                if i >= 0:
                    s = s[:i] + " " + s[i + len(needle) + 2:]
                    plain = T.strip_accents(s)
                    return p
            return None

        if take(L.NEAR_ME):
            out["near_me"] = True
        while (u := take(L.UNSUPPORTED)):
            out["ignored"].append(u)

        # Split on the last preposition: everything after "gần"/"near" is a landmark, after "ở"/"in" an area.
        def split(words):
            best = None
            for w in words:
                f = T.strip_accents(w)
                hay, needle = (s, w) if accents else (plain, f)
                i = hay.rfind(f" {needle} ")
                if i >= 0 and (best is None or i > best[0] or (i == best[0] and len(needle) > best[1])):
                    best = (i, len(needle))
            if best and s[best[0] + best[1] + 2:].strip():
                return s[:best[0]] + " ", " " + s[best[0] + best[1] + 2:].strip() + " "
            return None

        clean = lambda x: T.fold_address(x, streets=False).split()
        if (sp := split(L.NEAR)):
            s, tail = sp
            words = clean(tail)
            out["near"] = " ".join(T.fold_name(tail).split())
            a, rest = self._tail_area(words, 1)
            if a and not rest:
                out["area"], out["near"] = a, None
            elif a and rest and a["places"] >= 500:
                out["split"] = (T.fold_name(" ".join(rest)), a)
            out["near_raw"] = tail.strip()
        elif (sp := split(L.IN)):
            a, rest = self._tail_area(clean(sp[1]), 1)
            if a and not rest:
                s, out["area"] = sp[0], a
        plain = T.strip_accents(s)
        if not out["area"] and not out["near"]:
            words = clean(s)
            head_dish = " ".join(words) in self.dish_fold
            explicit = re.search(r"\b(quan|huyen|phuong|thanh pho|tinh|thi xa) \S+", " ".join(words))
            a, rest = (None, words) if head_dish else self._tail_area(words, 1 if explicit else self.total / 2200)
            if a and rest and not any(" ".join(words[-k:]) in self.dish_fold for k in (2, 3)):
                n_drop = len(words) - len(rest)
                raw = s.replace(",", " ").split()
                # Remove the same words from the accented string by matching the folded tail.
                while raw and len(clean(" ".join(raw))) > len(rest):
                    raw.pop()
                if clean(" ".join(raw)) == rest or n_drop:
                    s, out["area"] = " " + " ".join(raw) + " ", a
                    plain = T.strip_accents(s)
            elif a and not rest:
                s, plain, out["area"] = " ", " ", a

        s = re.sub(r"\s+", " ", s.replace(",", " "))
        plain = T.strip_accents(s)
        out["literal"] = T.fold_name(s)
        no_dish = any(f" {x} " in s or f" {T.strip_accents(x)} " in s for x in L.NOT_DISH)
        dish = None if no_dish else take([d for d in self.dish_acc if f" {T.strip_accents(d)} " in plain])
        if dish:
            out["dish"] = T.fold_name(dish)
        else:
            words = T.fold(s).split()
            found = None
            for size in range(min(5, len(words)), 0, -1):
                for i in range(len(words) - size + 1):
                    f = " ".join(words[i:i + size])
                    if f in self.folded:
                        raw = s.split()
                        orig = " ".join(raw[i:i + size]) if len(raw) == len(words) else f
                        if accents and T.has_accents(orig) and orig not in self.accented:
                            continue
                        found = (self.accented.get(orig) or self.folded[f], f, words[:i] + words[i + size:])
                        break
                if found:
                    break
            if found:
                out["categories"] = [c for c in found[0] if c in self.known_cats]
                out["cat_words"] = T.fold_name(found[1])
                s = " " + " ".join(found[2]) + " "
                plain = s
        while take(L.FILLER) and s.strip():
            pass
        out["text"] = T.fold_name(s)
        return out

    def landmark(self, text, area=None):
        """Resolve a landmark name through well-known kinds of places."""
        for en, vi in L.LANDMARK_ALIASES.items():
            if en in text and (hit := self._landmark(vi, area)):
                return self.fetch([hit[1]["n"]])[0], 1.0
        hit = self._landmark(text, area)
        for en, vi in EN_LANDMARK.items():
            m = re.fullmatch(rf"(.+) {en}|{en} (?:of )?(.+)", text)
            if m:
                alt = self._landmark(f"{vi} {m.group(1) or m.group(2)}", area)
                if alt and (not hit or alt[0] >= hit[0]):
                    hit = alt
        return (self.fetch([hit[1]["n"]])[0], hit[2]) if hit else (None, 0)

    def _landmark(self, text, area):
        toks = text.split()
        if not toks:
            return None
        base = " AND ".join(self._tok("name", t) for t in toks)
        if area and area["tag"]:
            base += f" AND tag:{area['tag']}"
        cats = " OR ".join("c" + T.slug(c) for c in LANDMARK)
        pool = {}
        for expr, bonus in ((f"{base} AND tag:({cats})", 0.25), (base, 0)):
            for r in self.rows(expr, 300):
                if r["n"] not in pool:
                    fit = fuzz.ratio(text, T.fold_name(r["name"])) / 100
                    pool[r["n"]] = [fit + bonus + 0.25 * r["confidence"], r, fit]
        if not pool:
            return None
        # One stray record can carry a landmark's name; trust the spot where many matching records agree.
        for c in pool.values():
            near = sum(abs(c[1]["lat"] - o[1]["lat"]) < 0.005 and abs(c[1]["lng"] - o[1]["lng"]) < 0.005 for o in pool.values())
            c[0] += 0.12 * math.log2(near)
        best = max(pool.values(), key=lambda c: c[0])
        return tuple(best) if best[0] >= 0.75 else None

    def _tok(self, col, t):
        alts = [t, *self.spell(t)]
        return f"{col}:({' OR '.join(alts)})" if len(alts) > 1 else f"{col}:{t}"

    # ---------- search ----------
    def search(self, query="", lat=None, lng=None, radius_m=None, bbox=None, categories=None, province=None,
               min_confidence=0.0, has=(), limit=10, offset=0):
        p = self.parse(query) if query else {"categories": [], "text": "", "area": None, "near": None, "near_me": False,
                                             "ignored": [], "dish": None}
        warnings = []
        cats = list(categories or p["categories"])
        center = (lat, lng) if lat is not None else None
        strict = radius_m is not None and center is not None
        center_label, area, prov = None, p["area"], None
        if province:
            prov = self._area(T.fold_address(province).split())
            if not prov or prov["kind"] not in ("province", "former_province"):
                raise UnknownProvince(province)
            area = prov
        if p["near"] and center is None:
            # "chợ Bến Thành" is one name, "Landmark 81 Bình Thạnh" is a name plus an area: prefer whichever fits a real name better.
            lm, fit = self.landmark(p["near"], area)
            if p.get("split") and fit < 0.9:
                lm2, fit2 = self.landmark(*p["split"])
                if fit2 > fit:
                    lm = lm2
            if lm:
                center, center_label = (lm["lat"], lm["lng"]), {"id": lm["id"], "name": lm["name"]}
                area = prov if prov and prov["tag"] else None      # an explicit province filter still holds
            else:
                warnings.append(f"Landmark not recognised: {p.get('near_raw', p['near'])}")
                p["text"] = (p["text"] + " " + p["near"]).strip()
        if p["near_me"] and center is None:
            warnings.append("The query says 'near me' but no lat/lng was given.")
        if p["ignored"]:
            warnings.append("The data cannot answer these words, so they were ignored: " + ", ".join(p["ignored"]))
        if center is not None and lat is not None and not p["near"] and p["area"]:
            pass    # an area named in the query still applies on top of the caller's centre
        base = []
        for h in has:
            base.append(f"tag:has{h}")
        if area and area["tag"]:
            base.append(f"tag:{area['tag']}")
        box = tuple(bbox) if bbox else None
        if area and not area["tag"] and center is None:
            center, radius_m, strict = (area["lat"], area["lng"]), radius_m or area["radius"], True

        words = " ".join(x for x in (p["dish"], p["text"]) if x).split()
        cat_expr, cat_set = None, set(cats)
        by_word = bool(cats and not categories and p.get("cat_words"))
        if cats:
            cat_expr = "tag:(" + " OR ".join("c" + T.slug(c) for c in cats) + ")"
            if by_word:
                cat_expr = f"({cat_expr} OR name:({' AND '.join(p['cat_words'].split())}))"
        elif p["dish"]:
            cat_expr = f"tag:(c{T.slug(FOOD)})"

        # The address index joins house numbers ("106/5" is "106x5") and drops street words, so address terms follow it.
        in_addr = T.fold_address(query or "").split()
        houses = [h.split("x") for h in in_addr if HOUSE.fullmatch(h)]
        dish_words = (p["dish"] or "").split()
        terms, i = [], 0        # (expression, rare enough to keep when relaxing)
        while i < len(words):
            w = words[i]
            h = next((h for h in houses if words[i:i + len(h)] == h), None)
            if h:
                terms.append((f"(addr:{'x'.join(h)} OR ({' AND '.join('name:' + x for x in h)}))", True))
                i += len(h)
                continue
            if not (w in STREET_WORDS and w not in in_addr and len(words) > 1 and w not in dish_words):
                terms.append((f"({self._tok('name', w)} OR addr:{w})", self.idf(w) > 3))
            i += 1

        def run(r, any_word):
            expr = list(base)
            b = box
            if center is not None and r:
                dla = r / 111320
                dlo = r / (111320 * math.cos(math.radians(center[0])))
                c = (center[0] - dla, center[1] - dlo, center[0] + dla, center[1] + dlo)
                b = c if not box else (max(box[0], c[0]), max(box[1], c[1]), min(box[2], c[2]), min(box[3], c[3]))
                if b[0] > b[2] or b[1] > b[3]:
                    return []
            if b:
                cells = T.cells_for_box(*b, coarse=self.coarse)
                if cells == []:
                    return []       # wholly outside the indexed area
                if cells:
                    expr.append("tag:(" + " OR ".join(cells) + ")")
            if terms:
                if any_word:
                    expr.append("(" + " OR ".join(e for e, rare in terms if rare or not any(x[1] for x in terms)) + ")")
                else:
                    expr += [e for e, _ in terms]
            if cat_expr and not (any_word and words and not p["dish"]):
                expr.append(cat_expr)
            got = []
            for x in self.rows(" AND ".join(expr)):
                if b and not (b[0] <= x["lat"] <= b[2] and b[1] <= x["lng"] <= b[3]):
                    continue
                d = T.distance_m(*center, x["lat"], x["lng"]) if center is not None else None
                if d is not None and r and d > r:
                    continue
                if by_word and p["cat_words"] not in T.fold_name(x["name"]) and not cat_set & {x["category"], *(x["path"] or "").split()}:
                    continue    # the words are there but not as a phrase
                if x["confidence"] >= min_confidence:
                    got.append((x, d))
            return got

        need = offset + limit
        relaxed = False
        if center is None:
            steps = [None]
        elif strict:
            # Start small so dense areas still return the nearest places, then widen to the caller's limit.
            steps = [r for r in (400, 1500, 6000) if r < radius_m] + [radius_m]
        else:
            steps = [400, 1200, 3000, 10000] + ([None] if words else [])
        found, used = [], None
        for r in steps:
            found, used = run(r, False), r
            if len(found) >= max(need * 3, 30) or (len(found) >= need and not words):
                break
        if not found and len(words) > 0:
            found = run(steps[-1], True)
            relaxed = bool(found)

        # The whole query may simply be a name ("Địa Ốc Water", "Phở Hà Nội"), so also look it up as written.
        lit = p.get("literal", "")
        if len(lit.split()) >= 2 and not p["near"] and not categories:
            have = {x["n"] for x, _ in found}
            ws = lit.split()
            expr = [*base, *(self._tok("name", w) for w in ws)]
            b, r = box, radius_m if center is not None else None
            extra = self.rows(" AND ".join(expr), 400)
            if not extra and len(ws) >= 3 and not found:
                rare = sorted(ws, key=self.idf)[:-1]      # one word may be misspelt beyond repair
                extra = self.rows(" AND ".join([*base, *(self._tok("name", w) for w in rare)]), 400)
            for x in extra:
                d = T.distance_m(*center, x["lat"], x["lng"]) if center is not None else None
                if (x["n"] in have or x["confidence"] < min_confidence or (d is not None and r and d > r)
                        or (b and not (b[0] <= x["lat"] <= b[2] and b[1] <= x["lng"] <= b[3]))):
                    continue
                found.append((x, d))

        q_name = " ".join(words)
        wsum = sum(self.idf(w) for w in words) or 1
        scale = max(150.0, (used or 5000) / 2)
        scored = []
        for x, d in found:
            nm = T.fold_name(x["name"])
            score, total = 0.25 * x["confidence"], 0.25
            if words:
                toks = nm.split()
                cover = 0
                for w in words:
                    best = 1.0 if w in toks else max((fuzz.ratio(w, t) / 100 for t in toks), default=0)
                    cover += self.idf(w) * (best if best >= 0.75 else 0)
                full = (p.get("cat_words", "") + " " + q_name).strip()
                close = max(fuzz.ratio(q_name, nm), fuzz.ratio(full, nm), fuzz.token_sort_ratio(full, nm)) / 100
                score += 0.55 * (0.65 * cover / wsum + 0.35 * close)
                total += 0.55
            if cats:
                path = (x["path"] or "").split() + [x["category"]]
                named = p.get("cat_words") and f" {p['cat_words']} " in f" {nm} "
                score += 0.2 * ((1.0 if named else 0.85) if any(c in path for c in cats) else 0.45)
                total += 0.2
            if d is not None:
                score += 0.35 * math.exp(-d / scale)
                total += 0.35
            score /= total
            if lit and " " in lit and (ns := self.name_score(lit, nm)) >= 0.8:
                score = max(score, 0.6 + 0.38 * ns * (0.9 + 0.1 * x["confidence"]))
            scored.append((score, x, d))
        scored.sort(key=lambda t: (-t[0], t[1]["n"]))
        # The source lists some places twice; keep the best supported copy.
        out, seen = [], []
        for sc, x, d in scored:
            key = T.fold_name(x["name"])
            if any(k == key and T.distance_m(a, o, x["lat"], x["lng"]) < 60 for k, a, o in seen):
                continue
            seen.append((key, x["lat"], x["lng"]))
            out.append((x["n"], d, sc))
            if len(out) >= need:
                break
        out = out[offset:]
        full = {r["n"]: r for r in self.fetch([n for n, _, _ in out])}
        out = [self.public(full[n], d, sc) for n, d, sc in out]
        interp = {"text": q_name or None, "categories": cats, "near": center_label,
                  "area": {k: area[k] for k in ("name", "kind", "province")} if area else None,
                  "center": {"lat": round(center[0], 6), "lng": round(center[1], 6)} if center is not None else None,
                  "radius_m": round(used) if used else None, "ignored": p["ignored"]}
        return {"results": out, "interpreted": interp, "relaxed": relaxed, "warnings": warnings}

    # ---------- matching ----------
    def name_score(self, a, b):
        """Similarity of two folded names, weighted so distinctive words matter more than 'cafe' or 'shop'."""
        ta, tb = a.split(), b.split()
        if not ta or not tb:
            return 0.0
        if a == b or a.replace(" ", "") == b.replace(" ", ""):
            return 1.0

        def cover(x, y):
            tot = hit = 0.0
            for w in x:
                i = self.idf(w)
                tot += i
                if w in y:
                    hit += i
                elif len(w) > 3:        # short words must match exactly
                    hit += i * max([fuzz.ratio(w, v, score_cutoff=75) for v in y]) / 100
            return hit / tot
        f, g = cover(ta, tb), cover(tb, ta)
        return 0.6 * min(f, g) + 0.25 * max(f, g) + 0.15 * fuzz.ratio(a, b) / 100

    def match(self, name, address=None, lat=None, lng=None, phone=None):
        """Best (score, row, detail) for a business record, or (0, None, {})."""
        nm = T.fold_name(name)
        toks = [t for t in nm.split() if t]
        cand = {}
        pk = T.phone_key(phone) if phone else None
        if pk:
            for r in self.fetch([x[0] for x in self.db.execute("SELECT n FROM phones WHERE key=? ORDER BY n LIMIT 200", (pk,))], MATCH_COLS):
                cand[r["n"]] = r
        hotline = len(cand) > 3      # a number shared by many places proves the brand, not the branch
        fa = T.fold_address(address) if address else ""
        area, street_part = None, []
        if fa:
            area, street_part = self._tail_area(re.sub(r"\b(viet nam|vietnam|vn|\d{5,6})\b", " ", fa).split(), 1)
        rare = sorted(set(toks), key=self.idf, reverse=True)
        any_name = "(" + " OR ".join(self._tok("name", t) for t in rare[:4]) + ")" if rare else None
        all_name = " AND ".join(self._tok("name", t) for t in rare) if rare else None
        two = " AND ".join(self._tok("name", t) for t in rare[:2]) if rare else None
        exprs = []
        if any_name:
            if lat is not None:
                cells = T.cells_for_box(lat - 0.006, lng - 0.006, lat + 0.006, lng + 0.006)
                if cells:
                    exprs.append((f"{any_name} AND tag:({' OR '.join(cells)})", 400))
            if area and area["tag"]:
                exprs += [(f"{all_name} AND tag:{area['tag']}", 200), (f"{two} AND tag:{area['tag']}", 300)]
            if fa:
                street = [t for t in street_part if t.isalpha() and len(t) > 1][:3]
                if street:
                    inside = f" AND tag:{area['tag']}" if area and area["tag"] else ""
                    exprs.append((f"{any_name} AND addr:({' AND '.join(street)}){inside}", 300))
            if lat is None:
                exprs += [(all_name, 400), (two, 300)]
        for e, k in dict(sorted(exprs, key=lambda x: x[1])).items():
            for r in self.rows(e, k, MATCH_COLS, dropped=True):
                cand[r["n"]] = r
        hn = T.house_number(fa) if fa else None
        best = (0.0, None, {})
        for r in cand.values():
            ns = self.name_score(nm, T.fold_name(r["name"]))
            if ns < 0.45:
                continue
            det = {"name": round(ns, 3)}
            loc = []
            if fa:
                ra = " ".join(T.fold_address(x) for x in (r["address"], r["locality"], r["ward"], r["province"]) if x)
                want, have = [t for t in fa.split() if t not in ("viet", "nam", "vn")], set(ra.split())
                street = sum(self.idf(t) for t in want if t in have) / (sum(self.idf(t) for t in want) or 1)
                rh = T.house_number(T.fold_address(r["address"] or ""))
                if hn and rh:
                    street = 0.55 * street + (0.45 if hn == rh else 0.0)
                det["address"] = round(street, 3)
                loc.append(street)
            if lat is not None:
                d = T.distance_m(lat, lng, r["lat"], r["lng"])
                det["distance_m"] = round(d)
                loc.append(math.exp(-(d / 350) ** 2) if d < 1500 else 0.0)
            same_phone = pk and pk in {T.phone_key(x) for x in json.loads(r["phones"] or "[]")}
            if phone:
                det["phone"] = bool(same_phone)
            place = max(loc) if loc else 0
            if same_phone and not hotline:
                place = max(place, 0.95)
            elif same_phone and not loc:
                place = 0.6
            score = 0.62 * ns + 0.38 * place
            if place < 0.3:      # same name somewhere else is a different branch
                score = min(score, 0.5)
            if ns < 0.6:
                score = min(score, 0.6)
            score -= 0.02 * r["dropped"]
            if score > best[0] or (score == best[0] and best[1] and r["n"] < best[1]["n"]):
                best = (score, r, det)
        return (best[0], self.fetch([best[1]["n"]])[0], best[2]) if best[1] else best

    def validate(self, name, address=None, lat=None, lng=None, phone=None):
        score, r, det = self.match(name, address, lat, lng, phone)
        if not r or score < MATCH_MIN:
            return {"status": "not_found", "match": None, "existence_confidence": None, "reasons": ["no_match"],
                    "place": None, "as_of": None, "closest": {"name": r["name"], "score": round(score, 3)} if r else None}
        status, why = self.status(r)
        dates = [s["updated"] for s in json.loads(r["sources"] or "[]") if s["updated"]]
        return {"status": status, "match": {"score": round(score, 3), **det}, "existence_confidence": round(r["confidence"], 3),
                "reasons": ["record_matched", *why], "place": self.public(r), "as_of": max(dates, default=None), "closest": None}

    ATTRS = ("phone", "website", "email", "socials", "category", "coordinates", "address", "brand")

    def enrich(self, name, address=None, lat=None, lng=None, phone=None, attributes=None):
        want = list(dict.fromkeys(attributes or self.ATTRS))
        score, r, det = self.match(name, address, lat, lng, phone)
        if not r or score < MATCH_MIN:
            return {"matched": False, "match": None, "place_id": None, "attributes": {}, "missing": want}
        p = self.public(r)
        src = p["sources"]
        meta = {"source": src[0]["dataset"] if src else None, "as_of": src[0]["updated"] if src else None,
                "confidence": "high" if score >= 0.88 and r["confidence"] >= 0.75 else
                "medium" if r["confidence"] >= LIKELY_OPEN else "low"}
        vals = {"phone": p["phones"], "website": p["websites"], "email": p["emails"], "socials": p["socials"],
                "category": p["category"], "coordinates": p["location"], "address": p["address"], "brand": p["brand"]}
        return {"matched": True, "match": {"score": round(score, 3), **det}, "place_id": p["id"], "name": p["name"],
                "attributes": {k: {"value": vals[k], **meta} for k in want if vals[k]},
                "missing": [k for k in want if not vals[k]]}

    # ---------- changes ----------
    CHANGE_TYPES = ("added", "removed", "closed", "reopened", "moved", "renamed", "contact_changed")

    def changes(self, types=None, province=None, category=None, lat=None, lng=None, radius_m=None, cursor=0, limit=50):
        q, a = ["seq>?"], [cursor]
        if types:
            q.append(f"type IN ({','.join('?' * len(types))})")
            a += types
        if province:
            pr = self._area(T.fold_address(province).split())
            q.append("province=?")
            a.append(pr["province"] if pr else province)
        if category:
            q.append("category=?")
            a.append(category)
        if lat is not None:
            r = radius_m or 1000
            dla, dlo = r / 111320, r / (111320 * math.cos(math.radians(lat)))
            q.append("lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?")
            a += [lat - dla, lat + dla, lng - dlo, lng + dlo]
        out, last, more = [], cursor, False
        for row in self.db.execute(f"SELECT seq,type,id,name,category,lat,lng,ward,province,before,after FROM changes "
                                   f"WHERE {' AND '.join(q)} ORDER BY seq", a):
            if lat is not None and T.distance_m(lat, lng, row[5], row[6]) > (radius_m or 1000):
                continue
            if len(out) == limit:
                more = True
                break
            last = row[0]
            out.append({"type": row[1], "place_id": row[2], "name": row[3], "category": row[4],
                        "location": {"lat": row[5], "lng": row[6]}, "ward": row[7], "province": row[8],
                        "before": json.loads(row[9]) if row[9] else None, "after": json.loads(row[10]) if row[10] else None})
        return {"changes": out, "next_cursor": last if more else None,
                "from_release": self.meta["previous_release"], "to_release": self.meta["release"]}
