# Integration Report: Repository Scanner v0.1

| Field | Value |
|---|---|
| Date | 2026-12-08 |
| Source | `Documents\Codex\2026-12-08\new-chat-2\Repository-Scanner-v0.1.zip` (ChatGPT/Codex, 7 files) |
| Target | AI Portfolio Command Center v0.2.0 |
| Result | Installed and verified: 46/46 tests pass; scanner works end-to-end in the running app |
| Database backup taken before install | `database/backups/app_20261208_144849.db` |

## What was installed

Only the files in the ChatGPT archive were installed. The rest of the `scanner-project` folder in the Codex workspace is a copy of this project. That copy was compared file by file, and its only other changes (to `database/schema.sql` and `streamlit_pages/mcp_auditor.py`) are the same changes the archive's instructions describe. The archive's `INTEGRATION.md` holds installation notes only and was not copied; this report supersedes it.

## New files

| File | Origin | Changes made during integration |
|---|---|---|
| `projects/mcp_auditor/language_detector.py` | ChatGPT | None |
| `projects/mcp_auditor/repository_scanner.py` | ChatGPT | None |
| `projects/mcp_auditor/repository_service.py` | ChatGPT | None |
| `tests/test_repository_scanner.py` | ChatGPT | None |
| `docs/integration/REPOSITORY_SCANNER_v0.1.md` | Integration | This report |

## Changed files

| File | Change | Why |
|---|---|---|
| `database/schema.sql` | Appended the archive's `repository_scanner_schema.sql`: tables `repositories`, `repository_files`, `scan_history` and one index. Only the header comment was reworded. | Required by the scanner. The app re-applies `schema.sql` idempotently on every start, so existing databases are upgraded automatically. |
| `streamlit_pages/mcp_auditor.py` | Replaced with the ChatGPT page, then: (1) the scanner code is wrapped as a **Repository Scanner** tab without changes to its logic; (2) the previous MCP server registration and health check is restored as an **MCP Servers** tab; (3) the input placeholder no longer contains a personal Windows user path. | The ChatGPT page removed the MCP server registry. Keeping it was required ("preserve existing functionality"). The placeholder would otherwise publish a username if the repository goes public. |
| `projects/mcp_auditor/__init__.py` | Plugin description now reads "Scan local repositories and manage Model Context Protocol servers." | The dashboard launcher card described only the old feature. |
| `tests/conftest.py` | Added a session fixture that detaches the app's log-file handlers during tests. | The new tests deliberately trigger errors, and before this fix they wrote those errors into the real `logs/errors.log`. |

No other modules were modified.

## Database

- **Migration:** a separate file in `database/migrations/` is not needed. The bootstrap in `app.py` runs `schema.sql` (all `CREATE ... IF NOT EXISTS`) on every start. This is how earlier schema additions such as `generated_images` were delivered. It was verified on the real `database/app.db`: the three tables were created on first start, and every existing table and row was kept.
- **Data written during verification:** one scan of this project (repository id 1, 103 files, 6 languages). Delete it from the page's database or restore the backup if you want a clean database.

## Tests

| Suite | Result |
|---|---|
| Existing tests (unit, integration, page smoke tests including `mcp_auditor`) | 25 passed |
| New `tests/test_repository_scanner.py` (16 language cases, recursion and exclusions, DB insert and rescan, invalid paths, rollback on failed rescan, unreadable subfolder) | 21 passed |
| **Total** | **46 passed, 0 failed** |

Manual verification in the running app:

- The dashboard renders all metrics and launcher cards.
- **MCP Auditor → Repository Scanner** scanned this project: 103 files, 6 languages, 531,465 bytes, language chart and file table.
- **MCP Auditor → MCP Servers** shows the registration form and server list.
- `logs/errors.log` stays empty during app use and test runs.

## Remaining issues

| # | Issue | Impact | Recommendation |
|---|---|---|---|
| 1 | **Schema conflicts with SPEC_MCP_AUDITOR.** The scanner's `repositories` table (`path`, `name`) differs from the spec's (`root_path`, `slug`, …). It also uses `repository_files` and `scan_history`, whereas the spec uses `files` and `scans`. | When the spec's migration runs, `CREATE TABLE IF NOT EXISTS repositories` will silently keep the scanner's version, and spec code will then fail. | Decide before building the next spec phase: rename the scanner tables, or update the spec to adopt them. |
| 2 | No allowed-roots check and no file-count limit (spec FR-SCN-02 and FR-SCN-13). | Entering a very large folder (for example `C:\`) walks the whole drive, blocks the page and fills the database. | Add the allowed-roots setting and a confirm-above-limit step. |
| 3 | Scans run synchronously, with a spinner only. | Large repositories freeze the page until the scan finishes; there is no progress or cancel. | Move scanning to the background job runner described in the spec. |
| 4 | `.gitignore` is not honoured. The fixed exclusion list applies at any depth. | Ignored files (for example database backups) are indexed, while real source folders named `build`, `dist`, `logs` or `outputs` are skipped. | Use `git ls-files` or `.gitignore` parsing, and apply root-level-only rules where appropriate. |
| 5 | Folders flagged as Windows reparse points are skipped, to avoid junction loops. | Not reproduced: this OneDrive project scanned fully. OneDrive "online-only" folders can carry that flag and might be skipped, which is **unverified**. | Test with an online-only folder; if affected, skip only real junctions and symlinks (`DirEntry.is_junction()`). |
| 6 | Scans are not written to `audit_log`. | They don't appear in the dashboard's Recent activity. | Call `store.log_audit("repository.scan", ...)` after a successful scan. |
| 7 | The page shows only the scan from the current browser session. | There is no way to reopen earlier repositories or view scan history. | Add a repository picker and history table (the data already exists). |
| 8 | Timestamps use UTC ISO format with `Z`; the rest of the database uses `datetime('now')` without `Z`. | Cosmetic, but mixed formats complicate joins and charts later. | Standardise when reconciling with the spec (issue 1). |
| 9 | The new test file sits at `tests/` root, not `tests/unit` or `tests/integration`. | Cosmetic. | Move it when the scanner grows. |

Rollback: restore `database/backups/app_20261208_144849.db`, delete the four new files above, and revert the four changed files.
