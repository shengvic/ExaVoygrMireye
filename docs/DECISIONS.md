# Decision log

Architectural decisions for Toado, who made each one, and what stays open. "Owner" is the person running the business.
"Default" means the builder chose it and the owner can overturn it; the last column says what overturning costs.

## Decided by the owner

| # | Decision | Choice | Consequence |
|---|---|---|---|
| 1 | First paying customers | AI agent developers | Self-serve everything: key in one call, MCP, llms.txt, card checkout. Low spend per customer, so no sales calls or custom contracts |
| 2 | How money is collected | International cards through a merchant of record | The provider is the legal seller and handles tax. Toado only receives signed order notices |
| 3 | Live verification | Build now | `verify: true` on validate reads a business's own website |
| 4 | Source code | Public repository, no licence | Anyone can read it; nobody has permission to reuse it. The moat is the hosted service, not the code |
| 5 | Hosting | The owner's Coolify server, `hub.bcb.asia` | One machine, one container, SQLite on a volume |
| 6 | Market | Vietnam first | Vietnamese text handling is the product's edge over US-only competitors |

## Defaults chosen by the builder

| # | Decision | Choice | Why | Cost to change |
|---|---|---|---|---|
| 7 | Accounts | The API key is the login. No email, no password | Nothing to verify, reset or leak. Developers expect it | Medium: adding email login later is additive |
| 8 | Lost keys | Not recoverable by the user. The owner can grant the balance to a new key by hand (`app.admin grant`) | Follows from 7 | Goes away if email login is added |
| 9 | Pricing shape | Prepaid credit packs that never expire, on top of 1,000 free credits a month | No subscriptions to manage, no surprise bills, simple webhook | Low: packs are a setting. Subscriptions would be new work |
| 10 | Pack prices | 10,000 for $19, 50,000 for $79, 250,000 for $299 | Placeholder near Exa-style per-thousand pricing | None: `TOADO_PACKS` setting. Untested against real demand |
| 11 | Credit order | Free credits first; a charge that does not fit is taken whole from the purchased balance | A charge never splits across two sources, so refunds are exact | Low |
| 12 | Billing provider | Lemon Squeezy and Paddle both supported; chosen by a setting | The owner has not confirmed which one accepts a seller in Vietnam | None |
| 13 | Refunded orders | Remaining credits of that order are removed, never below zero | Simple and cannot be gamed into negative balances | Low |
| 14 | What verification reads | Only the business's own site. Social networks, marketplaces and link shorteners are skipped | Their terms forbid automated reading, and a live Facebook page says little | High legal risk if reversed |
| 15 | What verification may conclude | It moves a place between `likely_open` and `unknown`. It never says `closed` | A dead website is weak evidence; a wrong "closed" costs a customer real money | Low, once field data calibrates it |
| 16 | Verification safety | Public addresses only, ports 80 and 443, address pinned after the check, redirects re-checked, robots.txt honoured, 300 KB and 8 s limits | The fetcher takes URLs from open data, which anyone can edit | Do not relax |
| 17 | Verification price | 3 credits when a website was checked, 1 otherwise | It costs a network call and up to 8 s of a worker | None |
| 18 | Verification in bulk jobs | Not offered yet | 10,000 slow fetches would starve the 4 workers | Medium: needs a separate fetch queue |
| 19 | Storage | SQLite files: dataset read-only, accounts in `app.db` | One server, no database to run. Enough for tens of requests per second | High at scale: move accounts to Postgres before a second server |
| 20 | Language | Python now, Rust later for search and matching only | Speed is not the bottleneck; the rules still change | See the Rust note in RELEASE |
| 21 | Legal pages | Plain-language templates that show "Draft" until operator name and contact are set | A merchant of record will not approve a shop without them | Needs a lawyer |

## Open, and only the owner can close them

1. Which merchant of record accepts the owner's company and country. Apply to one; run a test purchase in its sandbox.
2. Operator name and contact address for the terms and privacy pages (`TOADO_LEGAL_NAME`, `TOADO_CONTACT`), and a lawyer's review.
3. Final prices.
4. Trademark and domain check on "Toado".
5. Whether to keep the repository public once competitors appear.
