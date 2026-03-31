# Polymarket Hybrid Trading Bot

## What This Is
A trading bot that combines **whale wallet tracking** (following top Polymarket traders) with **AI probability estimation** (Claude Haiku) to find trading opportunities. When both whales and AI agree on a market direction, it generates a signal, auto-executes, and sends Telegram notifications.

## Current Status
- **Mode**: LIVE trading ($100 bankroll test)
- **Running since**: Feb 9 (paper), switched to live Feb 13, 2026
- **Edge threshold**: 2% (lowered from 10% for testing)
- **Min confidence**: 40/100
- **Auto-execute**: YES — all trades execute automatically (paper and live), Telegram gets notifications
- **Crypto filter**: Short-term crypto "Up or Down" markets are excluded (AI lacks real-time price data)
- **Goal**: Validate whether AI+whale strategy is profitable with real money (slippage, execution quality)
- **Wallet**: EOA `0xYOUR_EOA_WALLET`, Polymarket proxy `0xYOUR_PROXY_WALLET`
- **Bankroll**: $100 USDC on Polygon, position sizes ~$5 per trade
- **Note**: Database was restored from local backup on Feb 11 after server DB was wiped; Feb 10 data was lost

## Deployment

- **Server**: Hetzner VPS at `YOUR_SERVER_IP` ($3.29/month, CX22, Ubuntu 24.04)
- **Repo**: `https://github.com/CShear/ref-prediction-bot`
- **Path on server**: `/opt/pmbot`
- **SSH**: `ssh root@YOUR_SERVER_IP`

## How to Start/Stop the Bot (on Hetzner server)

```bash
ssh root@YOUR_SERVER_IP

cd /opt/pmbot

# Start (live mode — no --paper flag)
nohup .venv/bin/python -u -m pmbot.cli run > logs/pmbot.log 2>&1 &

# Start (paper mode)
# nohup .venv/bin/python -u -m pmbot.cli run --paper > logs/pmbot.log 2>&1 &

# Stop
pkill -f 'pmbot.cli run'

# Check if running
pgrep -f 'pmbot.cli run' && echo "Running" || echo "Stopped"

# Watch logs
tail -f logs/pmbot.log

# Deploy updates (from local machine)
# git push origin main
# ssh root@YOUR_SERVER_IP "cd /opt/pmbot && git pull && pkill -f 'pmbot.cli run'; sleep 2; nohup .venv/bin/python -u -m pmbot.cli run > logs/pmbot.log 2>&1 &"
```

**IMPORTANT**: After deploying, always verify the database was NOT wiped:
```bash
ssh root@YOUR_SERVER_IP "cd /opt/pmbot && .venv/bin/python -c \"import asyncio,aiosqlite
async def c():
    async with aiosqlite.connect('data/pmbot.db') as conn:
        for t in ['whale_wallets','whale_trades','trading_signals','executed_trades']:
            cur=await conn.execute(f'SELECT COUNT(*) FROM {t}')
            print(f'{t}: {(await cur.fetchone())[0]}')
asyncio.run(c())\""
```
If whale_wallets is 0, the database was wiped — restore from local: `scp data/pmbot.db root@YOUR_SERVER_IP:/opt/pmbot/data/pmbot.db`

## How to Check Results

```bash
cd /path/to/ref-prediction-bot

# Quick summary
.venv/bin/python -c "
import asyncio, aiosqlite
async def report():
    async with aiosqlite.connect('data/pmbot.db') as conn:
        for table in ['whale_trades', 'ai_predictions', 'trading_signals', 'executed_trades']:
            cursor = await conn.execute(f'SELECT COUNT(*) FROM {table}')
            print(f'{table}: {(await cursor.fetchone())[0]}')

        # Show all trading signals with edge data
        cursor = await conn.execute('''
            SELECT signal_id, market_question, recommended_side,
                   current_price, ai_probability, expected_edge,
                   confidence_score, whale_consensus_pct, whale_count,
                   suggested_position_size, status, created_at
            FROM trading_signals ORDER BY created_at
        ''')
        rows = await cursor.fetchall()
        print(f'\n=== TRADING SIGNALS ({len(rows)} total) ===')
        for r in rows:
            print(f'  [{r[10]:8s}] {r[2]:3s} \"{r[1][:50]}\"')
            print(f'    price={r[3]:.3f} ai={r[4]:.3f} edge={r[5]:+.3f} conf={r[6]:.0f} whales={r[8]}({r[7]:.0%}) size=\${r[9]:.0f} at={r[11]}')
asyncio.run(report())
"
```

