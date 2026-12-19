# Repository inventory and cleanup — 20 Dec 2026

Inputs: local git status/log/ls-files at ce4f0b5; verified GitHub PR #26 HEAD `c25d2f074bc86dcd6a670c78e876bb3616143172`. The local checkout was dirty/stale; reconstructed isolated tree from the ancestor + 98 changed files and verified all fetched content. No DB or local worktree reset.

| Path before | Classification / destination | Test or CI effect |
|---|---|---|
| `.github` | ACTIVE · `.github` | all four workflows remain; filters adjusted |
| `.gitignore` | ACTIVE · `.gitignore` | keep application or documentation paths; no formula change |
| `CHANGELOG.txt` | ACTIVE · `CHANGELOG.txt` | keep application or documentation paths; no formula change |
| `DEPLOY_ONLINE.md` | ARCHIVE · `archive/deployment/DEPLOY_ONLINE.md` | relative path adjusted / old instruction only |
| `EXPORT-DAILY.bat` | ACTIVE · `EXPORT-DAILY.bat` | keep application or documentation paths; no formula change |
| `EXPORT-LITE.bat` | TOOLS · `tools/EXPORT-LITE.bat` | relative path adjusted / old instruction only |
| `MIGRATE-DATABASE.bat` | TOOLS · `tools/MIGRATE-DATABASE.bat` | relative path adjusted / old instruction only |
| `README.md` | ACTIVE · `README.md` | keep application or documentation paths; no formula change |
| `START-AUTO.bat` | TOOLS · `tools/START-AUTO.bat` | relative path adjusted / old instruction only |
| `START-HYBRID-TRIAL.bat` | ARCHIVE · `archive/launchers/START-HYBRID-TRIAL.bat` | relative path adjusted / old instruction only |
| `START-HYBRID-V2.bat` | ARCHIVE · `archive/launchers/START-HYBRID-V2.bat` | relative path adjusted / old instruction only |
| `START-HYBRID-V3-ANDROID.sh` | ARCHIVE · `archive/launchers/START-HYBRID-V3-ANDROID.sh` | relative path adjusted / old instruction only |
| `START-HYBRID-V3.bat` | ARCHIVE · `archive/launchers/START-HYBRID-V3.bat` | relative path adjusted / old instruction only |
| `START-NODE-PREVIEW.bat` | ARCHIVE · `archive/launchers/START-NODE-PREVIEW.bat` | relative path adjusted / old instruction only |
| `START-NODE-SHADOW.bat` | ARCHIVE · `archive/launchers/START-NODE-SHADOW.bat` | relative path adjusted / old instruction only |
| `START-WINDOWS.bat` | ACTIVE · `START-WINDOWS.bat` | keep application or documentation paths; no formula change |
| `adaptive_depth.py` | ACTIVE · `adaptive_depth.py` | keep application or documentation paths; no formula change |
| `app.py` | ACTIVE · `app.py` | keep application or documentation paths; no formula change |
| `auto_update.py` | ACTIVE · `auto_update.py` | keep application or documentation paths; no formula change |
| `candle_recovery.py` | ACTIVE · `candle_recovery.py` | keep application or documentation paths; no formula change |
| `database_location.py` | ACTIVE · `database_location.py` | keep application or documentation paths; no formula change |
| `docs` | ACTIVE · `docs` | keep application or documentation paths; no formula change |
| `export_detail.py` | ACTIVE · `export_detail.py` | keep application or documentation paths; no formula change |
| `export_lite.py` | ACTIVE · `export_lite.py` | keep application or documentation paths; no formula change |
| `export_overnight.bat` | ARCHIVE · `archive/launchers/export_overnight.bat` | relative path adjusted / old instruction only |
| `export_overnight.py` | ARCHIVE · `archive/launchers/export_overnight.py` | relative path adjusted / old instruction only |
| `export_source.py` | ACTIVE · `export_source.py` | keep application or documentation paths; no formula change |
| `filters` | ACTIVE · `filters` | runtime and regression imports unchanged |
| `formula_audit.py` | ACTIVE · `formula_audit.py` | keep application or documentation paths; no formula change |
| `hybrid_trial_status.py` | ACTIVE · `hybrid_trial_status.py` | keep application or documentation paths; no formula change |
| `icon.png` | ACTIVE · `icon.png` | keep application or documentation paths; no formula change |
| `impulse_radar.py` | ACTIVE · `impulse_radar.py` | keep application or documentation paths; no formula change |
| `index.html` | ACTIVE · `index.html` | keep application or documentation paths; no formula change |
| `live_publish.py` | ACTIVE · `live_publish.py` | keep application or documentation paths; no formula change |
| `local_runner.py` | ACTIVE · `local_runner.py` | keep application or documentation paths; no formula change |
| `long_move_audit.py` | ACTIVE · `long_move_audit.py` | keep application or documentation paths; no formula change |
| `manifest.webmanifest` | ACTIVE · `manifest.webmanifest` | keep application or documentation paths; no formula change |
| `market_archive.py` | ACTIVE · `market_archive.py` | keep application or documentation paths; no formula change |
| `migrate_database.py` | ACTIVE · `migrate_database.py` | keep application or documentation paths; no formula change |
| `missed_moves.py` | ACTIVE · `missed_moves.py` | keep application or documentation paths; no formula change |
| `move_path.py` | ACTIVE · `move_path.py` | keep application or documentation paths; no formula change |
| `node_runtime` | HISTORICAL CODE — retain path · `node_runtime` | Node and Wasp CI; R08 asset classification imports Wasp |
| `overnight_once.py` | ACTIVE · `overnight_once.py` | keep application or documentation paths; no formula change |
| `p0_recovery.py` | ACTIVE · `p0_recovery.py` | keep application or documentation paths; no formula change |
| `precursor_study.py` | ACTIVE · `precursor_study.py` | keep application or documentation paths; no formula change |
| `r08_session.py` | ACTIVE · `r08_session.py` | keep application or documentation paths; no formula change |
| `r12_dataset.py` | ACTIVE · `r12_dataset.py` | keep application or documentation paths; no formula change |
| `radar_r11.py` | ACTIVE · `radar_r11.py` | keep application or documentation paths; no formula change |
| `radar_r111.py` | ACTIVE · `radar_r111.py` | keep application or documentation paths; no formula change |
| `radar_r12.py` | ACTIVE · `radar_r12.py` | keep application or documentation paths; no formula change |
| `render.yaml` | ARCHIVE · `archive/deployment/render.yaml` | relative path adjusted / old instruction only |
| `requirements.txt` | ACTIVE · `requirements.txt` | keep application or documentation paths; no formula change |
| `research` | HISTORICAL CODE — retain path · `research` | Node and Wasp CI; R08 asset classification imports Wasp |
| `research_history.py` | ACTIVE · `research_history.py` | keep application or documentation paths; no formula change |
| `research_r10.py` | ACTIVE · `research_r10.py` | keep application or documentation paths; no formula change |
| `rest_guard.py` | ACTIVE · `rest_guard.py` | keep application or documentation paths; no formula change |
| `run_overnight.bat` | ARCHIVE · `archive/launchers/run_overnight.bat` | relative path adjusted / old instruction only |
| `runtime_r10.py` | ACTIVE · `runtime_r10.py` | keep application or documentation paths; no formula change |
| `scan_math.py` | ACTIVE · `scan_math.py` | keep application or documentation paths; no formula change |
| `scan_worker.py` | ACTIVE · `scan_worker.py` | keep application or documentation paths; no formula change |
| `signals.py` | ACTIVE · `signals.py` | keep application or documentation paths; no formula change |
| `spot_flow.py` | ACTIVE · `spot_flow.py` | keep application or documentation paths; no formula change |
| `stream_engine.py` | ACTIVE · `stream_engine.py` | keep application or documentation paths; no formula change |
| `stream_research.py` | ACTIVE · `stream_research.py` | keep application or documentation paths; no formula change |
| `sw.js` | ACTIVE · `sw.js` | keep application or documentation paths; no formula change |
| `test_app.py` | ACTIVE · `test_app.py` | keep application or documentation paths; no formula change |
| `test_http.py` | ACTIVE · `test_http.py` | keep application or documentation paths; no formula change |
| `test_restart_recovery.py` | ACTIVE · `test_restart_recovery.py` | keep application or documentation paths; no formula change |
| `test_signals.py` | ACTIVE · `test_signals.py` | keep application or documentation paths; no formula change |
| `test_v05.py` | ACTIVE · `test_v05.py` | keep application or documentation paths; no formula change |
| `tests` | ACTIVE · `tests` | runtime and regression imports unchanged |
| `ui.js` | ACTIVE · `ui.js` | keep application or documentation paths; no formula change |

