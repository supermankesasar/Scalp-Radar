# Futures live outcome policy, 2 January 2027

Owner decision: entry freshness and outcome are separate. New live Futures episodes use
a versioned first-touch-v1 policy: filled episodes remain open until the first observed
TP or SL, even beyond their original forecast horizon. Entry remains valid only within
the existing zone and TTL. Unfilled/cancelled entries can end; a closed historical
TIMEOUT is not reopened or relabelled. Frozen experiments and Spot retain legacy semantics.

One open episode per formula revision / symbol; native venue and instrument identity are
preserved, and no cross-venue OHLC is used for settlement. A missing/invalid candle
keeps an already filled new-policy episode open at the exact missing cursor. Recovery
reads bounded pages from the existing native archive, then a single background native REST
request for the exact missing range (up to 120 minutes) with retry pacing. Recovery
never substitutes another venue. Unavailable native history remains visibly unresolved,
not a fabricated loss or success. The cursor advances only through contiguous verified bars. Same-bar simultaneous
TP/SL remains AMBIGUOUS.

TP1 is recorded immutably; a timely next fresh, same-direction valid existing engine
continuation plan can provide a target beyond TP1 and a separate price invalidation.
No new target is invented from absent inputs. No new signal is published while the same
episode is open; no double win is counted. A continuation ends on target, confirmed opposite
valid signal, or its recorded price invalidation. The original TP1 stays TP_FIRST regardless
of the separate continuation result. If there is no confirmed continuation plan, the
initial TP ends the episode. Unavailable/stale data cannot invalidate continuation.

No change to scoring, formulas, actual trade execution or historical audit.
Persisted policy is additive in the existing JSON payload. Older runtime semantics
are not safe to execute on newly active first-touch/continuation episodes: an old
runtime ignores the policy. This requires an explicit reviewed rollback strategy before
VPS release; schema compatibility alone is not semantic rollback proof. Existing
updater compatibility guard must not be bypassed. A staged canary must use a disposable
copy, not mutate the production database before acceptance.
