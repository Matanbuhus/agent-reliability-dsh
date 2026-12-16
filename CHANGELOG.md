# Changelog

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