## Edge Analysis Query

To analyze which edge threshold would be most profitable, run:

```bash
.venv/bin/python -c "
import asyncio, aiosqlite
async def analyze():
    async with aiosqlite.connect('data/pmbot.db') as conn:
        # All AI predictions grouped by edge bucket
        cursor = await conn.execute('''
            SELECT
                CASE
                    WHEN ABS(divergence) < 0.02 THEN 'under_2pct'
                    WHEN ABS(divergence) < 0.05 THEN '2_to_5pct'
                    WHEN ABS(divergence) < 0.10 THEN '5_to_10pct'
                    WHEN ABS(divergence) < 0.20 THEN '10_to_20pct'
                    ELSE 'over_20pct'
                END as edge_bucket,
                COUNT(*) as count,
                AVG(ABS(divergence)) as avg_edge,
                AVG(estimated_probability) as avg_ai_prob,
                AVG(market_price) as avg_mkt_price
            FROM ai_predictions
            GROUP BY edge_bucket
            ORDER BY avg_edge
        ''')
        rows = await cursor.fetchall()
        print('Edge Distribution of AI Predictions:')
        print(f'  {\"Bucket\":15s} {\"Count\":>6s} {\"Avg Edge\":>10s} {\"Avg AI\":>8s} {\"Avg Mkt\":>8s}')
        for r in rows:
            print(f'  {r[0]:15s} {r[1]:6d} {r[2]:10.1%} {r[3]:8.1%} {r[4]:8.1%}')

        # Trading signals by edge size
        cursor = await conn.execute('''
            SELECT expected_edge, market_question, recommended_side,
                   confidence_score, status, created_at
            FROM trading_signals
            ORDER BY ABS(expected_edge)
        ''')
        rows = await cursor.fetchall()
        print(f'\nTrading Signals by Edge Size ({len(rows)} total):')
        for r in rows:
            print(f'  edge={r[0]:+.3f} conf={r[3]:.0f} [{r[4]}] {r[2]} \"{r[1][:50]}\"')
asyncio.run(analyze())
"
```

## Key Files

| File | Purpose |
|------|---------|
| `.env` | All config (API keys, thresholds) |
| `data/pmbot.db` | SQLite database with all collected data |
| `logs/pmbot.log` | Runtime logs |
| `src/pmbot/config.py` | Settings with validation |
| `src/pmbot/signals/combiner.py` | Signal generation logic (whale + AI) |
| `src/pmbot/signals/scorer.py` | Confidence scoring (0-100) |
| `src/pmbot/ai/engine.py` | Claude Haiku probability engine |
| `src/pmbot/whale/tracker.py` | Whale wallet tracking orchestrator |
| `src/pmbot/whale/leaderboard.py` | Leaderboard API polling (populates whale_wallets) |
| `src/pmbot/whale/wallet_monitor.py` | Polls individual whale wallets for trades |
| `src/pmbot/telegram/bot.py` | Telegram alert bot |
| `src/pmbot/execution/executor.py` | Trade executor (paper + live) |
| `src/pmbot/execution/resolver.py` | Checks if markets resolved, calculates P&L |
| `src/pmbot/scheduler/runner.py` | Main app runner wiring everything |

## Database Tables

