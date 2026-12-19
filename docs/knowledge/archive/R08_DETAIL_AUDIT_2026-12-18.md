> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# R08 — follow-up audit of DETAIL, 18 December 2026

Scope: existing GitHub aggregate in [DETAIL_2026-12-18.md](DETAIL_2026-12-18.md), checkpoint `6df2830`, 16:42:42 WIB snapshot. No new scanner run, live formula changes, database changes, or main changes.

| Minutes | Decisions | Complete | Pending | Gap | Gross mean (approx.) | Net mean | Favorable 5% touch | End >=5% |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|5|376|355|3|18|-0.028%|-0.228%|0|0|
|15|376|324|11|41|-0.059%|-0.259%|2|0|
|30|376|288|27|61|-0.018%|-0.218%|5|2|
|60|376|244|54|78|-0.014%|-0.214%|6|4|

Gross reconstructed from rounded net plus the documented 0.20 percentage-point round-trip assumption; averages only for complete paths. Complete among matured: 95.17%, 88.77%, 82.52%, 75.78%. All four gross and net means are negative; no demonstrated positive edge. Missing paths may be non-random. Touch rates are not win rates; outcomes overlap across events, symbols, and horizons. A separate 41-event earlier session already followed to completion in HANDOFF: net at 15/30/60 minutes approximately -0.054%, -0.133%, +0.046%; do not pool it with this rolling 24-hour sample. R12 replay arithmetic agreement is not profitability evidence.

The 72 MB DETAIL archive was not found in the accessible Library or home scanner folders. Home checkout at audit start was `6df2830`; read-only access to the active home DB encountered a SQLite locking protocol error. No attempt to alter the DB or restart the collector. The smallest missing inputs for this cohort are `detail/events.csv`, `detail/formula_audit.csv`, `detail/manifest.json` (and root `manifest.json` if available). Retrieve these from the original frozen archive, not from a new scan. Later public USD-M 1m OHLC may be used only for outcome evaluation, with closed aligned bars, separate as-of and retrospective counts, explicit gaps, and overlap checks if original minute bars are available. Keep the exact event decisions, direction, asset labels, and cutoff frozen. Do not infer original input availability from public prices. A matched non-signal/control cohort would still be required to demonstrate incremental direction-selection edge.

Small audit-only change: append positiveGross, adverseTouch5, bothTouch5, firstFavorable5vs5, firstAdverse5vs5, tie5vs5, endAdverse5 to the CSV. Legacy first5/tie5 retain favorable 5% vs adverse 3% semantics. New counters are symmetric +/-5%, only on complete paths. Same-minute first hits are ambiguous, not fills. Existing gross/net and R12 comparability unchanged. Automatic local regression: 29 root + 166 tests in tests/ passed using a copy of the checked-out source and temporary databases; no live validation needed for this change.
