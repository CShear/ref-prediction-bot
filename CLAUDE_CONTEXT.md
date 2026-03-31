# Claude Context File - Prediction Market Bot

**Last Updated:** February 5, 2026
**Purpose:** Context for Claude to resume work on this project

## Project Goal

Build a trading bot for Polymarket prediction markets to profit from arbitrage opportunities with $1-5K starting capital. Focus on **fast-resolving markets** to enable compounding returns.

## Current State

### What's Working
- Virtual environment set up at `.venv/`
- Package installed in editable mode (`pip install -e .`)
- CLI tool works: `pmbot scan`, `pmbot status`, `pmbot test-connection`
- NegRisk scanner identifies political arbitrage opportunities
- Fee model calibrated at ~2.5% total (taker + winner + gas)

### Key Files
```
src/pmbot/
├── cli.py                      # Main CLI entry point
├── config.py                   # Settings (API URLs, etc.)
├── data/
│   ├── polymarket.py           # API clients (Gamma + CLOB)
│   └── models.py               # Data structures
└── strategy/
    ├── negrisk_scanner.py      # Political NegRisk arbitrage scanner
    ├── opportunity_logger.py   # Track A - arbitrage validation
    └── opportunity_hunter.py   # Track B - meta-opportunity hunting
```

### Commands
```bash
source .venv/bin/activate
pmbot scan --duration 60 --max-markets 500   # Run opportunity scan
pmbot status                                  # Show config
pmbot test-connection                         # Test API connectivity
python -m pmbot.strategy.negrisk_scanner      # Direct NegRisk scan
```

## Key Technical Concepts

### NegRisk Markets
- Multi-outcome markets where exactly ONE outcome wins
- Example: "Who will win the GA-14 election?" with 22 candidates
- Sum of all YES prices should equal $1.00
- If sum < $1.00 → BUY ALL YES strategy (buy 1 YES of each)
- If sum > $1.00 → SELL ALL YES strategy (more complex execution)

### Fee Structure
- Taker fee: ~1%
- Winner fee: ~2%
- Gas: ~0.5%
- **Minimum profitable spread: >2.5%**

### False Positive Filters
The scanner must exclude:
1. Sports matches (have 3 outcomes: win/lose/draw)
2. Non-exclusive markets ("which states will X visit" - multiple can be true)
3. Markets with duplicate candidates
4. Sum > 1.3 or < 0.6 (likely not true NegRisk)

## Where We Left Off

### Last Activity
Completed comprehensive scan of all active Polymarket events. Found 85 political NegRisk markets, but only ONE with both:
- Fast resolution (<30 days)
- Profitable spread (>2.5% after fees)

**Best opportunity:** GA-14 Special Election
- 10 days to resolution
- 25.9% net profit
- $880 minimum liquidity limits position size

### User's Key Insight
Capital efficiency matters - need fast-resolving markets to compound returns:
- 26 trades/year at 3% each = (1.03)^26 = 116% annual return
- Long-dated markets (2028 election) are not useful despite large spreads

## Potential Next Steps

1. **Real-time monitoring system**
   - Alert when spreads exceed threshold
   - Track opportunity appearance/disappearance timing
   - Measure how long opportunities persist

2. **Execution infrastructure**
   - Integrate with Polymarket CLOB API for actual trading
   - Build order execution for BUY ALL YES strategy
   - Handle gas optimization on Polygon

3. **Backtesting**
   - Historical analysis of how often opportunities appear
   - Measure bot competition response times
   - Validate fee assumptions

4. **Alternative strategies**
   - Market making (provide liquidity, earn spread)
   - News-based trading (react to events faster than market)
   - Cross-market arbitrage (if Polymarket has related markets)

## API Information

- **Gamma API**: `https://gamma-api.polymarket.com` - Market metadata, events
- **CLOB API**: `https://clob.polymarket.com` - Order books, trading
- No API key required for read operations
- Rate limiting: ~10 req/sec seems safe

## Important Caveats

1. **Opportunities are rare** - Most of the time, markets are efficiently priced
2. **Bots are fast** - Mispricings get corrected in minutes
3. **Liquidity limits position size** - Even good opportunities may only support $100-500 trades
4. **This is not financial advice** - Research project only

## Environment

- Python 3.11+
- Key dependencies: httpx, typer, rich, structlog
- Network: Polygon (MATIC) for on-chain settlement
- No wallet/private key configured yet (read-only mode)