## All tracked knowledge files before and disposition

| Path | Disposition |
|---|---|
| `docs/knowledge/CANDLE_RECOVERY_2026-12-17.md` | ARCHIVE → `docs/knowledge/archive/CANDLE_RECOVERY_2026-12-17.md` |
| `docs/knowledge/CLAUDE_INDEPENDENT_AUDIT_1_1.md` | ARCHIVE → `docs/knowledge/archive/CLAUDE_INDEPENDENT_AUDIT_1_1.md` |
| `docs/knowledge/COIN_CASE_STUDIES.md` | RETAIN |
| `docs/knowledge/CURRENT_HANDOFF.md` | RETAIN |
| `docs/knowledge/CURRENT_STATUS.md` | RETAIN |
| `docs/knowledge/DASHBOARD_LAYOUT_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/DASHBOARD_LAYOUT_2026-12-18.md` |
| `docs/knowledge/DATABASE_RELOCATION.md` | RETAIN |
| `docs/knowledge/DATA_DICTIONARY.md` | RETAIN |
| `docs/knowledge/DECISION_LOG.md` | RETAIN |
| `docs/knowledge/DETAIL_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/DETAIL_2026-12-18.md` |
| `docs/knowledge/DEVELOPMENT_HISTORY.md` | RETAIN |
| `docs/knowledge/ENTRY_PLAN_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/ENTRY_PLAN_2026-12-18.md` |
| `docs/knowledge/EXPERIMENT_RESULTS.md` | RETAIN |
| `docs/knowledge/FORMULA_DATABASE.md` | RETAIN |
| `docs/knowledge/FORWARD_HOME_2026-12-20.md` | RETAIN |
| `docs/knowledge/FUTURE_RESEARCH.md` | RETAIN |
| `docs/knowledge/HANDOFF_2026-12-01.md` | ARCHIVE → `docs/knowledge/archive/HANDOFF_2026-12-01.md` |
| `docs/knowledge/HANDOFF_2026-12-10.md` | ARCHIVE → `docs/knowledge/archive/HANDOFF_2026-12-10.md` |
| `docs/knowledge/HANDOFF_2026-12-17.md` | ARCHIVE → `docs/knowledge/archive/HANDOFF_2026-12-17.md` |
| `docs/knowledge/HANDOFF_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/HANDOFF_2026-12-18.md` |
| `docs/knowledge/HOME_EXPORT_SOURCE_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/HOME_EXPORT_SOURCE_2026-12-18.md` |
| `docs/knowledge/INDEX.md` | RETAIN |
| `docs/knowledge/KNOWN_ISSUES.md` | RETAIN |
| `docs/knowledge/LITE_EXPORT.md` | RETAIN |
| `docs/knowledge/LIVE_RECOVERY_2026-12-17.md` | ARCHIVE → `docs/knowledge/archive/LIVE_RECOVERY_2026-12-17.md` |
| `docs/knowledge/LONG_MOVE_AUDIT_2026-12-20.md` | RETAIN |
| `docs/knowledge/MASTER_PROJECT.md` | RETAIN |
| `docs/knowledge/MIGRATION_LOG.md` | RETAIN |
| `docs/knowledge/MISSED_MOVES_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/MISSED_MOVES_2026-12-18.md` |
| `docs/knowledge/MOVE_WATCH_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/MOVE_WATCH_2026-12-18.md` |
| `docs/knowledge/NODE_MIGRATION.md` | ARCHIVE → `docs/knowledge/archive/NODE_MIGRATION.md` |
| `docs/knowledge/OFFICE_2026-12-19.md` | RETAIN |
| `docs/knowledge/P0_SAFETY.md` | RETAIN |
| `docs/knowledge/PERFORMANCE_R111.md` | RETAIN |
| `docs/knowledge/PYTHON_WASP_STACK.md` | ARCHIVE → `docs/knowledge/archive/PYTHON_WASP_STACK.md` |
| `docs/knowledge/R08_DETAIL_AUDIT_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/R08_DETAIL_AUDIT_2026-12-18.md` |
| `docs/knowledge/R111.md` | RETAIN |
| `docs/knowledge/R112.md` | RETAIN |
| `docs/knowledge/R11_PREVIEW.md` | RETAIN |
| `docs/knowledge/R12_MICROSTRUCTURE.md` | RETAIN |
| `docs/knowledge/R12_QUANT_SHADOW.md` | RETAIN |
| `docs/knowledge/RESEARCH_HISTORY.md` | RETAIN |
| `docs/knowledge/SIGNAL_FIRST_LAYOUT_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/SIGNAL_FIRST_LAYOUT_2026-12-18.md` |
| `docs/knowledge/UI_WORKSPACE_2026-12-18.md` | ARCHIVE → `docs/knowledge/archive/UI_WORKSPACE_2026-12-18.md` |
| `docs/knowledge/research/CLAUDE_V1_ARTIFACT_AUDIT.md` | RETAIN |
| `docs/knowledge/research/CLAUDE_V1_PAIR_DATA.md` | RETAIN |
| `docs/knowledge/research/EARLY_DISCOVERY_2026-11-22_24.md` | RETAIN |
| `docs/knowledge/research/R01_R06_MODULAR_OVERNIGHT_CHAT_2026-11-24.md` | RETAIN |
| `docs/knowledge/research/V05_SCALPING_SWING_FEATURE_CHAT_2026-11-22_25.md` | RETAIN |

## Local-only, not staged

Keep existing database, database-location.json, backup SQLite and all original exports. Ignore caches, ZIPs, SQLite sidecars, exports, hybrid-trials and temporary outputs. Use the optional local archive helper only after review. No recursive deletion, no DB migration.

Prototype trees are intentionally retained in place: the active regression suite imports research.python_wasp.universe_v3 for golden asset classification, Node parity and Wasp CI exercise the candidate modules directly. Preserving their tests is safer than relocating imports or disabling CI. No historical result is discarded.
