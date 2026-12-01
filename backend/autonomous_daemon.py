import asyncio
import random
from datetime import datetime, timezone
from typing import Awaitable, Callable, List, Set

from fastapi import WebSocket

from backend.config import Settings
from backend.kernel_bridge import CppKernelBridge
from backend.market_data import MarketDataClient, asset_pip_specs
from backend.paper_broker import PaperBrokerEngine
from backend.agents.triad import DeliberationTriad


class TelemetryConnectionManager:
    """Manages active WebSocket clients for real-time workstation telemetry push."""

    def __init__(self):
        self.active_connections: Set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.active_connections.discard(websocket)

    async def broadcast(self, payload: dict) -> None:
        dead: List[WebSocket] = []
        for ws in list(self.active_connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.active_connections.discard(ws)


class AutonomousMarketDaemon:
    """
    Continuous market scanner & position-monitoring daemon.
    Trading does not wait for manual clicks: scans symbols on an autonomous interval,
    streams price ticks to open positions, and executes 1.5R auto-profit banking live.
    """

    UNIVERSE = ["EUR/USD", "BTC/USD", "XAU/USD", "SPY"]

    def __init__(
        self,
        *,
        settings: Settings,
        kernel: CppKernelBridge,
        market_data: MarketDataClient,
        triad: DeliberationTriad,
        broker: PaperBrokerEngine,
        ws_manager: TelemetryConnectionManager,
        pipeline_runner: Callable[..., Awaitable],
    ):
        self.settings = settings
        self.kernel = kernel
        self.market_data = market_data
        self.triad = triad
        self.broker = broker
        self.ws_manager = ws_manager
        self.pipeline_runner = pipeline_runner

        self.enabled: bool = True
        self.cycle_interval_sec: int = 30
        self.tick_interval_sec: int = 3
        self.cycle_count: int = 0
        self.cursor: int = 0
        self.last_cycle_at: str = ""
        self.last_symbol: str = "EUR/USD"
        self.last_execution: dict | None = None
        self._task: asyncio.Task | None = None
        self._tick_counter: int = 0

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "cycle_interval_sec": self.cycle_interval_sec,
            "cycle_count": self.cycle_count,
            "last_cycle_at": self.last_cycle_at,
            "last_symbol": self.last_symbol,
            "universe": self.UNIVERSE,
        }

    async def run_single_cycle(self) -> dict:
        symbol = self.UNIVERSE[self.cursor % len(self.UNIVERSE)]
        self.cursor += 1
        self.cycle_count += 1
        self.last_symbol = symbol
        self.last_cycle_at = datetime.now(timezone.utc).isoformat()

        headline = await self.market_data.fetch_top_headline(symbol)
        tech = await self.market_data.fetch_technical_snapshot(symbol, kernel_bridge=self.kernel)
        result = await self.pipeline_runner(
            scenario_name=f"Autonomous Daemon Scan #{self.cycle_count}",
            symbol=symbol,
            headline=headline,
            tech=tech,
            num_paths=min(self.settings.default_mc_paths, 2_000_000),
        )
        exec_dict = result.model_dump()
        self.last_execution = exec_dict
        payload = {
            "type": "daemon_cycle",
            "daemon": self.status(),
            "execution": exec_dict,
        }
        await self.ws_manager.broadcast(payload)
        return payload

    async def _tick_open_positions(self) -> None:
        open_positions = [p for p in self.broker.positions if p.status == "OPEN"]
        if not open_positions:
            return
        for pos in open_positions:
            point_sz, _ = asset_pip_specs(pos.symbol)
            # Small realistic drift slightly biased along structure + noise
            step_mag = point_sz * random.uniform(1.5, 6.0)
            drift_dir = 1 if random.random() < 0.62 else -1
            signed_dir = (1 if pos.direction == "LONG" else -1) * drift_dir
            new_price = round(max(1e-5, pos.current_price + signed_dir * step_mag), 5)
            self.broker.simulate_price_tick(pos.position_id, new_price)

        await self.ws_manager.broadcast(
            {
                "type": "account_tick",
                "daemon": self.status(),
                "account_summary": self.broker.summary(),
            }
        )

    async def _run_loop(self) -> None:
        # Fire cycle #1 almost immediately so the dashboard is populated right on open
        await asyncio.sleep(0.2)
        while True:
            try:
                if self.enabled:
                    if self._tick_counter % max(1, self.cycle_interval_sec // self.tick_interval_sec) == 0:
                        await self.run_single_cycle()
                    else:
                        await self._tick_open_positions()
                    self._tick_counter += 1
                await asyncio.sleep(self.tick_interval_sec)
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(self.tick_interval_sec)
