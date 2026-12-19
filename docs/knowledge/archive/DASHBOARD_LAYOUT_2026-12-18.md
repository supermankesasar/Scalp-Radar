> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# Dashboard Top 3 — responsive layout (18 December 2026)

Top 3 active signals now use native CSS Grid: three equal columns above 860 px, a single vertical column at or below 860 px; when only one/two signals are available use one/two columns on wide screens. Click or focus/activate each semantic button to open the same coin detail. The cards expose score (not a probability), direction, actual signed market movement, signal/last price, filter ID, and freshness. Market movement color remains its actual sign, not the expected signal direction. Card and header use the existing dark/light palette. Wide page maximum is 1800 px; watchlist tabs and table rows are more compact on desktop.

No ranking changes, no extra market calls, no chart formula, storage, collector or DB changes. Same existing PENDING, setupActive, lastSeen and first-three filter; empty status remains explicit. Shell cache bumped to v20.

Verification: 29 root + 168 tests in tests/ passed, including the new Node UI contract. Headless Edge sample render at widths 320, 390, 860, 861, 1024, 1440 and 1920 with dark and light checks: three same-row cards on desktop, single-column mobile, no card horizontal overflow, long symbols and small prices remain visible. Synthetic signals only; no live collector restart or physical device test.
