"""Debug Gamma API token lookups for recent signals."""
import asyncio
import json
import httpx
import aiosqlite


async def main():
    async with aiosqlite.connect("data/pmbot.db") as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT market_id, market_question, market_slug "
            "FROM trading_signals ORDER BY created_at DESC LIMIT 3"
        )
        rows = await cur.fetchall()

    async with httpx.AsyncClient(timeout=15.0) as http:
        for r in rows:
            mid = r["market_id"]
            slug = r["market_slug"]
            q = r["market_question"][:50]
            print(f"=== {q} ===")
            print(f"  condition_id: {mid}")
            print(f"  slug: {slug}")

            # Query by condition_id
            resp = await http.get(
                "https://gamma-api.polymarket.com/markets",
                params={"condition_id": mid, "limit": 1},
            )
            markets = resp.json()
            if markets:
                m = markets[0]
                print(f"  Gamma question: {m.get('question', '?')[:50]}")
                print(f"  Gamma conditionId: {m.get('conditionId', '?')[:40]}")
                print(f"  Match: {m.get('conditionId') == mid}")
                print(f"  negRisk: {m.get('negRisk')}")
                ids = json.loads(m.get("clobTokenIds", "[]"))
                print(f"  clobTokenIds count: {len(ids)}")
                if ids:
                    print(f"  first id: {ids[0][:30]}...")
            else:
                print("  NOT FOUND by condition_id")

            # Also try by slug
            if slug:
                resp2 = await http.get(
                    "https://gamma-api.polymarket.com/markets",
                    params={"slug": slug, "limit": 1},
                )
                m2list = resp2.json()
                if m2list:
                    m2 = m2list[0]
                    print(f"  Slug match: {m2.get('question', '?')[:50]}")
                    print(f"  Slug conditionId: {m2.get('conditionId', '?')[:40]}")
                    ids2 = json.loads(m2.get("clobTokenIds", "[]"))
                    print(f"  Slug clobTokenIds count: {len(ids2)}")
                    if ids2:
                        print(f"  Slug first id: {ids2[0][:30]}...")
            print()


asyncio.run(main())
