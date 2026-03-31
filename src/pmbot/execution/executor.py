"""Trade executor — places orders via py-clob-client or logs paper trades."""

import asyncio
import math
import uuid
from datetime import datetime

import httpx
import structlog

from pmbot.config import settings
from pmbot.data import database as db
from pmbot.data.models import ExecutedTrade

logger = structlog.get_logger()


class TradeExecutor:
    """Executes trades on Polymarket CLOB or simulates them in paper mode."""

    def __init__(self):
        self._clob_client = None  # Lazy init only for live trading

    async def _ensure_clob_client(self):
        """Lazily initialize py-clob-client for live trading."""
        if self._clob_client is not None:
            return
        if not settings.polygon_private_key:
            raise ValueError("POLYGON_PRIVATE_KEY required for live trading")

        from py_clob_client.client import ClobClient

        def _init():
            kwargs = {
                "host": settings.polymarket_clob_url,
                "key": settings.polygon_private_key,
                "chain_id": 137,
            }
            # Polymarket proxy wallet requires signature_type=2 and funder
            if settings.polygon_proxy_wallet:
                kwargs["signature_type"] = 2
                kwargs["funder"] = settings.polygon_proxy_wallet
            client = ClobClient(**kwargs)
            client.set_api_creds(client.create_or_derive_api_creds())
            return client

        self._clob_client = await asyncio.to_thread(_init)
        logger.info(
            "clob_client_initialized",
            proxy=settings.polygon_proxy_wallet or "none",
        )

    async def execute(
        self,
        signal_id: str,
        size: float,
    ) -> ExecutedTrade:
        """Execute a trade for the given signal.

        Respects settings.enable_paper_trading — if True, paper trades only.
        """
        signal_data = await db.get_signal(signal_id)
        if not signal_data:
            raise ValueError(f"Signal {signal_id} not found")

        market_id = signal_data["market_id"]
        side = signal_data["recommended_side"]
        market_question = signal_data["market_question"]
        market_slug = signal_data.get("market_slug", "")
        token_id = signal_data.get("token_id", "")

        # Final safety check: don't trade a market we already have a position in
        paper = settings.enable_paper_trading
        if await db.has_any_trade_for_market(market_id, paper=paper):
            logger.warning(
                "duplicate_trade_blocked",
                market_id=market_id[:12],
                signal_id=signal_id,
            )
            raise ValueError(f"Duplicate trade blocked for market {market_id[:12]}")

        if settings.enable_paper_trading:
            return await self._paper_trade(signal_id, market_id, market_question, side, size)
        else:
            return await self._live_trade(signal_id, market_id, market_question, market_slug, side, size, token_id)

    async def _paper_trade(
        self, signal_id: str, market_id: str, question: str, side: str, size: float
    ) -> ExecutedTrade:
        """Simulate a trade without touching the CLOB API."""
        trade_id = f"paper_{uuid.uuid4().hex[:8]}"
        now = datetime.utcnow()

        # Use signal's current_price as fill price (already fetched during evaluation),
        # fall back to CLOB lookup if not available
        signal_data = await db.get_signal(signal_id)
        price = None
        if signal_data:
            price = signal_data.get("current_price")
        if not price:
            price = await self._get_price(market_id, side)

        trade = ExecutedTrade(
            trade_id=trade_id,
            signal_id=signal_id,
            market_id=market_id,
            market_question=question,
            side=side,
            size=size,
            limit_price=price or 0.5,
            executed_price=price,
            status="paper",
            order_id=None,
            paper_trade=True,
            executed_at=now,
            filled_at=now,
        )

        await db.insert_executed_trade(
            trade_id=trade.trade_id,
            signal_id=trade.signal_id,
            market_id=trade.market_id,
            market_question=trade.market_question,
            side=trade.side,
            size=trade.size,
            limit_price=trade.limit_price,
            executed_price=trade.executed_price,
            status=trade.status,
            order_id=trade.order_id,
            paper_trade=True,
            executed_at=now.isoformat(),
        )

        logger.info(
            "paper_trade_executed",
            trade_id=trade_id,
            side=side,
            size=f"${size:.0f}",
            price=f"{price:.4f}" if price else "?",
        )
        return trade

    async def _live_trade(
        self, signal_id: str, market_id: str, question: str, market_slug: str, side: str, size: float,
        signal_token_id: str = "",
    ) -> ExecutedTrade:
        """Place a real FOK order via py-clob-client.

        Uses CLOB pricing APIs (midpoint/spread) for effective prices,
        since raw order books show 0.001/0.999 for negRisk markets.
        """
        await self._ensure_clob_client()

        from py_clob_client.clob_types import BalanceAllowanceParams, AssetType, OrderArgs, OrderType
        from py_clob_client.order_builder.constants import BUY

        # 0. Pre-check USDC balance to avoid noisy CLOB errors
        try:
            params = BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
            bal_data = await asyncio.to_thread(
                self._clob_client.get_balance_allowance, params
            )
            usdc_balance = int(bal_data.get("balance", 0)) / 1e6
            if usdc_balance < size:
                raise ValueError(
                    f"Insufficient USDC: ${usdc_balance:.2f} available, ${size:.2f} needed"
                )
        except ValueError:
            raise
        except Exception as e:
            logger.warning("balance_check_failed", error=str(e))

        # 1. Use token_id from whale trade data if available (most reliable),
        #    otherwise fall back to Gamma lookup (slug then condition_id)
        token_id = signal_token_id or ""
        if token_id:
            logger.debug("using_signal_token_id", token_id=token_id[:16])
        else:
            token_id = await self._get_token_id(market_id, side, market_slug=market_slug)
        if not token_id:
            raise ValueError(f"Could not find token_id for {market_id} {side}")

        # 2. Get effective pricing from CLOB APIs (works for both regular and negRisk)
        mid_data = await asyncio.to_thread(self._clob_client.get_midpoint, token_id)
        spread_data = await asyncio.to_thread(self._clob_client.get_spread, token_id)

        midpoint = float(mid_data.get("mid", 0))
        spread = float(spread_data.get("spread", 0))

        if not midpoint:
            raise ValueError(f"No midpoint for {market_id[:12]}")

        # Effective bid/ask from midpoint and spread
        eff_bid = round(midpoint - spread / 2, 4)
        eff_ask = round(midpoint + spread / 2, 4)

        # 3. Spread guard: skip if spread > 10% of midpoint
        if midpoint > 0 and spread / midpoint > 0.10:
            logger.warning(
                "spread_too_wide",
                spread=f"{spread:.4f}",
                midpoint=f"{midpoint:.4f}",
                pct=f"{spread / midpoint:.1%}",
                market_id=market_id[:12],
            )
            raise ValueError(
                f"Spread too wide: {spread:.4f} ({spread / midpoint:.1%} of midpoint)"
            )

        # 4. Calculate order parameters — buy at the effective ask (rounded to 2 decimals)
        buy_price = round(eff_ask, 2)
        # Use whole shares to guarantee maker_amount (price * shares) has <= 2 decimal
        # places. The CLOB rejects orders where maker_amount exceeds 2-decimal precision.
        shares_rounded = max(math.floor(size / buy_price), 5)  # min_order_size = 5

        # 5. Place FOK order
        order_args = OrderArgs(
            token_id=token_id,
            price=buy_price,
            size=shares_rounded,
            side=BUY,
        )

        signed_order = await asyncio.to_thread(
            self._clob_client.create_order, order_args
        )
        response = await asyncio.to_thread(
            self._clob_client.post_order, signed_order, OrderType.FOK
        )

        logger.debug("fok_order_response", response=str(response)[:500])

        # 6. Check response
        order_id = None
        if isinstance(response, dict):
            err = response.get("errorMsg", "")
            if response.get("success") is False or (err and "fully filled" not in err):
                raise ValueError(f"FOK order rejected: {err or response}")
            if "fully filled" in (err or ""):
                raise ValueError(f"FOK not filled — no liquidity at {buy_price}")
            order_id = response.get("orderID") or response.get("id")
        if not order_id:
            raise ValueError(f"No order ID in response: {str(response)[:200]}")

        # 7. Confirm fill
        await asyncio.sleep(2)

        fill_price = buy_price
        status = "filled"
        now = datetime.utcnow()

        try:
            order_info = await asyncio.to_thread(
                self._clob_client.get_order, order_id
            )
            logger.debug("order_fill_info", order_info=str(order_info)[:500])

            if isinstance(order_info, dict):
                order_status = str(order_info.get("status", "")).upper()
                size_matched = float(order_info.get("size_matched") or 0)

                if order_status == "MATCHED" or size_matched > 0:
                    status = "filled"
                elif order_status in ("CANCELLED", "CANCELED"):
                    raise ValueError(
                        f"FOK order cancelled — no fill (status={order_status})"
                    )
        except ValueError:
            raise
        except Exception as e:
            logger.warning(
                "fill_confirmation_failed", order_id=order_id, error=str(e)
            )

        # 8. Log slippage data
        slippage_vs_mid = fill_price - midpoint if fill_price and midpoint else None
        logger.info(
            "live_trade_executed",
            order_id=order_id,
            side=side,
            size=f"${size:.2f}",
            shares=f"{shares_rounded:.2f}",
            midpoint=f"{midpoint:.4f}",
            eff_bid=f"{eff_bid:.4f}",
            eff_ask=f"{eff_ask:.4f}",
            spread=f"{spread:.4f}",
            fill_price=f"{fill_price:.4f}" if fill_price else "?",
            slippage=f"{slippage_vs_mid:.4f}" if slippage_vs_mid is not None else "?",
        )

        # 9. Save to DB
        trade_id = f"live_{uuid.uuid4().hex[:8]}"

        trade = ExecutedTrade(
            trade_id=trade_id,
            signal_id=signal_id,
            market_id=market_id,
            market_question=question,
            side=side,
            size=size,
            limit_price=buy_price,
            executed_price=fill_price,
            status=status,
            order_id=order_id,
            paper_trade=False,
            executed_at=now,
            filled_at=now,
        )

        await db.insert_executed_trade(
            trade_id=trade.trade_id,
            signal_id=trade.signal_id,
            market_id=trade.market_id,
            market_question=trade.market_question,
            side=trade.side,
            size=trade.size,
            limit_price=trade.limit_price,
            executed_price=trade.executed_price,
            status=trade.status,
            order_id=trade.order_id,
            paper_trade=False,
            executed_at=now.isoformat(),
            filled_at=now.isoformat(),
            midpoint_price=midpoint,
            spread_width=spread,
        )

        return trade

    async def _get_token_id(self, market_id: str, side: str, market_slug: str = "") -> str | None:
        """Look up the token_id for a given market + side from Gamma.

        Prefers slug-based lookup (reliable) over condition_id (broken — returns wrong market).
        """
        import json as _json

        def _extract_token_id(market_data: dict, side: str) -> str | None:
            # Try legacy tokens field first
            for t in market_data.get("tokens", []):
                if t.get("outcome", "").upper() == side.upper():
                    return t.get("token_id")
            # Fall back to clobTokenIds + outcomes
            clob_ids = _json.loads(market_data.get("clobTokenIds", "[]"))
            outcomes = market_data.get("outcomes", "")
            if isinstance(outcomes, str):
                outcomes = _json.loads(outcomes)
            for i, outcome in enumerate(outcomes):
                if outcome.upper() == side.upper() and i < len(clob_ids):
                    return clob_ids[i]
            return None

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                # Prefer slug lookup — condition_id queries return wrong markets
                if market_slug:
                    resp = await client.get(
                        f"{settings.polymarket_gamma_url}/markets",
                        params={"slug": market_slug, "limit": 1},
                    )
                    resp.raise_for_status()
                    markets = resp.json()
                    if markets:
                        tid = _extract_token_id(markets[0], side)
                        if tid:
                            return tid

                # Fall back to condition_id if slug unavailable or failed
                resp = await client.get(
                    f"{settings.polymarket_gamma_url}/markets",
                    params={"condition_id": market_id, "limit": 1},
                )
                resp.raise_for_status()
                markets = resp.json()
                if markets:
                    # Verify the returned market actually matches
                    m = markets[0]
                    returned_cid = m.get("conditionId", "")
                    if returned_cid and not market_id.startswith(returned_cid):
                        logger.warning(
                            "gamma_condition_id_mismatch",
                            queried=market_id[:20],
                            returned=returned_cid[:20],
                        )
                        return None
                    return _extract_token_id(m, side)
        except Exception as e:
            logger.warning("token_id_lookup_failed", error=str(e))
        return None

    async def _get_price(self, market_id: str, side: str, market_slug: str = "") -> float | None:
        """Get current price for a market/side."""
        token_id = await self._get_token_id(market_id, side, market_slug=market_slug)
        if not token_id:
            return None
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{settings.polymarket_clob_url}/midpoint",
                    params={"token_id": token_id},
                )
                resp.raise_for_status()
                data = resp.json()
                mid = data.get("mid")
                return float(mid) if mid else None
        except Exception:
            return None
