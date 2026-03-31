"""Find a recent valid signal to test trade with."""
import asyncio
import aiosqlite


async def main():
    async with aiosqlite.connect("data/pmbot.db") as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT signal_id, market_id, market_question, recommended_side, "
            "current_price, expected_edge, confidence_score "
            "FROM trading_signals "
            "WHERE created_at > datetime('now', '-4 hours') "
            "ORDER BY created_at DESC LIMIT 5"
        )
        rows = await cur.fetchall()
        if not rows:
            print("No recent signals")
            return
        for r in rows:
            print(f"{r['signal_id'][:12]} {r['recommended_side']} "
                  f"price={r['current_price']:.3f} edge={r['expected_edge']:+.3f} "
                  f"conf={r['confidence_score']:.0f}")
            print(f"  {r['market_question'][:70]}")
            print(f"  market_id={r['market_id'][:30]}")
            print()


asyncio.run(main())
