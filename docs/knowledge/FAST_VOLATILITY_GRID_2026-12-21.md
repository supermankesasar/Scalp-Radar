# Fast volatility trial profile — 2026-12-21

User-directed intraday research profile `gross-vol5-v2`: horizons 5,15,30,60,120
minutes only. Fixed TP targets 3,5,8,10,15,20%; 3% minimum for configured
fixed TP, ATR-based target and trailing activation; SL and expiry may realize
less. HOLD is a reference with no TP. Ignore simulated costs for this
exploration: all grid returns/expectancies and outlier selection are gross,
not net profitability. No production changes or trade execution.
Previous grid settings are intersected with this profile automatically
(even on already-running installations using their old runner). Old reports
are retained and must not be pooled or compared as cost-adjusted performance.

New causal raw-candle cohorts:
- WICK_GT5: strict >5% open-to-high or open-to-low in a closed 1m candle.
- BODY_GT5: strict >5% open-to-close, separately LONG and SHORT.
- DUAL_WICK_GT5_AMBIGUOUS: both excursions in one candle; intrabar order unknown.
- OPPOSITE_SHOCK_WITHIN15M: opposite >5% wick on an already received earlier
  candle closing within 15m. Decision at receipt of the second candle.
Invalid/late (>60s after close) shock receipts counted as rejected. No invented
order-book or intra-candle execution. Raw qualifying event ledger
`*-volatility.csv` includes price, decision, close, lag and excursion fields.
All cohorts use the same vectorized price-path cache, not another collector.

R8 frozen reference remains separate and unchanged, including its specified
horizons/cost analysis; this is a user-directed *Lab* profile, not a silent
revision of that frozen research contract. No historical data deletion.
