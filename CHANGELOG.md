# Changelog

## 0.8.9 — 2026-12-18

- Vendored core 0.8.9: policy calibration (builder fee treatment, distribution, Hyperliquid allowlist).

## 0.8.8 — 2026-12-18

- Vendored core 0.8.8: read-only Hyperliquid import into ledger.

## 0.8.7 — 2026-12-18

- Vendored core 0.8.7: financial ledger dry-run.

## 0.8.6 — 2026-12-18

- Vendored core 0.8.6: project init templates.

## 0.8.5 — 2026-12-18

- Vendored core 0.8.5: agent financial-action policy spec + validator.

## 0.8.4 — 2026-12-18

- Vendored core 0.8.4: journal ready --min-uses.

## 0.8.3 — 2026-12-18

- Vendored core 0.8.3: evidence pack command.

## 0.8.2 — 2026-12-17

- Vendored core 0.8.2: usage-aware active window and merge counts.
- Credit: PIXART Studio comment suggestion about counting rule uses.

## 0.8.1 — 2026-12-17

- Vendored core 0.8.1 (mandatory finance/trading/economy disclaimer policy).

## 0.8.0 — 2026-12-17

- Vendored core 0.8.0 (portable Agent Skill in the core repo).
- Finance-content claims/disclosure checks live in `prompt-pipeline 0.4.0`.

## 0.7.0 — 2026-12-17

- Vendored core 0.7.0 (bulk journal import, atomic index writes).
- All prior DSH approval/MCP/protected-path hardening included.

## 0.6.0 — 2026-12-17

- Signed commits/tags + CI signature verification; SBOM release asset; CodeQL/Dependabot.
- Vendored core 0.6.0.

## 0.5.0 — 2026-12-17

- Real DSH approval gate (`tools/pre-execute` → `ask`) for `journal_confirm`,
  `gate_rollback`, `guard_history_restore`, confirmed `journal_add`, and protected paths.
- MCP server allowlist via `.agent_reliability/security.json`.
- Untrusted-content and learning-loop prompt rules.
- Vendored core 0.5.0.

## 0.4.0 — 2026-12-16

- Tool actions: `journal_confirm`, `journal_use`, `journal_reject`, `audit_verify`, `audit_tail`.
- `journal_add` accepts `quote`, `source`, `status`; destructive actions accept `confirm`.
- `gate_rollback` / `guard_history_restore` require `confirm: true` (human approval).
- Vendored core 0.4.0 (verification, redaction, audit log, policy).

## 0.3.1 — 2026-12-16

- Fix npm tarball: exclude nested `__pycache__` / `.pyc` from `vendor/`.

## 0.3.0 — 2026-12-16

- New action `journal_from_chat` (DeepSeek chat JSON import).
- `journal_trainer` accepts optional `llm_cmd` + `timeout`.
- Vendored core 0.3.0 (from-chat, LLM trainer, read-only web view).

## 0.2.2 — 2026-12-16

- Sync core `__version__` fix.

## 0.2.1 — 2026-12-16

- Vendored core CLI UTF-8 fix for Windows consoles.

## 0.2.0 — 2026-12-16

- Knowledge Vault v0.2 actions: `journal_search`, `journal_rules`, `journal_export`,
  `journal_trainer`, `journal_from_git`.
- Vendored core updated to 0.2.0.

## 0.1.0 — 2026-12-16

- Initial DSH Host bundle: tool `agent_reliability`, prompt section + active rules context,
  `tools/pre-execute` auto-backup/gate hook for existing `.py` files, MIT license.







