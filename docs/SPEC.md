# Toado: product plan and specification (v1.2)

*Working name, from "tọa độ" (coordinates). Trademark and domain availability have not been checked.*

## 1. Why this product

**Reference products**

| | What we take from it | What we do differently |
|---|---|---|
| Exa | One natural-language search call built for AI agents, content returned inline, usage-based pricing, MCP | We search physical places, not web pages |
| Voygr | Validate and enrich a business record; status plus confidence plus reason codes; bulk CSV jobs; self-serve keys | Voygr's client describes **US** businesses. We start with Vietnam |
| Mireye | Facts about a location where every value has a source, date and status; named field groups; `ok` and `absent` kept apart | Mireye covers **US** locations with US government sources. We use open global data for Vietnam |

Research note: exa.ai, voygr.tech and mireye.com could not be opened from the build environment. Exa facts come from web
search summaries; Voygr facts come from its public `voygr-tech/dev-tools` README; Mireye facts come from the README and agent skill in its public `Mireye-Labs/mireye-earth-mcp` repository. Check all three sites before
making any public comparison.

**Problem.** AI agents, delivery apps and sales teams working in Vietnam need to know which places exist,
where they are, and whether a record they hold is still good. Local queries are hard for generic tools:
accents get dropped, addresses are alley-style (`106/5 Lê Thị Hồng Gấm`), and the 2025 administrative reform
removed districts that everybody still uses.

**Users**

1. Agent developers who need a place tool their model can call.
2. Operations and data teams cleaning a store, merchant or lead list.
3. Analysts who watch places open, close or move in an area.

**Approach to location data (phase 1).** Build on open data (Overture Maps Places, monthly releases) with
full provenance, and add value in query understanding, record matching, evidence-based status and release-to-release
change tracking. Live web and phone verification is phase 2.

## 2. Scope

### In v1

| ID | Capability | Interface |
|---|---|---|
| F1 | Natural-language search, Vietnamese or English, with or without accents | `POST /v1/search` |
| F2 | Validate a record: does it match a known place, and what is its status | `POST /v1/validate` |
| F3 | Enrich a record with phone, website, email, socials, category, coordinates | `POST /v1/enrich` |
| F4 | Look up one place | `GET /v1/places/{id}` |
| F5 | Changes between data releases | `GET /v1/changes` |
| F6 | Bulk validate or enrich, JSON or CSV, up to 10,000 rows | `/v1/jobs` |
| F7 | Self-serve keys, credits, rate limits | `POST /v1/keys`, `GET /v1/usage` |
| F8 | Agent access | `/mcp`, `/llms.txt`, `/openapi.json` |
| F10 | Site facts: terrain, water, land, power, access and places at a point (v1.1) | `POST /v1/site`, `describe_site` in MCP |
| F9 | Website: landing, map playground, docs, bulk upload | `/`, `/playground`, `/docs`, `/bulk` |

### Not in v1

Payment collection, email delivery, live web crawling, phone calls, opening hours (absent from the source
data), routing, countries other than Vietnam, neural embeddings.

## 3. Behaviour

### 3.1 Search

`query` is parsed into **category**, **area or landmark**, and **leftover name words**. The response returns that
interpretation so a caller can see and correct it. Explicit parameters always win over parsed ones.

- `cà phê gần chợ Bến Thành` → category `cafe`, centre = Bến Thành market.
- `hotels in Da Nang` → category `hotel`, area = Đà Nẵng.
- `pho quan 1` → matches without accents; legacy district "Quận 1" resolves.
- Radius or box filters are strict: nothing outside is returned.
- When strict matching finds nothing, words are relaxed and `relaxed: true` is returned.

### 3.2 Validate

Input: `name` plus at least one of `address`, `lat`/`lng` or `phone`.

| `status` | Rule |
|---|---|
| `likely_open` | Matched; not flagged closed; in the latest release; existence confidence of 0.5 or higher |
| `closed` | Matched; the source marks it permanently or temporarily closed |
| `unknown` | Matched, but evidence is weak, or the record was dropped from the latest release |
| `not_found` | No match good enough. **This does not prove the business does not exist** |

Every response carries `match.score`, `existence_confidence`, reason codes, sources and `as_of` date.
Scores are heuristics over open data, not calibrated probabilities, and the docs must say so.

