> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# Signal workspace — 18 December 2026

Frontend-only candidate on research/gemini-round5-audit (PR #26). Based on the
existing UI at 4e15724 and includes the subsequent missed-moves research at
0723d74, without replacing either audit or export logic.

- Desktop >=1440 px: compact table beside sticky inspector; full table option.
  Tablet and smaller desktop: drawer; <=767 px: stacked signal cards and mobile
  navigation. Top three horizontal on tablet/desktop, vertical on phone.
- Gerak 5% is a sibling view of scanner results, not a section below them.
  Top 3 can collapse. Diagnostics retain original counters and error feedback.
  Both movement strips are observation only; unknown metadata stays unknown.
  Retention = directional close / directional extreme, not the full high-low
  range. Reversal is explicitly labeled.
- Inspector pins the event ID and direction, not merely the symbol. It shows
  available latest scan data, original baseline/target/stop, and separate
  optional ATR snapshot illustration. Event threshold outcome is close-based;
  no fill, fee, intrabar order sequence or profitability is asserted.
- Peak close and current quote/close are distinct; wick has its own label.
  R08 core factors are from the latest row, not reconstructed at event time,
  not calibrated probabilities. Missing data is shown explicitly.
- The selected chart uses debounced snapshots, a bounded 12-pair cache, abort
  and response guards, and at most one automatic refresh per newly reported
  closed 5m bar. Existing scanner/market polling is unchanged.

Tests: offline Python unittest discovery, legacy root tests, dependency-free
Node contracts, and mocked browser integration at 320/390/768/1024/1366/1440/
1920 px, both themes represented. Browser integration is optional:
install Playwright separately and run node tests/workspace_browser.cjs
(SCANNER_BROWSER_EXE and SCANNER_PLAYWRIGHT_MODULE optional).
No live observation, order, data export, database rewrite or formula promotion
was performed for this UI change. Test databases are isolated from the home DB.

Home app D:\ScalpRadar-Home; DB D:\ScalpRadar-Home-Data\signals.sqlite3.
Stop any running server normally before updating. Keep history and disable
automatic live update; fetch branch and detach at the tested commit. Do not
merge to main or substitute the office DB path. Historical handoff paths
elsewhere are not home installation instructions.


## Freshness polish — 20 December 2026

Presentation-only status shared by list, Top 3 and inspector. FRESH needs a
pending, active event, age <8 min, event seen within 8 min, current technical
row (not stale), closed 5m candle <=8 min, positive scanner quote <=90 sec,
and a successful scan response within 25 sec. Directional quote drift must
not exceed +0.30% or touch/pass the recorded adverse threshold. Unknown,
future or missing timestamps cannot qualify; disconnected scanner invalidates
the hot decoration. The 25-second response guard is UI-only, not a scanner
gate; these labels neither modify event state nor guarantee execution.

Tertinggal (late/chase/adverse/inactive) and Data usang (missing or stale
inputs) are amber. Reached/ended events are historical. Counts respect the
selected category, symbol search, and displayed volume filter, before the
freshness filter. Existing ranking and Top 3 eligibility are unchanged.
Fire/glow at >=90 only when FRESH; 80–89 green, 65–79 cyan, below 65 muted.
No flash/animation. The inspector score is the selected event's lastScore,
distinct from the latest technical factor breakdown.

Display levels follow the entry's decimal precision (at least 2 decimals for
prices >=1), increasing digits if necessary to preserve distinct sides and
avoid material rounding distortion. Trailing zeros are removed. Tick size is
not included in the UI payload; no execution rounding is inferred, and raw
levels, chart geometry, R:R, and historical outcomes are unchanged. Level
tooltips expose unrounded values. Quote, event last price (quote/close),
snapshot quote, and close candle are explicitly distinguished. Extreme
relative volume >=5x has a lightning marker, not an entry signal.

Validation: 180 offline discovery tests + 29 legacy tests, mocked browser
tests at seven viewport sizes including light mode. UI tests cover exact
cutoffs, long/short drift, absent event, offline, score decoration, decimal
precision, filters, and chart navigation. No live collector/DB testing.
Latest office-export and precursor research commits are preserved.
