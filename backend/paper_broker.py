import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

import httpx

from backend.config import Settings
from backend.market_data import asset_pip_specs
from backend.schemas import AuditEvent, KernelRiskVerdict, PaperPosition


class PaperBrokerEngine:
    """
    Dual-mode institutional paper execution state machine:
    1. Zero-setup local paper broker with 1.5R 50% auto-profit banking,
       breakeven SL lock, trailing stop, and hard 2.0% daily max-loss flatten.
    2. Optional Alpaca Paper API forwarding when credentials are provided.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self.balance: float = settings.initial_balance
        self.realized_daily_pnl: float = 0.0
        self.positions: List[PaperPosition] = []
        self.audit_log: List[AuditEvent] = []
        self.equity_curve: List[dict] = [
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "equity": self.balance,
                "drawdown_pct": 0.0,
            }
        ]
        self.circuit_breaker_locked: bool = False

    def reset(self) -> None:
        self.balance = self.settings.initial_balance
        self.realized_daily_pnl = 0.0
        self.positions.clear()
        self.audit_log.clear()
        self.circuit_breaker_locked = False
        self.equity_curve = [
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "equity": self.balance,
                "drawdown_pct": 0.0,
            }
        ]

    @property
    def unrealized_daily_pnl(self) -> float:
        return sum(p.unrealized_pnl for p in self.positions if p.status == "OPEN")

    @property
    def equity(self) -> float:
        return round(self.balance + self.unrealized_daily_pnl, 2)

    @property
    def daily_drawdown_pct(self) -> float:
        net = self.realized_daily_pnl + self.unrealized_daily_pnl
        if net >= 0:
            return 0.0
        return round((-net / max(1.0, self.settings.initial_balance)) * 100.0, 4)

    def inject_simulated_prior_loss(self, loss_pct: float) -> None:
        if loss_pct <= 0.0:
            return
        loss_dollars = self.settings.initial_balance * (loss_pct / 100.0)
        self.balance = round(self.settings.initial_balance - loss_dollars, 2)
        self.realized_daily_pnl = round(-loss_dollars, 2)
        self._record_equity()

    def record_verdict(
        self,
        *,
        symbol: str,
        scenario_name: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        verdict: KernelRiskVerdict,
    ) -> Optional[PaperPosition]:
        now = datetime.now(timezone.utc).isoformat()

        if verdict.force_flatten_all:
            self.circuit_breaker_locked = True
            self.flatten_all_positions(reason="Hard 2.0% Daily Max-Loss Circuit Breaker Triggered")

        status = "APPROVED" if verdict.approved else ("CIRCUIT_BREAKER" if verdict.circuit_breaker_tripped else "REJECTED")
        self.audit_log.insert(
            0,
            AuditEvent(
                event_id=str(uuid.uuid4())[:8],
                timestamp=now,
                symbol=symbol,
                scenario_name=scenario_name,
                status=status,
                direction=direction,
                lot_size=verdict.lot_size,
                cvar_99_pct=verdict.monte_carlo.cvar_99_pct,
                shannon_entropy=verdict.shannon_entropy,
                paths_per_second=verdict.monte_carlo.paths_per_second,
                reason=verdict.reason,
            ),
        )
        self.audit_log = self.audit_log[:50]

        if not verdict.approved or direction not in ("LONG", "SHORT"):
            return None

        pos = PaperPosition(
            position_id=str(uuid.uuid4())[:8],
            symbol=symbol,
            direction=direction,
            initial_lots=verdict.lot_size,
            open_lots=verdict.lot_size,
            entry_price=entry_price,
            current_price=entry_price,
            stop_loss=stop_loss,
            virtual_stop_loss=True,
            stop_mode="STEALTH_LOCAL",
            take_profit=take_profit,
            tp1_auto_bank_price=verdict.tp1_auto_bank_price,
            tp1_banked=False,
            trailing_distance=verdict.trailing_distance,
            status="OPEN",
            opened_at=now,
        )
        self.positions.insert(0, pos)
        self._record_equity()
        return pos

    async def forward_to_alpaca_paper(self, symbol: str, direction: str, lots: float) -> dict:
        if not (self.settings.alpaca_api_key and self.settings.alpaca_secret_key):
            return {"forwarded": False, "reason": "No Alpaca Paper credentials set; using local paper engine."}
        sym = symbol.upper().strip()
        if sym in ("EUR/USD", "XAU/USD", "USD/JPY"):
            return {"forwarded": False, "reason": f"{sym} handled on local Aegis Paper Engine."}
        if sym == "BTC/USD":
            alpaca_sym = "BTC/USD"
            qty = str(round(max(0.001, lots * 0.01), 4))
            tif = "gtc"
        else:
            alpaca_sym = sym.replace("/", "")
            qty = str(max(1, int(round(lots * 10))))
            tif = "day"

        payload = {
            "symbol": alpaca_sym,
            "qty": qty,
            "side": "buy" if direction == "LONG" else "sell",
            "type": "market",
            "time_in_force": tif,
        }
        headers = {
            "APCA-API-KEY-ID": self.settings.alpaca_api_key,
            "APCA-API-SECRET-KEY": self.settings.alpaca_secret_key,
        }
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                r = await client.post(f"{self.settings.alpaca_base_url}/v2/orders", json=payload, headers=headers)
                return {"forwarded": r.status_code in (200, 201), "status_code": r.status_code}
        except Exception as exc:
            return {"forwarded": False, "reason": str(exc)}

    def simulate_price_tick(self, position_id: str, new_price: float) -> Optional[PaperPosition]:
        """Advances open position to test 1.5R auto-profit banking & trailing SL lock."""
        for pos in self.positions:
            if pos.position_id != position_id or pos.status != "OPEN":
                continue
            pos.current_price = new_price
            point_sz, pip_val = asset_pip_specs(pos.symbol)
            diff = (new_price - pos.entry_price) if pos.direction == "LONG" else (pos.entry_price - new_price)
            pips = diff / point_sz

            # Check Virtual / Stealth Stop-Loss (held locally in kernel memory, hidden from broker orderbooks)
            hit_sl = (
                (pos.direction == "LONG" and new_price <= pos.stop_loss)
                or (pos.direction == "SHORT" and new_price >= pos.stop_loss)
            )
            if pos.virtual_stop_loss and hit_sl:
                exit_pnl = round((pips * pip_val) * pos.open_lots, 2)
                pos.realized_pnl = round(pos.realized_pnl + exit_pnl, 2)
                self.realized_daily_pnl = round(self.realized_daily_pnl + exit_pnl, 2)
                self.balance = round(self.balance + exit_pnl, 2)
                pos.open_lots = 0.0
                pos.unrealized_pnl = 0.0
                pos.status = "CLOSED"
                self.audit_log.insert(
                    0,
                    AuditEvent(
                        event_id=str(uuid.uuid4())[:8],
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        symbol=pos.symbol,
                        scenario_name="Stealth Virtual Stop-Loss",
                        status="STEALTH_SL_EXIT",
                        direction=pos.direction,
                        lot_size=pos.initial_lots,
                        cvar_99_pct=0.0,
                        shannon_entropy=0.0,
                        paths_per_second=0.0,
                        reason=f"Stealth Virtual SL triggered locally at {new_price} (hidden from broker stop-hunting; realized ${exit_pnl:+.2f}).",
                    ),
                )
                self._record_equity()
                return pos

            # Check 1.5R auto-profit bank trigger (bank 50%, move SL to breakeven)
            hit_tp1 = (
                (pos.direction == "LONG" and new_price >= pos.tp1_auto_bank_price)
                or (pos.direction == "SHORT" and new_price <= pos.tp1_auto_bank_price)
            )
            if not pos.tp1_banked and hit_tp1:
                banked_lots = round(pos.open_lots * 0.5, 2)
                banked_pnl = round((pips * pip_val) * banked_lots, 2)
                pos.open_lots = round(pos.open_lots - banked_lots, 2)
                pos.realized_pnl = round(pos.realized_pnl + banked_pnl, 2)
                self.realized_daily_pnl = round(self.realized_daily_pnl + banked_pnl, 2)
                self.balance = round(self.balance + banked_pnl, 2)
                pos.stop_loss = pos.entry_price
                pos.tp1_banked = True
                self.audit_log.insert(
                    0,
                    AuditEvent(
                        event_id=str(uuid.uuid4())[:8],
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        symbol=pos.symbol,
                        scenario_name="1.5R Auto-Profit Bank",
                        status="AUTO_BANKED",
                        direction=pos.direction,
                        lot_size=banked_lots,
                        cvar_99_pct=0.0,
                        shannon_entropy=0.0,
                        paths_per_second=0.0,
                        reason=f"Banked 50% ({banked_lots} lots, +${banked_pnl:.2f}) at 1.5R and locked SL to breakeven {pos.entry_price}.",
                    ),
                )

            # Trail SL on subsequent ticks once 1.5R breakeven lock is active
            elif pos.tp1_banked:
                if pos.direction == "LONG":
                    pos.stop_loss = max(pos.stop_loss, round(new_price - pos.trailing_distance, 5))
                else:
                    pos.stop_loss = min(pos.stop_loss, round(new_price + pos.trailing_distance, 5))

            pos.unrealized_pnl = round((pips * pip_val) * pos.open_lots, 2)
            self._record_equity()
            return pos
        return None

    def flatten_all_positions(self, reason: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        for pos in self.positions:
            if pos.status == "OPEN":
                self.balance = round(self.balance + pos.unrealized_pnl, 2)
                self.realized_daily_pnl = round(self.realized_daily_pnl + pos.unrealized_pnl, 2)
                pos.realized_pnl = round(pos.realized_pnl + pos.unrealized_pnl, 2)
                pos.unrealized_pnl = 0.0
                pos.status = "FLATTENED"
                self.audit_log.insert(
                    0,
                    AuditEvent(
                        event_id=str(uuid.uuid4())[:8],
                        timestamp=now,
                        symbol=pos.symbol,
                        scenario_name="Circuit Breaker Flatten",
                        status="FLATTENED",
                        direction=pos.direction,
                        lot_size=pos.open_lots,
                        cvar_99_pct=0.0,
                        shannon_entropy=0.0,
                        paths_per_second=0.0,
                        reason=reason,
                    ),
                )
        self._record_equity()

    def summary(self) -> dict:
        return {
            "initial_balance": self.settings.initial_balance,
            "balance": self.balance,
            "equity": self.equity,
            "realized_daily_pnl": self.realized_daily_pnl,
            "unrealized_daily_pnl": round(self.unrealized_daily_pnl, 2),
            "daily_drawdown_pct": self.daily_drawdown_pct,
            "daily_max_loss_pct": self.settings.daily_max_loss_pct,
            "circuit_breaker_locked": self.circuit_breaker_locked,
            "open_positions": [p.model_dump() for p in self.positions if p.status == "OPEN"],
            "all_positions": [p.model_dump() for p in self.positions[:15]],
            "audit_log": [e.model_dump() for e in self.audit_log[:25]],
            "equity_curve": self.equity_curve[-40:],
        }

    def _record_equity(self) -> None:
        self.equity_curve.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "equity": self.equity,
                "drawdown_pct": self.daily_drawdown_pct,
            }
        )
