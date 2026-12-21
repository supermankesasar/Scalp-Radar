# GitHub live trial update — 21 Dec 2026

Canonical source: research/office-unified-20261221. Release channel:
release/trial-live/trial-release.json. The installation (D:\ScalpRadar) need not
be a Git checkout. One bootstrap upgrade and ordinary restart is required
for existing ZIP installations.

- Every five minutes by default the launcher retrieves the trusted repository's
  release manifest, then fetches only seven allowlisted experiment source files
  pinned to the full commit. Hashes and compatible main dependencies are checked;
  staged subprocess imports must pass. A failed update retains the previous version.
- Immutable versions under trial/updates/<commit> are selected via an atomic
  active.json pointer. A running research batch retains its original path;
  the new version triggers the next batch immediately after the current batch.
  The batch status records the actual trial commit. No additional collector,
  database copy, production signal promotion or automatic order is introduced.
- Only the seven trial files in TRIAL_FILES can be updated this way. New modules,
  dependencies, runner, scanner, UI and schema changes require a reviewed
  installation/controlled restart; there is no zero-downtime main hot swap.
  Compatibility rejection is intentional. The legacy main-branch updater
  remains disabled in this launcher.
- GitHub Actions is configured to run regression tests before publishing a
  manifest. If Actions cannot publish, release maintainer can run tests and
  tools/publish_trial_channel.py against an exact clean commit, then commit
  the resulting manifest to release/trial-live. Do not publish raw research
  data. Repository write access is trusted: SHA checks detect mismatches,
  not malicious code from an authorized repository writer; no process sandbox.
- Change trialAutoUpdate to false in trial/research-settings.json to disable
  polling and use bundled code on the next batch. Change trialUpdateMinutes
  (1–60) for poll interval. Stage versions retained for reproducibility; do not
  remove active stages during an ongoing batch.
- Monitor main/runtime/worker.log, trial/updates/active.json and
  trial/results/<batch>/batch-status.json. Scanner heartbeat remains independent.
  No historical database deletion. Home and office use distinct local histories.
- Verification scope: simulated GitHub downloads, valid/bad hash, compatibility,
  rollback-on-failure, immutable stages. Actual Windows runtime/network and
  GitHub Actions publication need live verification.