- **whale_wallets** — ~225 tracked top traders from leaderboard (refreshed every 15 min)
- **whale_trades** — Every trade by tracked wallets (columns: market_id, market_slug, token_id, side, outcome, size, price, timestamp)
- **ai_predictions** — Every Claude evaluation (columns: estimated_probability, market_price, divergence, divergence_pct, reasoning, confidence, outcome_price, game_start_time). `outcome_price` resolved nightly (1.0=YES won, 0.0=NO won, NULL=unresolved). `game_start_time` from Gamma for sports markets.
- **trading_signals** — Signals where whale + AI agreed (columns: expected_edge, confidence_score, whale_consensus_pct, status)
- **executed_trades** — Paper/live trades (columns: trade_id, signal_id, market_id, market_question, side, size, executed_price, status, outcome, pnl, resolved_at)

## Config Thresholds (in .env)

- `AI_DIVERGENCE_THRESHOLD=0.05` — Minimum 5% edge to generate signal (raised from 2% based on 1700-signal backtest)
- Max edge cap: 20% — edges above this are filtered out (likely AI misreading bet structure)
- `SIGNAL_MIN_CONFIDENCE=50` — Minimum composite score (raised from 40; backtest shows 50+ has +19% ROI)
- `WHALE_MIN_COUNT=7` — Minimum 7 whales on same side (new; backtest shows +27.7% ROI)
- `WHALE_MIN_VOLUME=10000.0` — Minimum $10k trading volume to qualify as a whale
- `WHALE_CONSENSUS_THRESHOLD=0.60` — 60% of whales must agree
- Price filter: 10%-90% — markets outside this range are skipped (dead/resolved markets)
- `MAX_POSITION_PCT=0.05` — Max 5% of bankroll per trade ($250)
- `MAX_EXPOSURE_PCT=0.60` — Max 60% total exposure
- `INITIAL_BANKROLL=5000.0`
- `SCHEDULER_TIMEZONE=America/New_York` — Default in config.py (server is UTC; see Known Issues)

## Telegram Bot
- Bot: @my_polymarketsignal_bot
- User: @YOUR_TELEGRAM_USERNAME (chat_id: YOUR_CHAT_ID)
- Signals show APPROVE / HALF SIZE / SKIP buttons (only used in manual live mode)
- Auto-execute enabled: both paper and live trades execute automatically
- Trade execution notifications sent to Telegram (live trades)
- Trade resolution notifications: individual win/loss + P&L for each resolved trade
- Batch resolution summary when multiple trades resolve at once
- Trade + prediction resolution checked daily at 11:50 PM ET (TradeResolver queries Gamma API for outcomePrices on both executed_trades and ai_predictions)
- Daily report at 11:59 PM ET with comprehensive stats, ROI, open positions, and insights

## Architecture
```
Leaderboard API → Whale Tracker (top PnL wallets with $10k+ volume, refreshed every 15 min)
                         ↓
                  Wallet Monitor (polls each wallet every 30s via /activity?type=TRADE)
                         ↓
                  Consensus Detector (groups by market, checks 60% threshold)
                         ↓
              Signal Combiner (runs AI for each consensus signal)
                         ↓
                    AI Engine (3x Claude Haiku calls, median probability)
                         ↓
                  Confidence Scorer (0-100 composite score)
                         ↓
                  Position Sizer (half-Kelly, capped at 5%)
                         ↓
                  Auto-Execute → Trade Executor → Telegram Notification
```

**Startup sequence**: Database init → Telegram bot start → Leaderboard refresh (immediate, blocking) → Scheduler start → Jobs begin

## P&L Analysis Query

```bash
.venv/bin/python -c "
import asyncio, aiosqlite
async def pnl():
    async with aiosqlite.connect('data/pmbot.db') as conn:
        # Overall P&L
        cursor = await conn.execute('''
            SELECT outcome, COUNT(*), SUM(pnl), AVG(pnl)
            FROM executed_trades WHERE outcome IS NOT NULL
            GROUP BY outcome
        ''')
        rows = await cursor.fetchall()
        print('=== P&L SUMMARY ===')
        total_pnl = 0
        for r in rows:
            print(f'  {r[0]}: {r[1]} trades, total=\${r[2]:+.2f}, avg=\${r[3]:+.2f}')
            total_pnl += r[2] or 0
        print(f'  TOTAL P&L: \${total_pnl:+.2f}')

        # Per-trade detail
        cursor = await conn.execute('''
            SELECT t.trade_id, t.market_question, t.side, t.size, t.executed_price,
                   t.outcome, t.pnl, s.expected_edge, s.confidence_score, t.resolved_at
            FROM executed_trades t
            LEFT JOIN trading_signals s ON t.signal_id = s.signal_id
            ORDER BY t.resolved_at NULLS LAST
        ''')
        rows = await cursor.fetchall()
        print(f'\n=== ALL TRADES ({len(rows)}) ===')
        for r in rows:
            status = f'{r[5]} pnl=\${r[6]:+.2f}' if r[5] else 'OPEN'
            print(f'  {r[0]}: {r[2]} \"{r[1][:45]}\" size=\${r[3]:.0f} price={r[4]:.3f} edge={r[7]:+.3f} conf={r[8]:.0f} → {status}')
asyncio.run(pnl())
"
```

