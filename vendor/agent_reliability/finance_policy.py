"""Validation for an agent financial-action policy (no wallet integration)."""
from __future__ import annotations

from typing import Any, Dict, List


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _lookup(data: Dict[str, Any], path: str, default: Any = None) -> Any:
    cur: Any = data
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def validate_policy(policy: Any) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    if not isinstance(policy, dict):
        return {"ok": False, "errors": ["policy must be a JSON object"], "warnings": []}

    def err(msg: str) -> None:
        errors.append(msg)

    def warn(msg: str) -> None:
        warnings.append(msg)

    if policy.get("version") != 1:
        err("version must be 1")
    if _lookup(policy, "partners.human.legal_owner") is not True:
        err("partners.human.legal_owner must be true")
    if _lookup(policy, "partners.human.tax_responsible") is not True:
        err("partners.human.tax_responsible must be true")
    if _lookup(policy, "partners.agent.legal_person") is not False:
        err("partners.agent.legal_person must be false")
    h = _num(_lookup(policy, "partners.human.profit_share"))
    a = _num(_lookup(policy, "partners.agent.profit_share"))
    if h is None or a is None or h < 0 or a < 0 or abs((h + a) - 1.0) > 1e-9:
        err("partners profit_share must be non-negative and sum to 1.0")

    if _lookup(policy, "capital.principal_protected") is not True:
        err("capital.principal_protected must be true")
    if _lookup(policy, "waterfall.realized_profit_only") is not True:
        err("waterfall.realized_profit_only must be true")
    if _lookup(policy, "waterfall.high_water_mark") is not True:
        err("waterfall.high_water_mark must be true")
    if _lookup(policy, "waterfall.loss_carryforward") is not True:
        err("waterfall.loss_carryforward must be true")
    if _lookup(policy, "waterfall.agent_expenses.paid_from_profit_first") is not True:
        err("waterfall.agent_expenses.paid_from_profit_first must be true")
    if _lookup(policy, "waterfall.agent_expenses.principal_advance_requires_human") is not True:
        err("waterfall.agent_expenses.principal_advance_requires_human must be true")
    if _lookup(policy, "waterfall.agent_share_withdrawable") is not False:
        err("waterfall.agent_share_withdrawable must be false")
    cap = _num(_lookup(policy, "waterfall.agent_expenses.monthly_cap_usd"))
    if cap is None or cap < 0:
        err("waterfall.agent_expenses.monthly_cap_usd must be >= 0")
    rf = _num(_lookup(policy, "waterfall.reserve.fraction_of_remaining_profit"))
    if rf is None or rf < 0 or rf > 1:
        err("waterfall.reserve.fraction_of_remaining_profit must be in [0, 1]")
    sh = _num(_lookup(policy, "waterfall.split_after_reserve.human"))
    sa = _num(_lookup(policy, "waterfall.split_after_reserve.agent"))
    if sh is None or sa is None or sh < 0 or sa < 0 or abs((sh + sa) - 1.0) > 1e-9:
        err("waterfall.split_after_reserve shares must sum to 1.0")
    cats = _lookup(policy, "waterfall.agent_expenses.categories")
    if not isinstance(cats, list) or not cats:
        err("waterfall.agent_expenses.categories must be a non-empty list")

    for key in (
        "max_trade_usd", "max_daily_loss_usd", "max_withdrawal_without_approval_usd",
        "hot_wallet_limit_usd",
    ):
        val = _num(_lookup(policy, "limits." + key))
        if val is None or val < 0:
            err(f"limits.{key} must be >= 0")
    if _lookup(policy, "limits.leverage_allowed") is not False:
        err("limits.leverage_allowed must be false")
    w = _num(_lookup(policy, "limits.max_withdrawal_without_approval_usd"))
    if w is not None and w > 0:
        err("limits.max_withdrawal_without_approval_usd must be 0 (human approval required)")

    venues = _lookup(policy, "allowlist.venues")
    venue_names = [str(v).lower() for v in venues] if isinstance(venues, list) else []
    for key in ("venues", "tokens", "destination_addresses", "contract_addresses"):
        val = _lookup(policy, "allowlist." + key)
        if not isinstance(val, list):
            err(f"allowlist.{key} must be a list")
        elif not val:
            if key == "contract_addresses" and "hyperliquid" in venue_names:
                # Hyperliquid is a native L1; EVM contract allowlist is N/A.
                pass
            else:
                warn(f"allowlist.{key} is empty; must be configured before trading")
    for key in ("withdrawals", "large_trades", "new_strategy", "policy_change", "emergency_stop"):
        if _lookup(policy, "approvals." + key) != "human":
            err(f"approvals.{key} must be 'human'")
    dual = _num(_lookup(policy, "approvals.dual_approval_above_usd"))
    if dual is None or dual < 0:
        err("approvals.dual_approval_above_usd must be >= 0")

    if _lookup(policy, "wallet.custody") != "human":
        err("wallet.custody must be 'human'")
    if _lookup(policy, "wallet.agent_key_scope") != "trade_only":
        err("wallet.agent_key_scope must be 'trade_only'")
    if _lookup(policy, "wallet.seed_phrase_in_chat") is not False:
        err("wallet.seed_phrase_in_chat must be false")
    if _lookup(policy, "wallet.treasury_separate") is not True:
        err("wallet.treasury_separate must be true")
    if _lookup(policy, "wallet.multisig") is not True:
        err("wallet.multisig must be true")
    if _lookup(policy, "audit.required") is not True:
        err("audit.required must be true")
    fields = _lookup(policy, "audit.required_fields")
    if not isinstance(fields, list) or not fields:
        err("audit.required_fields must be a non-empty list")
    for flag in ("ai_participation", "no_guaranteed_returns", "human_legal_entity"):
        if _lookup(policy, "disclosures." + flag) is not True:
            err(f"disclosures.{flag} must be true")

    treatment = _lookup(policy, "fees.builder_fee_treatment")
    if treatment is None:
        warn("fees.builder_fee_treatment is not set; builder fee handling is ambiguous")
    elif treatment not in (
        "not_deducted_from_spot_usdc", "deducted_from_profit", "unknown"
    ):
        err("fees.builder_fee_treatment must be not_deducted_from_spot_usdc, deducted_from_profit or unknown")
    dist = _lookup(policy, "distribution")
    if dist is None:
        warn("distribution cadence is not set")
    elif not isinstance(dist, dict):
        err("distribution must be an object")
    else:
        if dist.get("cadence") not in ("daily", "weekly", "monthly", "quarterly", "manual"):
            err("distribution.cadence must be daily/weekly/monthly/quarterly/manual")
        if dist.get("approval_required") is not True:
            err("distribution.approval_required must be true")

    def scan_secrets(value: Any, path: str = "") -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                low = str(k).lower()
                if low in {"seed_phrase", "mnemonic", "private_key", "password", "secret", "api_key"} and v:
                    err(f"secret-like field must not contain a value: {path}.{k}")
                scan_secrets(v, f"{path}.{k}" if path else str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                scan_secrets(v, f"{path}[{i}]")

    scan_secrets(policy)
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "policy_version": policy.get("version"),
    }