**Known limit, found while profiling the data.** Of 1,773,565 places, the source marks only 14 as closed and 285 as open.
99% of records come from one source (Meta), and their dates reflect when Meta exported them, not when somebody checked.
So v1 cannot detect most closures. The status is therefore called `likely_open`, not `open`, and the site says why.
Closing this gap is the first item after v1, and it is the main thing Voygr sells.

### 3.3 Enrich

Returns only values present in the data, each with `source`, `as_of` and `confidence`. Never invents a value:
missing attributes are listed in `missing`.

### 3.4 Changes

Compares the two latest releases by stable place ID. Types: `added`, `removed`, `closed`, `reopened`, `moved` (over 50 m),
`renamed`, `contact_changed`. A place that only received a new ID is linked to its old one, not reported as added and removed.
`removed` means the source dropped the record, not that the business closed.

### 3.5 Credits and limits

| Call | Credits |
|---|---|
| search, validate, site, enrich (matched) | 1 |
| validate with `verify: true`, when a website was checked | 3 |
| enrich with no match, place lookup, changes, usage | 0 |
| bulk row | same as the single call |

Free key: 1,000 credits a month, 5 requests per second. Over the limit → `429` with `Retry-After`; out of credits → `402`.
Purchased credits (v1.2) never expire and are used when a charge no longer fits in the month's free credits.
Responses with errors are never charged.

### 3.6 Errors

`{"error": {"code": "...", "message": "..."}, "request_id": "..."}` for every 4xx and 5xx.

### 3.7 Site facts (v1.1)

Input: exactly one of `lat` with `lng`, a landmark in `place`, or a `place_id`; optionally `groups`. One credit; refusals are free.

| Group | Fields | Source |
|---|---|---|
| `admin` | ward, province | Overture divisions |
| `terrain` | elevation, height above surroundings, relief within 300 m | Copernicus GLO-90 |
| `water` | nearest waterway, waterbody, sea | OpenStreetMap via Overture |
| `land` | land cover here and within 500 m; mapped land use | ESA WorldCover 2021; OpenStreetMap |
| `power` | nearest substation, line, plant, with voltage where mapped | OpenStreetMap |
| `access` | nearest bus stop, airport | OpenStreetMap |
| `places` | known places within 500 m by group | Overture places |

Each field has `status`, `value`, `source`, `as_of` when known, and a `note` stating its limit. `absent` means not mapped, never "not there".
Distances are straight lines.

**Left out, because no nationwide open source was found and checked:** flood zones, land parcels and ownership, planning maps, land prices,
driving times. `height_above_surroundings` is not a flood measure and the output says so.

### 3.8 The business around the API (v1.2)

Architectural choices and who made them are in [DECISIONS.md](DECISIONS.md).

**Billing.** Credit packs are sold through a merchant of record (Lemon Squeezy or Paddle, by setting). `/dashboard` asks
`POST /v1/billing/checkout` for the provider's checkout link, which carries the key ID. The provider calls
`POST /webhooks/billing`; the signature is checked in constant time against the raw body, the order is credited exactly once,
and a refund notice takes the unused credits back. Orders for an unknown key or product are acknowledged, logged as errors and
not credited. Billing is off until the provider, secret and pack links are all set.

**Account.** The key is the login. `/dashboard` shows usage, balance and purchases and can replace the key's secret
(`POST /v1/keys/rotate`), which keeps credits and history. The owner's tool is `python -m app.admin`.

**Live verification.** `verify: true` on validate reads the matched place's own website (never social networks or
marketplaces) and adds `verification` with `result` (`live`, `parked`, `domain_gone`, `page_missing`, `blocked`,
`unreachable`, `not_checkable`, `not_checked`) and, for a live page, `signals` (names the business, phone on page, closing
notice, moved to another site). It can move a status between `likely_open` and `unknown` and never to `closed`. A place
dropped from the latest data release is not revived by its website. Results are reused for 30 days, failures for 1 day.
The fetcher connects only to public addresses on ports 80 and 443, pins the address it checked, re-checks every redirect,
honours robots.txt, and gives up after 300 KB or 8 seconds. `python -m app.verify --limit N` pre-checks sites in a batch.

**Pages.** `/pricing`, `/dashboard`, `/terms`, `/privacy`. The legal pages say "Draft" until `TOADO_LEGAL_NAME` and
`TOADO_CONTACT` are set.