## Known Issues / Notes
- The `/trades` Data API endpoint returns 0 for some wallets; we use `/activity?type=TRADE` instead
- Negrisk (multi-outcome) markets use `slug` for Gamma lookup instead of `conditionId`
- AI predictions are cached for 2 hours to control Claude API costs (~$15-30/month)
- Short-term crypto "Up or Down" markets produce false positives (AI gives ~50% for nearly-expired markets)
- APScheduler skips overlapping poll cycles if previous one is still running (expected with ~225 wallets)
- **Timezone mismatch (FIXED Feb 11)**: `scheduler_timezone` defaults to `America/New_York` but server is UTC. Using naive `datetime.now()` with APScheduler caused the leaderboard refresh to be scheduled 5 hours late. Fix: leaderboard refresh now runs directly at startup before the scheduler, avoiding the timezone issue entirely.
- **Database not gitignored**: `git pull` on the server can recreate `data/` with an empty `.gitkeep`, wiping the database. Always verify DB after deploys. Keep a local backup.
- Some CLOB midpoint queries return 404 for expired/delisted markets — these are logged as warnings and safely skipped
- **Resolved market filter (FIXED Feb 11)**: Markets with price <5% or >95% are now skipped in `combiner.py`. Whale trades from before a game ends create false consensus; by the time the bot evaluates, the price is at 0.1% (game over) and the AI sees a huge fake edge. The filter logs `skipping_resolved_market` at info level. This catches NBA games, tennis matches, soccer, expired date-based markets, etc.

## CLOB / Live Trading Notes

### Gamma API
- **`condition_id` parameter is BROKEN** — always returns wrong market. Use `slug` parameter instead.
- `clobTokenIds` field is a JSON string like `["id1","id2"]`. `tokens` field is usually empty. Use `clobTokenIds` + `outcomes` to map side→token_id.

### NegRisk Markets
- ~93% of active Polymarket markets are negRisk (multi-outcome under one event)
- Raw order books show 0.001/0.999 prices — these are NOT real spreads
- Use CLOB pricing APIs for effective prices: `client.get_midpoint(token_id)`, `client.get_spread(token_id)`, `client.get_price(token_id, side="buy")`
- Buy price = midpoint + spread/2, sell price = midpoint - spread/2
- py-clob-client auto-detects negRisk via `/neg-risk` endpoint and uses correct exchange contract

### Order Placement
- **FOK (Fill or Kill)**: Immediate fill or rejection. Price must be at or above effective ask to fill.
- FOK at midpoint will NOT fill (midpoint < ask). Must price at effective ask.
- GTC orders go LIVE in the order book (not recommended for auto-trading)
- USDC decimal precision: maker amount (price * shares) must have max 2 decimal places. Round price to 2 decimals.
- `min_order_size` = 5 shares for most markets

### Polymarket Proxy Wallet
- When user deposits via Polymarket UI, funds go to a proxy wallet (different address from EOA)
- py-clob-client needs: `signature_type=2` and `funder=<proxy_wallet_address>`
- Config: `POLYGON_PROXY_WALLET=0xYOUR_PROXY_WALLET`

### Position Sizing for $100 Bankroll
- Min position: $1 (lowered from $10)
- Rounded to nearest $1 (was $10)
- With 5% max: every trade ≈ $5
