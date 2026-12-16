# Security policy — agent-reliability-dsh

## Reporting

Please report vulnerabilities privately via GitHub Security Advisories
("Report a vulnerability" on the repository's Security tab). Do not open a
public issue for an exploitable problem.

## Scope

This package is a DSH plugin around `agent-reliability-core`. It adds:

- one `agent_reliability` tool;
- DSH `tools/pre-execute` policy: human approval (`ask`) for destructive actions,
  confirmed `journal_add`, and edits under protected paths;
- MCP server allowlist via `.agent_reliability/security.json`;
- prompt-injection guidance and active-rules context injection.

Security model and remaining gaps are documented in the core repository
`SECURITY.md`, `docs/THREAT_MODEL.md`, and `docs/RISK_REGISTER.md`.
