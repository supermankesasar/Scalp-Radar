# Canonical layout — three internal folders (2026-12-21)

Supersedes the previous flat package layout, not its historical validation. Both
home and office use the same path D:\ScalpRadar, but histories on the two PCs
remain independent; no automatic database merges or sync. Git source remains
flat, with tools/build_single_root.py mapping the distribution into:

* main/: stable collector, dashboard, live shadow capture, shared primitives,
  export integration, Python runtime and logs.
* trial/: research/ (batch, R8 evaluation, replay modules), offline eval_r8 and
  swing tools, research-settings.json, and results/ (including immutable derived
  audit snapshots). Trial formulas must not edit production ranking or orders.
* database/: the ONLY active history location. signals.sqlite3 and adjacent
  R8/Swing research stores live here. All engines share collection, not duplicate
  production DBs. Raw history can differ between machines.

Root START.bat / EXPORT.bat are only launchers. START uses main/tools/bootstrap.ps1,
sets Python module paths to main and trial, runs trial/research/unified_runner.py
and uses main/local_runner.py for the scanner. This preserves previous verified
collector source and research logic; packaging and paths changed, not formulas.
New ZIP contains exactly these three root folders; no nested version ZIPs.

If upgrading prior flat release, root/data/signals.sqlite3 has priority when
database/signals.sqlite3 is absent. SQLite backup and integrity verification
copy into database, complete history and old backup retained. Do not delete the
old layout until verified; no implicit destructive cleanup. If clean install,
restore from canonical C: source or ScalpRadar-Backup.zip. A missing source stops
rather than creating empty history. Distinct conflicting histories stop; never
merge silently.

Verification: 39 targeted tests, including prior single-root migration precedence,
all passing in Linux; see SINGLE_ROOT_2026-12-21.md for actual previous historical
restore/replay (Nov 26: 308,700 planned, 239,492 observed). This change does not
assert strategy superiority. Windows runtime, live forward and PC benchmark
remain unverified. No transaction automation, no formula promotion from exploratory
net-positive configurations. Keep calibrated probabilities, measured expectancy,
out-of-sample validations, multiplicity and independent forward evidence as gates.

Actual packaged-layout smoke: restored the 263 MiB office backup into database/signals.sqlite3; quick_check OK; 1,910,289 market observations and 1,016,334 research outcomes retained. Scanner import with R7/R8 flags opened exactly that database; R12 initialized. This is not a live Windows test.
