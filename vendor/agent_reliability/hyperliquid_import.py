"""Read-only Hyperliquid history import into the dry-run ledger.

Only public information endpoints are used. No private keys, signing, or
trading calls are involved.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from .financial_ledger import simulate, validate_event

INFO_URL = "https://api.hyperliquid.xyz/info"
_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


def validate_address(address: str) -> str:
    if not isinstance(address, str) or not _ADDRESS_RE.match(address):
        raise ValueError("address must be a 0x-prefixed 40-hex EVM address")
    return address.lower()


def _post_info(
    payload: Dict[str, Any], url: str = INFO_URL, timeout: int = 25, user_agent: str = "dsh-readonly/1.0"
) -> Any:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json", "User-Agent": user_agent}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def fetch_hyperliquid(
    address: str, url: str = INFO_URL, timeout: int = 25
) -> Dict[str, Any]:
    """Fetch read-only Hyperliquid state for an address."""
    addr = validate_address(address)

    def post(typ: str) -> Any:
        return _post_info({"type": typ, "user": addr}, url=url, timeout=timeout)

    return {
        "address": addr,
        "fetched_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "fills": post("userFills"),
        "funding": post("userFunding"),
        "ledger_updates": post("userNonFundingLedgerUpdates"),
        "spot_state": post("spotClearinghouseState"),
        "perps_state": post("clearinghouseState"),
        "open_orders": post("openOrders"),
    }


def to_ledger_events(raw: Dict[str, Any], address: Optional[str] = None) -> List[Dict[str, Any]]:
    """Convert Hyperliquid API payloads into ledger events (sorted by time)."""
    events: List[Dict[str, Any]] = []
    for fill in raw.get("fills") or []:
        events.append(validate_event({
            "type": "trade",
            "pnl": fill.get("closedPnl", 0),
            "fee": fill.get("fee", 0),
            "coin": fill.get("coin", ""),
            "dir": fill.get("dir", ""),
            "px": fill.get("px", ""),
            "sz": fill.get("sz", ""),
            "builder_fee": fill.get("builderFee"),
            "source": "hyperliquid_fill",
            "tx_hash": fill.get("hash", ""),
            "time": fill.get("time"),
        }))
    for f in raw.get("funding") or []:
        delta = f.get("delta") if isinstance(f.get("delta"), dict) else {}
        if delta.get("type") != "funding":
            continue
        events.append(validate_event({
            "type": "funding",
            "amount": delta.get("usdc", 0),
            "coin": delta.get("coin", ""),
            "funding_rate": delta.get("fundingRate"),
            "szi": delta.get("szi"),
            "source": "hyperliquid_funding",
            "time": f.get("time"),
        }))
    for upd in raw.get("ledger_updates") or []:
        delta = upd.get("delta") if isinstance(upd.get("delta"), dict) else {}
        if delta.get("type") in ("send", "deposit"):
            amount = float(delta.get("amount") or 0.0)
            if amount <= 0:
                continue
            events.append(validate_event({
                "type": "deposit",
                "amount": amount,
                "asset": delta.get("token") or "USDC",
                "source": "hyperliquid_ledger",
                "tx_hash": upd.get("hash", ""),
                "deposit_fee": delta.get("fee"),
                "time": upd.get("time"),
            }))
    events.sort(key=lambda e: (int(e.get("time") or 0), str(e.get("type"))))
    return events


def _spot_usdc(raw: Dict[str, Any]) -> float:
    total = 0.0
    for b in (raw.get("spot_state") or {}).get("balances") or []:
        if str(b.get("coin", "")).upper() == "USDC":
            total += float(b.get("total") or 0.0)
    return total


def import_hyperliquid(
    address: str,
    out_dir: str | Path,
    policy: Dict[str, Any],
    *,
    url: str = INFO_URL,
    fetcher: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Fetch, save raw/events, run dry-run and reconcile with spot USDC."""
    addr = validate_address(address)
    raw = (fetcher or (lambda a: fetch_hyperliquid(a, url=url)))(addr)
    events = to_ledger_events(raw, addr)
    summary = simulate(policy, events)
    fills = raw.get("fills") or []
    funding = raw.get("funding") or []
    updates = raw.get("ledger_updates") or []
    spot_usdc = _spot_usdc(raw)
    perps = raw.get("perps_state") or {}
    margin = perps.get("marginSummary") or {}
    perps_value = float(margin.get("accountValue") or 0.0)
    open_positions = len(perps.get("assetPositions") or [])
    builder_fee_total = sum(float(f.get("builderFee") or 0.0) for f in fills)
    estimate = float(summary.get("wallet_balance_estimate") or 0.0)
    difference = spot_usdc - estimate
    tolerance = 0.01
    recon_ok = abs(difference) <= tolerance
    if not recon_ok:
        summary["warnings"].append(
            f"reconciliation difference {difference:.8f} USDC exceeds tolerance {tolerance}"
        )
    fee_treatment = ((policy.get("fees") or {}).get("builder_fee_treatment") or "unknown")
    if builder_fee_total > 0 and fee_treatment != "not_deducted_from_spot_usdc":
        summary["warnings"].append(
            "builderFee is present in fills but not deducted by the imported ledger; verify treatment"
        )
    if open_positions:
        summary["warnings"].append(f"open perps positions: {open_positions}")
    summary["hyperliquid"] = {
        "address": addr,
        "fills": len(fills),
        "funding_records": len(funding),
        "ledger_updates": len(updates),
        "spot_usdc": round(spot_usdc, 8),
        "perps_account_value": round(perps_value, 8),
        "open_positions": open_positions,
        "open_orders": len(raw.get("open_orders") or []),
        "builder_fee_total": round(builder_fee_total, 8),
        "events": len(events),
    }
    summary["reconciliation"] = {
        "ledger_estimate": round(estimate, 8),
        "spot_usdc": round(spot_usdc, 8),
        "difference": round(difference, 8),
        "tolerance": tolerance,
        "ok": recon_ok,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "raw.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out / "events.jsonl").open("w", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev, ensure_ascii=False, sort_keys=True) + "\n")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary
