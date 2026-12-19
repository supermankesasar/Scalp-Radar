> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# Signal-first dashboard layout (18 December 2026)

The watchlist tabs are immediately followed by the selected category heading, result count, filters and signal rows. Coin deep dive follows the table, then the existing history control. Gerak 5%, Live Move 1m/5m and High Move 1h are grouped in a separate Pantauan pasar section below those signal views. Wide screens use a two-column monitoring section; narrow screens stack the panels. Move chips wrap rather than being cut off horizontally, with a bounded scroll area. Existing interval/filter controls, market endpoints, source data and click-through to coin detail are preserved.

Category activation keeps the existing filtering semantics and exposes its label and aria-pressed state. If the rows are not already within the visible viewport, a user click scrolls the result section into view; background refresh does not move the page. Reduced-motion preference uses instant scroll. Compact select labels and a small mobile percentage styling fix keep controls and numeric changes readable. Cached shell is v21.

Verification: 29 root + 169 tests in tests/ passed; actual headless Edge HTML/JS with synthetic rows and market moves verified Potensi Naik, Potensi Turun and Semua sinyal on 320/390/1081/1440px, including dark/light rendering. No new API call, formula, ranking, collector or DB changes. No live scanner restart or physical mobile test.
