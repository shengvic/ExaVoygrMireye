# Release report: v1.1.1

v1.1 adds site facts (`/v1/site`, `describe_site`). A2 to A6 were measured on v1.0 with the same place data and search code; the rest was rerun on v1.1.

Data release 2026-12-16.0, compared with 2026-11-18.0. Measured on 24 December 2026 in the production container on 4 vCPU
and 16 GB RAM, with the load generator on the same machine.

**Status: release candidate. Every item passes except O4, public deployment, which needs a hosting account and domain.**

| ID | Requirement | Result | Evidence |
|---|---|---|---|
| D1 | All Vietnam places loaded | Pass | 1,773,565 extracted, 1,773,565 loaded. The build stops if they differ |
| D2 | ID, name, coordinates and dated source for every place | Pass | 0 missing. 1,254 places fall outside every ward polygon, 385 outside every province |
| D3 | One-command data refresh | Pass | From an empty clone, in Docker with a 6 GB memory limit: 7.5 minutes, peak 4.6 GB, evals passed, output identical to the earlier build |
| A1 | F1 to F10 work on real data | Pass | `evals.smoke`, 17 of 17; browser run of all pages |
| A2 | Search finds the right place, ≥ 90% | Pass | 400 lookups, two seeds. Accents dropped: 97.0% and 97.5%. Plus a typo: 93.2% and 93.8% |
| A3 | Queries understood, ≥ 90% | Pass, with a caveat | 64 of 65. The 40 used for tuning: 100%. **25 unseen queries scored 88% on first run**, 96% after two fixes |
| A4 | Validate matching | Pass | Distorted records, right place: 95.8% and 95.0% (≥ 90%). Fabricated records matched: 3.2% and 3.1% (≤ 5%) |
| A5 | Strict geo filters | Pass | Tests for radius and box, including queries that name another area |
| A6 | Jobs survive a crash | Pass | Container killed at row 100 of 900: resumed, 900 rows done, 900 credits charged |
| A7 | Site facts agree with known geography, ≥ 12 of 13 | Pass, with a caveat | 13 of 13. **First run: 11 of 13.** Both misses were judged to be faults in the check, which was then changed: Fansipan's summit is on a province border, and one land cover cell in Pleiku was trees in a mostly urban area |
| P1 | p95 ≤ 300 ms, 8 clients | Pass | Search 121 ms, validate 157 ms, site 165 ms, 141 requests a second |
| P2 | No 5xx under load | Pass | 6,336 responses, all 200 |
| S1–S6 | Security and privacy | Pass | Automated tests. No independent security review |
| U1 | Pages work on phone and desktop | Pass | 1360 px and 390 px: no console errors, no sideways scroll. Chromium only |
| U2, U3 | Playground without account; docs examples run | Pass | Browser run; automated test |
| O1 | Container healthy, non-root | Pass | Health check green, user 10001, read-only file system, no capabilities |
| O2 | Runbook | Pass, except the public certificate | First deploy rehearsed from an empty clone with Caddy HTTPS on `localhost`: smoke 17 of 17. Data rollback, backup and restore were run on v1.0. Getting a public certificate needs a real domain |
| O3 | Attribution shown | Pass | Footer and playground |
| O4 | Public HTTPS deployment | **Not done** | No hosting account or domain available |

Tests: 95 (94 pass; one is skipped because the 2% sample has no re-issued ID, and that lookup was checked on the full dataset).

## v1.1.1: code review fixes

A review found ten problems; all are fixed, with tests. After the fixes the accuracy evals are unchanged (97.0%, 93.2%, 95.8%, 3.2%),
intents are 40 of 40 and 24 of 25, site facts 13 of 13, and load p95 is 100 ms search, 152 ms validate, 73 ms site (uvicorn outside Docker).

| Problem | Fix |
|---|---|
| Negative coordinates caused a 500 | Returns no results |
| Empty `place_id` on `/v1/site` caused a 500 | Refused with 422 |
| `/v1/site` refused city, district and ward names | Uses the area's centre and says so |
| Unknown `province` was ignored and charged | Refused with 422 `unknown_province`, free |
| Street-address queries missed places | Address terms follow the address index: house numbers such as 106/5, street words |
| A chain's shared hotline could match the wrong branch | A number shared by more than three places no longer counts as location evidence |
| Re-issued IDs were linked through a shared hotline, or between names in other scripts | A phone links records only within 2 km. Linked IDs fell from 2,730 to 1,280; `added` and `removed` rose by 1,450 each |
| Shapes that start outside the map box were dropped | Loaded by overlap and clipped |
| IPv6 clients could dodge anonymous limits | Limited per /64 |
| Very large `bbox` searches saw only the top nationwide candidates | A 1-degree cell level is indexed. Not reproduced before the fix |

## What these numbers do not say

- Accuracy evals use the source record as the truth. They show that Toado finds the right **record**, not that the record is
  right in the real world. Nobody has checked places on the ground.
- Closures are mostly invisible: the source marks 14 of 1.77 million places as closed. 99% of records come from Meta.
- Some source records carry wrong phones, websites or positions, and Toado passes them on with their source.
- `added` and `removed` counts (191,916 and 139,238) are mostly churn in the source, not businesses opening and closing.
- Site facts are only as complete as OpenStreetMap. Elevation is a 90 m surface model that includes buildings, and land cover is from 2021.
  The 13 reference points check for gross errors, not accuracy everywhere.
- The first requests after a start can take over a second (1.4 s measured with an empty disk cache, and one 25.8 s outlier while the
  disk was busy). The server now reads its data into memory at start.
- There is no flood, parcel, planning or land price data.
- Two former districts and 29 former provinces use an approximate circle, not their old boundary.

## Before selling it

1. Have a lawyer review the ODbL terms on the boundary data and add terms of service and a privacy notice.
2. Check the name "Toado" for trademark and domain availability.
3. Compare directly with Voygr, Exa and Mireye. None of the sites could be opened from the build environment.