Definition of done for v1.2:

- B1 A paid order credits the right key once, however often the notice is repeated. B2 A forged, altered, unsigned or stale notice is refused.
- B3 Free credits are used first; refunds of a call or bulk row go back to where the charge came from. B4 An existing account database upgrades in place.
- V1 The fetcher refuses private, loopback, link-local and non-web addresses, including through redirects. V2 Each outcome maps to the documented status change.
- V3 A check is charged only when a website was read, and a second check within 30 days does not fetch again. V4 Broken name lookups on the server are never read as dead domains.
- W1 The new pages work at phone and desktop widths with no console errors.
- X1 A purchase through the real provider's sandbox. **Needs the owner's merchant account.** X2 Verification against real business websites. **Not possible from the build environment.**

## 4. Architecture

```
Overture S3 ──extract──> parquet ──build──> places.db (read-only, one file per release pair)
                                                 │
  browser / curl / MCP client ──> FastAPI ───────┤
                                     │           └─ FTS5 index over accent-folded names, categories, geo cells
                                     └──> app.db (keys, usage, jobs)   <── worker thread (bulk jobs)
```

- **One container, SQLite.** The place set is read-only and changes monthly, so a file swap is the release process.
  Move to Postgres only when multiple hosts must share keys and usage.
- **Ranking.** Rows are stored best-evidence first, so index scans yield strong candidates early; candidates are then
  re-scored on name similarity, category, distance and confidence.
- **Two address systems.** Each place carries its former district (from the address) and the ward and province in force since
  the 2025 reform (from its position inside the official boundaries).
- **Map.** The playground basemap is drawn from the place data itself. No third-party map service or key.

## 5. Definition of done

A release ships only when every line below is proven by an automated test, a measured number or a recorded check.

**Data**
- D1 All Vietnam places from the two latest releases are loaded; row counts reconcile with the extract.
- D2 Every place has an ID, name, coordinates and at least one source with a date.
- D3 A new release can be built with one command and swapped without editing code.

**Function**
- A1 F1 to F10 work over HTTP against the real dataset.
- A2 Search eval: on at least 200 generated "name, district" lookups, for each of accents dropped and accents dropped plus a typo,
  a right answer in the top 5 for ≥ 90%. A branch with the identical name in the same district counts as right.
- A3 Intent eval: on at least 30 hand-written Vietnamese and English queries, category and area read correctly for ≥ 90%.
- A4 Validate eval: on at least 200 distorted real records ≥ 90% match the right place; on at least 200 fabricated records ≤ 5% match anything.
- A5 Strict geo filters never return a place outside the filter.
- A7 Site facts agree with well-known geography at ≥ 12 of 13 reference points; every field has a source; nearest distances match a brute-force check.
- A6 Bulk jobs survive a process restart without losing or double-charging rows.

**Performance** (4 vCPU, full dataset)
- P1 Search p95 ≤ 300 ms and validate p95 ≤ 300 ms, site p95 ≤ 300 ms, at 8 concurrent clients.
- P2 No 5xx during the load run.

**Security and privacy**
- S1 Keys are stored hashed and shown once. S2 Inputs are size-limited and validated. S3 Rate limits and credits hold under concurrency.
- S4 Security headers set; no inline script injection from place names. S5 A key can only read its own jobs.
- S6 Bulk uploads are deleted after 7 days.

**Experience**
- U1 Landing, playground, docs and bulk pages work at phone and desktop widths with no console errors.
- U2 Playground search works without an account. U3 Docs examples are executed by tests.

**Operations**
- O1 Production container builds, starts, passes health checks and runs as non-root.
- O2 Runbook covers deploy, rollback, data refresh and backup. O3 Data attribution is displayed.
- O4 Deployed at a public HTTPS address and smoke-tested there. **Needs a hosting account and domain from the owner.**

## 6. After v1

0. Site layers Mireye has and we lack: flood hazard, parcels, planning, driving distance, natural-language questions, filtering sites by criteria.
1. Verification, next steps: scheduled batch runs, bulk jobs, phone and map-listing signals.
2. Ground-truth panel: hand-check 300 places in the field to calibrate the scores.
3. Email login and team accounts. 4. Webhook monitors on an area. 5. Thailand, Indonesia, Philippines. 6. Web and company search in the Exa direction.
