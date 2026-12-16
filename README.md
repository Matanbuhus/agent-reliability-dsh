# agent-reliability-dsh

DeepSeek Harness bundle wrapping the `agent-reliability` Python core.

## What it does

- **Error journal** — active rules (10–20) injected into the system prompt as context;
  add a fixed mistake as symptom/cause/rule; collapse similar rules into one.
- **Edit gate** — before `edit`/`write` touches an existing `.py` file, the bundle
  automatically backs it up and opens a gate in `.agent_reliability/gate/`.
  After editing, verify it (`py_compile` + a real command) and run audit.
- **Integrity + history** — manifest snapshots and hash-chained history of protected
  files (`AGENTS.md`, memory, instructions).

## Tool

One tool `agent_reliability` with `action`:

`journal_load`, `journal_add`, `journal_compact`,
`journal_search`, `journal_rules`, `journal_export`, `journal_trainer`,
`journal_from_git`, `journal_from_chat`,
`journal_confirm`, `journal_use`, `journal_reject`,
`audit_verify`, `audit_tail`,
`gate_begin`, `gate_verify`, `gate_rollback`, `gate_status`, `gate_audit`,
`guard_snapshot`, `guard_verify`, `guard_history_save`, `guard_history_verify`,
`guard_history_list`, `guard_history_restore`.

Common parameters: `file`, `run`, `cwd`, `timeout`, `category`, `symptom`, `cause`,
`rule`, `where`, `max_active`, `threshold`, `watch`, `note`, `index`, `to`,
`query`, `output`, `active_only`, `repo`, `path`, `max_per_chat`, `llm_cmd`, `limit`,
`quote`, `source`, `status`, `ids`, `confirm`, `count`, `no_activate`.

Destructive actions (`gate_rollback`, `guard_history_restore`), confirmed
`journal_add`, and `journal_confirm` are gated by DSH human approval in
`tools/pre-execute` (the host prompts the user; approval is fail-closed when no
answerer exists). Edits under `.agent_reliability/` are also protected. MCP
server access can be restricted with `.agent_reliability/security.json`
`{"mcp":{"allowlist":["tentek"]}}`. The model's `confirm` flag is not an approval
channel.

State lives in `<workspace>/.agent_reliability/`. The Python core is bundled under
`vendor/agent_reliability`; the plugin calls it with `python -m agent_reliability`.

## Install

In DSH Web: **Plugins → Add plugin** → this directory
(`agent-reliability-dsh`). Or with `plugin_manager` `install_bundle` and this
absolute directory as target.

## Limits

- Auto hook covers only existing `.py` files touched by the built-in `edit`/`write` tools.
- Other file types need an explicit `gate_begin` + `gate_verify --run`.
- Publishing to registries is out of scope.

## License

MIT — see [LICENSE](LICENSE).
