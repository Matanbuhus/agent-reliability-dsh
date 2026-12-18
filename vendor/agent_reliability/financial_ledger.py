"""Dry-run financial ledger and waterfall accounting (no wallet integration)."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .finance_policy import validate_policy

EVENT_TYPES = ("deposit", "trade", "expense", "funding")


def _r(value: float) -> float:
    return round(float(value), 8)


def _num(value: Any, name: str, *, nonnegative: bool = False) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    if nonnegative and out < 0:
        raise ValueError(f"{name} must be >= 0")
    return out


def validate_event(event: Any) -> Dict[str, Any]:
    if not isinstance(event, dict):
        raise ValueError("event must be a JSON object")
    etype = event.get("type")
    if etype not in EVENT_TYPES:
        raise ValueError(f"event type must be one of {EVENT_TYPES}")
    out = dict(event)
    if etype == "deposit":
        out["amount"] = _num(event.get("amount"), "deposit.amount", nonnegative=True)
    elif etype == "trade":
        out["pnl"] = _num(event.get("pnl", 0), "trade.pnl")
        out["fee"] = _num(event.get("fee", 0), "trade.fee", nonnegative=True)
    elif etype == "expense":
        out["amount"] = _num(event.get("amount"), "expense.amount", nonnegative=True)
        if not isinstance(event.get("category"), str) or not event.get("category"):
            raise ValueError("expense.category is required")
    elif etype == "funding":
        out["amount"] = _num(event.get("amount"), "funding.amount")
    return out


def load_events(path: str | Path) -> List[Dict[str, Any]]:
    text = Path(path).read_text(encoding="utf-8")
    data: Any
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if data is not None:
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise ValueError("events JSON must be an array or object")
        events = data
    else:
        events = []
        for i, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"line {i}: invalid JSON: {exc}") from exc
    return [validate_event(e) for e in events]


def append_event(path: str | Path, event: Dict[str, Any]) -> Dict[str, Any]:
    ev = validate_event(event)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False, sort_keys=True) + "\n")
    return ev


def simulate(policy: Dict[str, Any], events: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Apply the policy waterfall to a list of ledger events.

    Events: deposit -> principal; trade -> pnl - fee; expense -> agent cost.
    No transfers or wallet actions are performed.
    """
    check = validate_policy(policy)
    if not check["ok"]:
        raise ValueError("invalid policy: " + "; ".join(check["errors"]))
    evs = [validate_event(e) for e in events]
    deposits = 0.0
    trade_pnl = 0.0
    trade_fees = 0.0
    funding_net = 0.0
    builder_fee_total = 0.0
    expenses = 0.0
    by_category: Dict[str, float] = {}
    for e in evs:
        if e["type"] == "deposit":
            deposits += float(e["amount"])
        elif e["type"] == "trade":
            trade_pnl += float(e["pnl"])
            trade_fees += float(e["fee"])
            builder_fee_total += float(e.get("builder_fee") or 0.0)
        elif e["type"] == "funding":
            funding_net += float(e["amount"])
        elif e["type"] == "expense":
            expenses += float(e["amount"])
            cat = str(e["category"])
            by_category[cat] = by_category.get(cat, 0.0) + float(e["amount"])

    initial = float((policy.get("capital") or {}).get("initial_capital") or 0.0)
    principal = deposits if deposits > 0 else initial
    fee_treatment = ((policy.get("fees") or {}).get("builder_fee_treatment") or "unknown")
    builder_fee_deducted = fee_treatment == "deducted_from_profit"
    trading_net = trade_pnl - trade_fees + funding_net - (builder_fee_total if builder_fee_deducted else 0.0)
    expenses_paid_from_profit = min(expenses, max(0.0, trading_net))
    expense_payable = expenses - expenses_paid_from_profit
    net_profit = trading_net - expenses
    loss_carryforward = max(0.0, -net_profit)

    waterfall = policy.get("waterfall") or {}
    reserve_fraction = float((waterfall.get("reserve") or {}).get("fraction_of_remaining_profit") or 0.0)
    split = waterfall.get("split_after_reserve") or {}
    human_share_ratio = float(split.get("human") or 0.0)
    agent_share_ratio = float(split.get("agent") or 0.0)

    profit_for_distribution = max(0.0, net_profit)
    reserve = profit_for_distribution * reserve_fraction
    distributable = profit_for_distribution - reserve
    human_share = distributable * human_share_ratio
    agent_share = distributable * agent_share_ratio

    warnings: List[str] = list(check.get("warnings") or [])
    if net_profit < 0:
        warnings.append("negative net profit: loss carryforward, no distribution")
    if expense_payable > 0:
        warnings.append(
            "agent expenses exceed available trading profit: expense payable requires human decision"
        )
    allowed_categories = set(
        ((waterfall.get("agent_expenses") or {}).get("categories") or [])
    )
    unknown = sorted(c for c in by_category if allowed_categories and c not in allowed_categories)
    if unknown:
        warnings.append("expense categories outside policy: " + ", ".join(unknown))

    return {
        "ok": True,
        "policy_version": policy.get("version"),
        "events": len(evs),
        "principal": _r(principal),
        "trading_net": _r(trading_net),
        "trade_fees": _r(trade_fees),
        "funding_net": _r(funding_net),
        "builder_fee_total": _r(builder_fee_total),
        "builder_fee_treatment": fee_treatment,
        "builder_fee_deducted": builder_fee_deducted,
        "agent_expenses_total": _r(expenses),
        "agent_expenses_paid_from_profit": _r(expenses_paid_from_profit),
        "expense_payable": _r(expense_payable),
        "net_profit": _r(net_profit),
        "loss_carryforward": _r(loss_carryforward),
        "reserve": _r(reserve),
        "distributable": _r(distributable),
        "human_share": _r(human_share),
        "agent_share": _r(agent_share),
        "agent_fund": _r(agent_share),
        "agent_share_withdrawable": False,
        "wallet_balance_estimate": _r(principal + trading_net - expenses_paid_from_profit),
        "by_category": {k: _r(v) for k, v in sorted(by_category.items())},
        "warnings": warnings,
    }
