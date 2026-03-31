"""One-shot test trade to verify CLOB connection and order placement."""

import asyncio
import httpx

from pmbot.config import settings


async def get_token_id(market_id: str, side: str, slug: str = "") -> str | None:
    """Look up token_id via Gamma — prefer slug (condition_id is unreliable)."""
    import json as _json

    def _extract(m: dict) -> str | None:
        for t in m.get("tokens", []):
            if t.get("outcome", "").upper() == side.upper():
                return t.get("token_id")
        clob_ids = _json.loads(m.get("clobTokenIds", "[]"))
        outcomes = m.get("outcomes", "")
        if isinstance(outcomes, str):
            outcomes = _json.loads(outcomes)
        for i, outcome in enumerate(outcomes):
            if outcome.upper() == side.upper() and i < len(clob_ids):
                return clob_ids[i]
        return None

    async with httpx.AsyncClient(timeout=15.0) as client:
        # Prefer slug lookup
        if slug:
            resp = await client.get(
                f"{settings.polymarket_gamma_url}/markets",
                params={"slug": slug, "limit": 1},
            )
            resp.raise_for_status()
            markets = resp.json()
            if markets:
                tid = _extract(markets[0])
                if tid:
                    return tid

        # Fall back to condition_id
        resp = await client.get(
            f"{settings.polymarket_gamma_url}/markets",
            params={"condition_id": market_id, "limit": 1},
        )
        resp.raise_for_status()
        markets = resp.json()
        if markets:
            return _extract(markets[0])
    return None


async def test_trade():
    from py_clob_client.client import ClobClient
    from py_clob_client.clob_types import OrderArgs, OrderType
    from py_clob_client.order_builder.constants import BUY

    print("=== CLOB Connection Test ===\n")

    # 1. Init client
    print("1. Initializing CLOB client...")
    if not settings.polygon_private_key:
        print("   FAILED — no POLYGON_PRIVATE_KEY")
        return
    try:
        client = ClobClient(
            settings.polymarket_clob_url,
            key=settings.polygon_private_key,
            chain_id=137,
        )
        client.set_api_creds(client.create_or_derive_api_creds())
        print("   OK\n")
    except Exception as e:
        print(f"   FAILED — {e}")
        return

    # 2. Find a market — use a recent signal from the bot's own DB
    print("2. Finding a tradeable market from recent signals...")
    import aiosqlite
    token_id = None
    market_name = None
    side = None

    async with aiosqlite.connect("data/pmbot.db") as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT market_id, market_question, market_slug, recommended_side, current_price "
            "FROM trading_signals "
            "WHERE created_at > datetime('now', '-6 hours') "
            "AND current_price BETWEEN 0.15 AND 0.85 "
            "ORDER BY created_at DESC LIMIT 10"
        )
        rows = await cur.fetchall()

    for r in rows:
        side = r["recommended_side"]
        tid = await get_token_id(r["market_id"], side, slug=r["market_slug"] or "")
        if not tid:
            print(f"   Skip (no token_id): {r['market_question'][:50]}")
            continue
        # Verify order book exists
        try:
            test_book = client.get_order_book(tid)
            if not (test_book.asks or []):
                print(f"   Skip (no asks): {r['market_question'][:50]}")
                continue
            token_id = tid
            market_name = r["market_question"][:80]
            side = r["recommended_side"]
            print(f"   Market: \"{market_name}\"")
            print(f"   Side: BUY {side}")
            print(f"   Signal price: {r['current_price']:.3f}")
            print(f"   Token: {token_id[:25]}...\n")
            break
        except Exception:
            print(f"   Skip (no order book): {r['market_question'][:50]}")

    if not token_id:
        print("   No suitable market found")
        return

    # 3. Get order book
    print("3. Fetching order book...")
    try:
        book = client.get_order_book(token_id)
        asks = book.asks or []
        bids = book.bids or []
        tick_size = float(book.tick_size or "0.01")
        min_size = float(book.min_order_size or "1")

        print(f"   Bids: {len(bids)}, Asks: {len(asks)}")
        print(f"   Tick size: {tick_size}, Min order size: {min_size}")

        if bids:
            print(f"   Best bid: {bids[0].price} (size: {bids[0].size})")
        if asks:
            print(f"   Best ask: {asks[0].price} (size: {asks[0].size})")
        else:
            print("   No asks — cannot buy")
            return

        best_ask = float(asks[0].price)
        best_bid = float(bids[0].price) if bids else 0
        spread = best_ask - best_bid

        # Get midpoint
        async with httpx.AsyncClient(timeout=10.0) as http:
            resp = await http.get(
                f"{settings.polymarket_clob_url}/midpoint",
                params={"token_id": token_id},
            )
            mid = float(resp.json().get("mid", 0))
        print(f"   Midpoint: {mid:.4f}")
        print(f"   Spread: {spread:.4f} ({spread/best_ask:.1%})\n")
    except Exception as e:
        print(f"   FAILED — {e}")
        return

    # Spread guard
    if best_ask > 0 and spread / best_ask > 0.15:
        print(f"   Spread too wide ({spread/best_ask:.1%}) — skipping trade")
        print("   (Connection test passed — order book fetched OK)")
        return

    # 4. Place $1 FOK order
    size_usd = 1.0
    shares = size_usd / best_ask

    # Round price to tick size
    tick_decimals = max(len(str(tick_size).rstrip('0').split('.')[-1]), 1)
    price_rounded = round(round(best_ask / tick_size) * tick_size, tick_decimals)

    # Round shares to 2 decimal places (CLOB requirement)
    shares_rounded = round(shares, 2)
    if shares_rounded < min_size:
        shares_rounded = min_size

    print(f"4. Placing ${size_usd} FOK BUY order...")
    print(f"   Price: {price_rounded} (tick={tick_size})")
    print(f"   Shares: {shares_rounded}")
    print(f"   Cost: ~${price_rounded * shares_rounded:.2f}")

    try:
        order_args = OrderArgs(
            token_id=token_id,
            price=price_rounded,
            size=shares_rounded,
            side=BUY,
        )
        signed_order = client.create_order(order_args)
        print("   Signed OK")

        response = client.post_order(signed_order, OrderType.FOK)
        print(f"   Response: {response}\n")

        order_id = None
        if isinstance(response, dict):
            if response.get("success") is False:
                print(f"   REJECTED: {response.get('errorMsg', response)}")
                return
            order_id = response.get("orderID") or response.get("id")

        if order_id:
            print(f"5. Checking fill (order {order_id[:20]}...)...")
            await asyncio.sleep(2)
            try:
                info = client.get_order(order_id)
                status = info.get("status", "?")
                matched = info.get("size_matched", "0")
                print(f"   Status: {status}")
                print(f"   Size matched: {matched}")

                if status == "MATCHED" or float(matched or 0) > 0:
                    print(f"\n   TEST TRADE FILLED!")
                    print(f"   Cost: ~${price_rounded * float(matched):.2f}")
                    print(f"   Slippage vs mid: {price_rounded - mid:+.4f}")
                else:
                    print(f"\n   Order not filled (status={status})")
            except Exception as e:
                print(f"   Fill check error: {e}")
        else:
            print(f"   No order ID — response: {response}")

    except Exception as e:
        print(f"   FAILED — {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(test_trade())
