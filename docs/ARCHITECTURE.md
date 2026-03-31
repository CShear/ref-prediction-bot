# Prediction Market Trading Bot - System Architecture

## Document Status
- **Version:** 0.3 (Added opportunity discovery framework)
- **Last Updated:** 2025-02-04
- **Status:** Incorporates feedback on strategy viability, execution risk, scope, and meta-opportunity hunting

---

## 1. Project Overview

### 1.1 Goals
Build a trading bot for prediction markets (Polymarket) that generates returns through:
1. **Arbitrage** - Exploit structural mispricings (NegRisk rebalancing, single-condition arbitrage)
2. **Information Edge** - Specific, testable strategies based on detectable market inefficiencies

### 1.2 Critical Assumption (Must Validate First)
**This project assumes actionable arbitrage opportunities exist at our capital level.**

Before building anything, we must validate:
- Do spreads >2% actually appear on markets we can trade?
- How frequently? For how long?
- At what depth (can we deploy $100? $500?)
- After fees and gas, is there profit?

**If validation fails, we pivot or kill the project.** This is the right outcome.

### 1.3 Success Criteria
- Positive risk-adjusted returns over 3-month period
- No catastrophic losses (hard cap at 20% of capital)
- System uptime >99% during market hours
- Clean, maintainable codebase that others can contribute to

### 1.4 Constraints
| Constraint | Value | Rationale |
|------------|-------|-----------|
| Initial Capital | $500 → $1,000 - $5,000 | Start minimal, scale if validated |
| Language | Python 3.11+ | Ecosystem fit, collaboration |
| Platform | Polymarket only (initially) | Reduce complexity, prove viability first |
| Max Position Size | 10% of capital per market | Risk management |
| Max Daily Loss | 5% of capital | Circuit breaker |

---

## 2. Opportunity Discovery

### 2.1 Beyond Traditional Arbitrage

The obvious plays (single-condition arbitrage, cross-platform spreads) are heavily competed. But rapid market growth and bot proliferation create **second-order opportunities** that may be less contested.

### 2.2 Meta-Strategies to Explore

#### Gaming the Bots
Bots have predictable behaviors. Can we exploit them?

| Bot Behavior | Potential Exploit |
|--------------|-------------------|
| React to price movements with fixed logic | Front-run predictable rebalancing |
| Avoid complex/ambiguous markets | Find alpha in markets bots skip |
| All react to same signals simultaneously | Provide liquidity during bot-driven volatility |
| Have latency floors they can't beat | Find opportunities in their blind spots |
| Focus on high-volume markets | Exploit inefficiencies in newer/smaller markets |

#### Liquidity Provision to Bot Flow
If bots need to trade frequently, someone profits from the other side:
- Market-make on markets with heavy bot activity
- Earn spread from bot-driven order flow
- Position ahead of predictable bot rebalancing

#### New Market Exploitation
Platform growth creates temporary inefficiencies:
- New market types launched (bots need time to adapt)
- New categories with fewer sophisticated participants
- Fee structure changes that create arbitrage windows
- Settlement rule changes that bots mishandle

#### Complexity as Moat
What's hard to automate may be underexploited:
- Markets with subjective resolution criteria
- Multi-leg opportunities requiring human judgment
- Events that require contextual interpretation
- Time-sensitive news that's hard to parse programmatically

#### Retail Flow Indicators
New users entering prediction markets often:
- Overbet favorites (longshot bias in reverse for "sure things")
- React slowly to news
- Create temporary mispricings during high-publicity events
- Follow social media sentiment predictably

### 2.3 Phase 0 Opportunity Hunting

In addition to validating traditional arbitrage, Phase 0 should actively hunt for opportunities:

**Questions to answer:**
1. What markets do bots avoid? Why? Is there alpha there?
2. When do large price movements happen? What triggers them?
3. Are there patterns in how prices move after specific events?
4. Do new market launches show predictable inefficiencies?
5. Is there detectable "bot signature" behavior we can anticipate?
6. What happens during high-volatility periods? Who profits?

**Data to collect:**
- Bot-like trading patterns (high frequency, small size, consistent timing)
- Market categories with less sophisticated competition
- Price movement patterns around news events
- New market behavior in first 24-48 hours
- Correlation between social media activity and price movements

### 2.4 Opportunity Taxonomy

| Opportunity Type | Competition Level | Our Potential Edge |
|------------------|-------------------|-------------------|
| Single-condition arb | Extreme | Low - speed disadvantage |
| NegRisk rebalancing | High | Medium - complexity helps |
| Cross-platform arb | High | Low - capital/complexity |
| Bot behavior exploitation | Unknown | Medium - requires discovery |
| New market inefficiencies | Medium | Medium - early mover advantage |
| Complexity-based alpha | Low-Medium | High - human judgment |
| News/event reaction | Medium | Medium - if we find specific edge |

**Key insight:** We should spend Phase 0 not just validating known strategies, but actively discovering where the *actual* opportunities are in the current market structure.

### 2.5 Concrete "Game the Gamers" Hypotheses to Test

These are specific, testable ideas for Phase 0:

#### Hypothesis 1: Bot Rebalancing Creates Predictable Waves
**Theory:** When a significant price move happens, arbitrage bots all rebalance simultaneously, creating a secondary price movement that overshoots.
**Test:** Track price movements after large (>5%) moves. Is there a predictable reversion pattern 1-5 minutes later?
**Exploit:** If yes, fade the bot-driven overreaction.

#### Hypothesis 2: New Markets Are Mispriced for 24-48 Hours
**Theory:** Bots need time to integrate new markets. Early prices are set by less sophisticated participants.
**Test:** Track new market launches. Compare initial prices to prices after 48 hours. Is there systematic mispricing?
**Exploit:** If yes, build alert system for new market launches and trade early.

#### Hypothesis 3: Low-Volume Markets Have Persistent Spreads
**Theory:** Bots focus on high-volume markets (more profit per trade). Low-volume markets may have wider, longer-lasting spreads.
**Test:** Compare spread persistence across volume tiers. Do low-volume markets have 10x longer opportunity windows?
**Exploit:** If yes, focus on less liquid markets where speed matters less.

#### Hypothesis 4: News Events Create Predictable Bot Behavior
**Theory:** Bots react to price feeds but not news. When news breaks, humans trade first, then bots follow the price movement.
**Test:** Track price movements around scheduled events (earnings, debates, sports). Is there a "bot lag" pattern?
**Exploit:** If yes, trade ahead of predictable bot reactions to news.

#### Hypothesis 5: Weekend/Off-Hours Have Less Competition
**Theory:** Some bot operators don't run 24/7. Weekends and late nights may have fewer competitors.
**Test:** Compare opportunity frequency and duration by time of day and day of week.
**Exploit:** If yes, focus trading during low-competition windows.

#### Hypothesis 6: Complex Resolution Markets Are Underpriced
**Theory:** Markets with subjective or complex resolution criteria are hard to model. Bots may avoid them or misprice them.
**Test:** Identify markets with subjective resolution. Compare efficiency metrics to objective markets.
**Exploit:** If yes, develop expertise in specific complex market types.

**Phase 0 deliverable:** Test each hypothesis with data. Rank by potential and competition level. Choose 1-2 to pursue.

---

## 3. Competitive Analysis

### 2.1 Who We're Competing Against

| Competitor Type | Advantages | Our Disadvantage |
|-----------------|------------|------------------|
| Professional market makers | Sub-millisecond latency, large capital, sophisticated infrastructure | We can't compete on speed |
| Existing arbitrage bots | Already deployed, battle-tested, established connections | We're starting from scratch |
| Institutional traders | Research teams, proprietary data, capital to move markets | We have limited capital and no proprietary data |

### 2.2 Where We Might Have Edge

| Potential Edge | Reality Check |
|----------------|---------------|
| NegRisk complexity | Multi-condition math is harder; fewer competitors. But: still contested |
| Niche markets | Less liquid markets have wider spreads but also: harder to exit, higher risk |
| Patience | We can wait for high-confidence opportunities. But: opportunity cost |

### 2.3 Honest Assessment

**Single-condition arbitrage (YES + NO < $1):**
- Most obvious opportunity
- Heavily competed
- Opportunities last seconds, not minutes
- Spreads often <0.5% after fees
- **Likely not viable at our capital/speed level**

**NegRisk rebalancing:**
- More complex, fewer competitors
- Documented $29M in profits (73% of all arbitrage)
- Higher capital efficiency
- **More promising, but still competitive**

**Cross-platform arbitrage:**
- Documented 3-7% spreads
- Settlement rule risk is real and dangerous
- Capital fragmented across platforms
- **Deferred until single-platform proven**

### 2.4 Go/No-Go Criteria

After Phase 0 validation, we proceed only if:
- [ ] Observed ≥10 actionable opportunities per day with >2.5% net spread
- [ ] Average opportunity persists ≥5 seconds (time to detect and execute)
- [ ] Order book depth supports ≥$100 per opportunity
- [ ] Expected value per trade > $2 after all costs

If these criteria aren't met, we either pivot strategy or kill the project.

---

## 3. Fee Model

### 3.1 Cost Structure

| Cost Type | Polymarket | Notes |
|-----------|------------|-------|
| Trading Fee | ~0% maker / ~1% taker | Varies by market type |
| Spread Cost | Variable | Often 1-3% round trip |
| Gas (Polygon) | ~$0.01-0.10 | Can spike during congestion |
| Winner Fee | 2% | Charged on winning positions at resolution |

### 3.2 Break-Even Calculation

For single-condition arbitrage:
```
Gross spread required = Trading fees + Gas + Winner fee + Profit margin

Example with $500 deployed:
- Trading fees: ~$5 (1% round trip)
- Gas: ~$0.20 (2 transactions)
- Winner fee: ~$5 (2% of $250 winning side)
- Minimum profit: $2

Break-even spread: ($5 + $0.20 + $5 + $2) / $500 = 2.44%
```

**Implication:** We need spreads >2.5% to profit. Spreads <2% are unprofitable.

### 3.3 Expected Returns (Optimistic Scenario)

| Metric | Assumption | Value |
|--------|------------|-------|
| Opportunities per day | 10 | Needs validation |
| Average spread | 3% | Needs validation |
| Capital per trade | $200 | Conservative |
| Success rate | 90% | Accounting for leg failures |
| Net profit per successful trade | $3 | After all costs |

**Daily expectation:** 10 × 90% × $3 = $27/day = ~$800/month

**Reality check:** These assumptions are optimistic. Validation phase will provide real numbers.

---

## 4. Failure Mode Analysis

### 4.1 Execution Failures

#### Leg-Out Risk (Critical)
**Scenario:** Buy YES at $0.48, but NO order fails or gets front-run.

| Failure Cause | Probability | Impact | Mitigation |
|---------------|-------------|--------|------------|
| Network latency | Medium | Hold unwanted directional position | Tight timeouts, pre-built orders |
| Order book depth gone | Medium | Partial fill or rejection | Check depth before both orders |
| API rate limiting | Low | Delayed second order | Stay well under limits |
| Partial fills | Medium | Unbalanced position | Accept only full fills or cancel |

**Expected loss model:**
- Assume 10% of arbitrage attempts result in leg-out
- Average loss when legged-out: 5% of position (directional exposure)
- With $200 positions: 10% × 5% × $200 = $1 expected loss per attempt
- Must be factored into break-even calculation

**Recovery strategy for legged-out positions:**
1. Immediately attempt to close at market (accept small loss)
2. If spread is small, hold and hope for mean reversion (risky)
3. Set hard stop-loss at 10% of position value
4. Never hold overnight unless intentional

#### Order Rejection
**Scenario:** Order rejected due to insufficient balance, invalid parameters, or market closed.

| Mitigation |
|------------|
| Pre-validate all orders before submission |
| Maintain balance buffer (never use 100% of capital) |
| Check market status before trading |

### 4.2 Platform Failures

#### API Downtime
**Scenario:** Polymarket API goes down while holding positions.

| Impact | Mitigation |
|--------|------------|
| Can't exit positions | Accept as platform risk; keep position sizes small |
| Miss opportunities | Log and analyze; nothing to do |
| Stale data leading to bad trades | Implement heartbeat checks; halt trading if data stale >10s |

#### Blockchain Congestion
**Scenario:** Polygon network congested, transactions stuck.

| Impact | Mitigation |
|--------|------------|
| Orders don't confirm | Set appropriate gas limits; implement retry with higher gas |
| Position state unclear | Wait for confirmation before next trade |

### 4.3 Market Failures

#### Settlement Ambiguity
**Scenario:** Market resolves in unexpected way due to ambiguous criteria.

| Example | Mitigation |
|---------|------------|
| "Will X happen by end of 2025?" - timezone ambiguity | Read resolution criteria carefully; avoid ambiguous markets |
| UMA oracle dispute | Monitor dispute status; avoid markets with active disputes |

#### Liquidity Disappears
**Scenario:** Can't exit a position because no buyers.

| Mitigation |
|------------|
| Only trade markets with consistent volume |
| Implement minimum liquidity threshold |
| Accept that some positions may be stuck until resolution |

### 4.4 Strategy Failures

#### Arbitrage Opportunity Was Mirage
**Scenario:** Spread looked profitable but wasn't after execution.

| Cause | Mitigation |
|-------|------------|
| Stale price data | Use WebSocket, not polling |
| Didn't account for all fees | Build comprehensive fee model |
| Spread closed while analyzing | Implement fast path for execution |

#### Consistent Losses
**Scenario:** Strategy loses money over sustained period.

| Detection | Response |
|-----------|----------|
| Track rolling 7-day P&L | Halt trading if down >10% |
| Compare actual vs expected | Investigate if actual << expected |
| Daily review of all trades | Manual sanity check |

---

## 5. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              TRADING BOT SYSTEM                              │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐  │
│  │    DATA     │    │  STRATEGY   │    │  EXECUTION  │    │    RISK     │  │
│  │   LAYER     │───▶│   LAYER     │───▶│   LAYER     │◀──▶│  MANAGER    │  │
│  └─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘  │
│         │                 │                   │                  │          │
│         ▼                 ▼                   ▼                  ▼          │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                         PERSISTENCE LAYER                            │   │
│  │                    (Database + State Management)                     │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│         │                                                       │          │
│         ▼                                                       ▼          │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                        OBSERVABILITY LAYER                           │   │
│  │                   (Logging, Metrics, Alerting)                       │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
                                      ▼
                    ┌─────────────────────────────────────┐
                    │          EXTERNAL SERVICES          │
                    ├─────────────────────────────────────┤
                    │  • Polymarket API (CLOB + Gamma)    │
                    │  • Price Feeds (Binance, etc.)      │
                    │  • Polygon RPC (blockchain)         │
                    │  • Telegram Bot API (alerts)        │
                    └─────────────────────────────────────┘
```

### 5.1 Design Principles

1. **Discover Before Validating** - Find the best opportunity, not just the obvious one
2. **Validate Before Building** - Prove opportunities exist before infrastructure
3. **Fail-Safe Defaults** - When in doubt, don't trade
4. **Explicit Over Clever** - Readable code beats optimized code (at our scale)
5. **Paper Trading is Primary Validation** - Backtesting is secondary
6. **Small Losses Over Missed Gains** - Risk management trumps profit maximization
7. **Adapt to the Meta** - The game changes; stay curious about what's actually working

---

## 6. Component Breakdown

### 6.1 Data Layer
**Responsibility:** Collect, normalize, and distribute market data

```
data/
├── collectors/
│   ├── polymarket.py      # WebSocket + REST for Polymarket CLOB
│   ├── gamma.py           # Market metadata from Gamma API
│   └── price_feeds.py     # External price data (BTC, ETH from exchanges)
├── models/
│   ├── market.py          # Market data structures
│   ├── order_book.py      # Order book representations with depth
│   └── position.py        # Position tracking
├── store/
│   ├── database.py        # SQLite/PostgreSQL interface
│   └── cache.py           # In-memory cache for hot data
└── publisher.py           # Internal event bus for data distribution
```

**Latency Considerations:**
- WebSocket preferred over polling (real-time vs 1-second delay)
- In-memory cache for hot data (avoid DB round-trips in critical path)
- Measure and log data freshness (reject stale data >5 seconds)

### 6.2 Strategy Layer
**Responsibility:** Analyze data, detect opportunities, generate trade signals

```
strategy/
├── base.py                    # Abstract base class for all strategies
├── arbitrage/
│   ├── single_condition.py    # YES + NO pricing analysis
│   ├── negrisk.py             # Multi-condition rebalancing
│   └── opportunity_logger.py  # Phase 0: Log opportunities without trading
├── filters/
│   ├── liquidity.py           # Minimum depth requirements
│   ├── market_quality.py      # Avoid ambiguous/disputed markets
│   └── time_to_resolution.py  # Avoid long-dated markets
├── signals.py                 # Trade signal data structures
└── portfolio.py               # Portfolio-level coordination
```

**Key change from v0.1:** Added `opportunity_logger.py` for Phase 0 validation.

### 6.3 Execution Layer
**Responsibility:** Turn signals into orders, manage order lifecycle, handle failures

```
execution/
├── executor.py            # Main execution engine
├── order_manager.py       # Order state machine
├── leg_manager.py         # Multi-leg order coordination (NEW)
├── unwinder.py            # Position unwinding for failed legs (NEW)
├── polymarket/
│   ├── client.py          # Polymarket API client
│   ├── signer.py          # EIP-712 order signing
│   └── gas.py             # Gas estimation and management
├── paper_trading.py       # Simulated execution for testing
└── types.py               # Order and execution types
```

**Critical Addition: Leg Manager**

```python
class LegManager:
    """Coordinates multi-leg orders with failure handling"""

    async def execute_arbitrage(
        self,
        leg_a: Order,
        leg_b: Order,
        timeout_ms: int = 3000
    ) -> ArbitrageResult:
        """
        Execute two-legged arbitrage with failure handling.

        Failure modes handled:
        1. Leg A fails → No action needed
        2. Leg A succeeds, Leg B fails → Trigger unwinder
        3. Leg A partial, Leg B fails → Trigger unwinder for partial
        4. Both succeed → Record arbitrage position
        """
        ...

    async def get_leg_out_probability(
        self,
        market_id: str,
        size: float
    ) -> float:
        """
        Estimate probability of leg-out based on:
        - Current order book depth
        - Historical fill rates
        - Network conditions
        """
        ...


class Unwinder:
    """Emergency position exit for failed multi-leg trades"""

    async def unwind_position(
        self,
        position: Position,
        strategy: Literal["market", "limit", "wait"]
    ) -> UnwindResult:
        """
        Exit an unwanted position from failed arbitrage.

        Strategies:
        - market: Immediate exit at any price (accept loss)
        - limit: Try to exit at break-even for N seconds, then market
        - wait: Hold and monitor (risky, only for small positions)
        """
        ...
```

### 6.4 Risk Manager
**Responsibility:** Enforce limits, prevent catastrophic losses, manage correlations

```
risk/
├── manager.py             # Central risk management
├── limits.py              # Position and loss limits
├── circuit_breaker.py     # Emergency shutdown logic
├── correlation.py         # Related market detection (NEW)
├── liquidity.py           # Liquidity risk assessment (NEW)
├── capital_lockup.py      # Unresolved market tracking (NEW)
└── validators.py          # Pre-trade validation
```

**Enhanced Risk Rules:**

```python
class RiskManager:
    """Central risk control - has VETO power over all trades"""

    def __init__(self, config: RiskConfig):
        # Position limits
        self.max_position_pct = 0.10           # 10% max per market
        self.max_single_trade_pct = 0.05       # 5% max per trade

        # Loss limits
        self.max_daily_loss_pct = 0.05         # 5% daily loss triggers halt
        self.max_single_loss = 50.0            # $50 max loss per position

        # NEW: Correlation limits
        self.max_correlated_exposure_pct = 0.20  # 20% in related markets

        # NEW: Liquidity requirements
        self.min_order_book_depth = 500.0      # $500 minimum depth
        self.min_daily_volume = 1000.0         # $1000 minimum daily volume

        # NEW: Capital lockup limits
        self.max_unresolved_capital_pct = 0.50  # 50% max in unresolved markets
        self.max_time_to_resolution_days = 30   # Avoid markets >30 days out

        # Circuit breaker
        self.circuit_breaker_enabled = True

    async def validate_order(self, order: Order) -> RiskDecision:
        """
        Returns APPROVE, REJECT, or REDUCE with detailed reason.

        Checks (in order):
        1. Circuit breaker not triggered
        2. Position size within limits
        3. Correlation exposure acceptable
        4. Liquidity sufficient
        5. Capital lockup acceptable
        6. Market quality acceptable
        """
        ...

    async def check_correlation(
        self,
        market_id: str,
        existing_positions: list[Position]
    ) -> CorrelationResult:
        """
        Detect if new position is correlated with existing positions.

        Examples of correlation:
        - "Trump wins" and "Republican wins"
        - "BTC > $100K" and "BTC > $95K"
        - Same event on different timeframes
        """
        ...

    async def assess_liquidity_risk(
        self,
        market_id: str,
        position_size: float
    ) -> LiquidityRisk:
        """
        Estimate difficulty of exiting position.

        Returns: LOW, MEDIUM, HIGH, UNACCEPTABLE
        """
        ...
```

**Risk Rules Summary:**

| Rule | Limit | Rationale |
|------|-------|-----------|
| Max position per market | 10% of capital | Diversification |
| Max single trade | 5% of capital | Limit per-trade impact |
| Max daily loss | 5% of capital | Circuit breaker trigger |
| Max single loss | $50 | Hard stop on any position |
| Max correlated exposure | 20% of capital | Avoid hidden concentration |
| Min order book depth | $500 | Ensure exit liquidity |
| Min daily volume | $1,000 | Avoid dead markets |
| Max unresolved capital | 50% | Keep capital available |
| Max time to resolution | 30 days | Avoid capital lockup |

### 6.5 Persistence Layer
**Responsibility:** Store state, enable recovery, provide audit trail

```
persistence/
├── database.py            # Database connection and migrations
├── models.py              # SQLAlchemy/ORM models
├── migrations/            # Database schema migrations
└── backup.py              # State backup and recovery
```

**What We Store:**
- All trades (with full audit trail)
- All opportunities seen (even untaken - for analysis)
- Position snapshots (every 5 minutes)
- P&L history (daily rollups)
- Market data (for analysis, not backtesting)
- System events (for debugging)
- Leg-out incidents (for failure analysis)

### 6.6 Observability Layer
**Responsibility:** Logging, metrics, alerting

```
observability/
├── logging.py             # Structured logging setup
├── metrics.py             # Performance metrics collection
├── alerts.py              # Alert rules and notifications
├── telegram.py            # Telegram bot for alerts
└── reports.py             # Daily/weekly summary reports
```

**Key Metrics:**

| Metric | Purpose |
|--------|---------|
| Opportunities seen vs taken | Validate strategy is finding opportunities |
| Opportunities taken vs profitable | Track actual edge |
| Leg-out rate | Monitor execution quality |
| Average latency (signal → execution) | Identify bottlenecks |
| P&L by strategy | Understand what's working |
| Fill rate | Monitor execution quality |

**Alerts:**

| Alert | Trigger | Severity |
|-------|---------|----------|
| Circuit breaker triggered | Daily loss >5% | Critical |
| Leg-out occurred | Any failed arbitrage leg | High |
| Execution failure | API error, timeout | High |
| Unusual opportunity rate | >2σ from mean | Medium |
| Data stale | No updates >30 seconds | Medium |
| Low capital utilization | <10% deployed for >1 hour | Low |

---

## 7. Data Flow

### 7.1 Normal Trading Flow

```
1. DATA COLLECTION
   Polymarket WebSocket → Market Update Event
   └─ Latency target: <100ms from exchange

2. DATA VALIDATION
   Check data freshness, reject if stale >5s

3. STRATEGY ANALYSIS
   Strategy.analyze(market_data) → Signal (or None)
   └─ Latency target: <50ms

4. RISK VALIDATION
   RiskManager.validate_order(signal) → APPROVE/REJECT/REDUCE
   └─ Check all limits, correlations, liquidity

5. MULTI-LEG COORDINATION (for arbitrage)
   LegManager.execute_arbitrage(leg_a, leg_b)
   └─ With timeout and failure handling

6. EXECUTION
   Executor.submit_order(order) → OrderResult
   └─ Latency target: <200ms to submission

7. FAILURE HANDLING (if needed)
   Unwinder.unwind_position(position) → Close unwanted exposure

8. POSITION UPDATE
   Update positions, calculate P&L

9. PERSISTENCE
   Save trade, opportunity, and any failures

10. METRICS
    Record all timing, outcomes, and anomalies
```

### 7.2 Arbitrage Execution Flow (Detailed)

```
┌─────────────────────────────────────────────────────────────────┐
│                    ARBITRAGE EXECUTION                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. Detect opportunity: YES=$0.48, NO=$0.49, Total=$0.97       │
│     └─ Spread = 3%, exceeds minimum 2.5%                       │
│                                                                 │
│  2. Check order book depth for BOTH sides                       │
│     └─ YES depth: $800 ✓                                       │
│     └─ NO depth: $600 ✓                                        │
│     └─ We can deploy: min($800, $600) = $600                   │
│                                                                 │
│  3. Size position (respecting risk limits)                      │
│     └─ Max 5% of $1000 capital = $50 per side                  │
│     └─ Total deployment: $100                                   │
│                                                                 │
│  4. Pre-build both orders (reduce latency)                      │
│     └─ Sign orders, prepare payloads                           │
│                                                                 │
│  5. Submit orders with 3-second timeout                         │
│     ┌─────────────────┬─────────────────┐                      │
│     │    Leg A (YES)  │    Leg B (NO)   │                      │
│     ├─────────────────┼─────────────────┤                      │
│     │ Submit          │ Submit          │ (near-simultaneous)  │
│     │ Wait for fill   │ Wait for fill   │                      │
│     └─────────────────┴─────────────────┘                      │
│                                                                 │
│  6. Handle outcomes:                                            │
│     ├─ Both filled → Record arbitrage, expected +$3            │
│     ├─ Both failed → No action, log opportunity missed         │
│     ├─ A filled, B failed → TRIGGER UNWINDER                   │
│     │   └─ Attempt market exit on A                            │
│     │   └─ Accept ~$2.50 loss (5% of position)                 │
│     │   └─ Log incident for analysis                           │
│     └─ Partial fills → Unwind partial, log                     │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## 8. Technology Stack

### 8.1 Core Dependencies

| Component | Technology | Rationale |
|-----------|------------|-----------|
| Language | Python 3.11+ | Ecosystem, collaboration |
| Async Framework | asyncio + aiohttp | Non-blocking I/O for WebSockets |
| Database | SQLite (dev) → PostgreSQL (prod) | Simple start, scale later |
| ORM | SQLAlchemy 2.0 | Type-safe, async support |
| API Client | httpx | Modern async HTTP |
| WebSocket | websockets | Reliable WS library |
| Data Validation | Pydantic v2 | Type safety, serialization |
| Configuration | python-dotenv + pydantic-settings | 12-factor app config |
| Testing | pytest + pytest-asyncio | Standard Python testing |
| Logging | structlog | Structured JSON logging |

### 8.2 Platform-Specific

| Component | Technology | Rationale |
|-----------|------------|-----------|
| Polymarket CLOB | py-clob-client | Official Polymarket library |
| Polymarket Signing | eth-account | EIP-712 signing |
| Blockchain | web3.py | Polygon interaction |
| Telegram Alerts | python-telegram-bot | Reliable, well-maintained |

### 8.3 Infrastructure

| Component | Technology | Rationale |
|-----------|------------|-----------|
| Cloud Provider | DigitalOcean or Railway | Simple, affordable |
| Containerization | Docker | Reproducible environments |
| CI/CD | GitHub Actions | Free for private repos |
| Secrets | GitHub Secrets + .env | Secure credential management |

---

## 9. Testing Strategy

### 9.1 Validation Hierarchy

```
                    /\
                   /  \
                  / Live \        ← Last: Real money, small size
                 /────────\
                /  Paper    \     ← Primary: Real data, simulated money
               /─────────────\
              / Opportunity    \  ← First: Log-only, validate assumptions
             /   Logging        \
            /____________________\
```

**Paper trading is primary validation, not backtesting.**

### 9.2 Why Backtesting is Deceptive for Arbitrage

| Backtesting Assumption | Reality |
|------------------------|---------|
| "I would have gotten that price" | Someone else took it |
| "Order book had depth" | Historical data doesn't capture depth |
| "My order wouldn't move the market" | It would |
| "Execution would be instant" | Latency exists |

**We will use backtesting only to:**
- Validate data pipeline correctness
- Estimate opportunity frequency (with pessimistic assumptions)
- NOT to estimate profitability

### 9.3 Paper Trading Requirements

Before any real money:
- [ ] Paper trade for minimum 14 days
- [ ] Track: opportunities seen, taken, simulated P&L
- [ ] Compare simulated fills to what real fills would have been
- [ ] Manually review every trade decision
- [ ] Leg-out simulation: randomly fail 10% of second legs

### 9.4 Before Real Money Checklist

- [ ] Phase 0 validation passed (opportunities exist)
- [ ] Paper traded for 14+ days
- [ ] Simulated P&L is positive
- [ ] Leg-out rate is acceptable (<15%)
- [ ] Risk limits tested (artificially trigger circuit breaker)
- [ ] Unwinder tested (artificially create leg-out)
- [ ] Manual review of all paper trades completed
- [ ] Start with $100, not full capital

---

## 10. Phased Implementation Plan

### Phase 0: Validation + Opportunity Discovery (Target: Week 1-3) ⭐ MOST IMPORTANT
**Goal:** Two parallel tracks:
1. Validate whether traditional arbitrage works at our scale
2. Actively hunt for non-obvious opportunities

#### Track A: Traditional Arbitrage Validation
**Deliverables:**
- [ ] Simple script to connect to Polymarket WebSocket
- [ ] Log all markets where YES + NO deviates from $1.00
- [ ] Log all NegRisk markets where sum deviates from $1.00
- [ ] Record: timestamp, spread size, order book depth, duration
- [ ] Build fee model spreadsheet with real data

**Success Criteria:**
- ≥10 opportunities per day with >2.5% net spread
- Average opportunity persists ≥5 seconds
- Order book depth supports ≥$100 per opportunity
- Expected value per trade > $2 after all costs

#### Track B: Opportunity Hunting (Run in Parallel)
**Deliverables:**
- [ ] Identify bot-like trading patterns (frequency, timing, size clustering)
- [ ] Catalog markets with low bot activity - analyze why
- [ ] Track new market launches - measure initial inefficiency windows
- [ ] Monitor price movements around news events - look for patterns
- [ ] Analyze which market categories have widest spreads
- [ ] Document any anomalies or unexpected patterns
- [ ] Interview/research what successful traders say they're doing

**Questions to Answer:**
- Where are bots NOT competing? Is there alpha there?
- What triggers large, fast price movements?
- Do certain times of day have more opportunity?
- Are there market types that are systematically mispriced?
- Can we detect and anticipate bot behavior?

**Output:** Opportunity Report documenting:
1. Traditional arbitrage viability assessment
2. List of potential non-obvious opportunities discovered
3. Hypotheses to test in subsequent phases
4. Recommended strategy direction based on findings

#### Decision Point
After Phase 0, we choose ONE of:
- **Proceed with traditional arbitrage** (if validation passed)
- **Pivot to discovered opportunity** (if we found something better)
- **Kill project** (if neither path is viable)

The goal is to find the *best* opportunity, not just validate the *obvious* one.

### Phase 1: Foundation (Target: Week 3-4)
**Goal:** Working data pipeline + paper trading infrastructure

**Only proceed if Phase 0 passed.**

- [ ] Project setup (GitHub repo, CI/CD, dev environment)
- [ ] Data layer: Polymarket WebSocket connection
- [ ] Data layer: Market data models and storage
- [ ] Execution layer: Paper trading executor
- [ ] Observability: Structured logging
- [ ] **Milestone:** Can receive live market data and simulate trades

### Phase 2: Core Arbitrage (Target: Week 5-7)
**Goal:** Working arbitrage detection with paper trading

- [ ] Strategy: Single-condition arbitrage detection
- [ ] Strategy: NegRisk market analysis
- [ ] Execution: Leg manager with failure handling
- [ ] Execution: Unwinder for failed legs
- [ ] Risk manager: All limits implemented
- [ ] **Milestone:** Paper trading arbitrage strategies

### Phase 3: Production Hardening (Target: Week 8-10)
**Goal:** Ready for real money

- [ ] Execution: Real Polymarket integration
- [ ] Risk manager: Circuit breaker fully tested
- [ ] Observability: Telegram alerting
- [ ] 14-day paper trading period
- [ ] Manual review of all paper trades
- [ ] **Milestone:** Go live with $100 test capital

### Phase 4: Scaling (Target: Week 11+)
**Goal:** Scale if profitable

- [ ] Increase capital gradually ($100 → $500 → $1000 → $5000)
- [ ] Each increase only after 7 profitable days at current level
- [ ] Add more sophisticated strategies only after base is profitable
- [ ] Consider Kalshi integration only after Polymarket is proven

### Phase 5: Information Edge (Target: TBD)
**Goal:** Add specific, testable information advantages

**This phase is DEFERRED until arbitrage is proven profitable.**

**If pursued, must be specific and testable:**

| Bad (Vague) | Good (Specific) |
|-------------|-----------------|
| "Beat the market with AI" | "Detect when sports injury news isn't priced in within 5 minutes" |
| "Better probability models" | "Track Nate Silver's predictions vs market, bet when he diverges >5%" |
| "News sentiment analysis" | "Monitor SEC EDGAR for earnings surprises, bet on reaction speed" |

**Requirements before Phase 5:**
- Arbitrage strategies are net profitable for 30+ days
- Have specific hypothesis about what edge we have
- Can articulate why we'd know something the market doesn't
- Have data to test the hypothesis before deployment

---

## 11. Decisions Made

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Alerting | Telegram | Instant mobile notifications |
| Repository | Private | Keep strategies private initially |
| Platform Scope | Polymarket only (initially) | Reduce complexity, prove viability first |
| Initial Capital | $100 → $500 → $1K+ | Gradual scaling based on results |
| Primary Validation | Paper trading (not backtesting) | More realistic for arbitrage |
| Phase 5 (AI) | Deferred | Must prove base strategy first |

**Change from v0.1:** Dropped Kalshi initially. Will reconsider only after Polymarket is proven.

---

## 12. Risk Acknowledgments

We explicitly acknowledge:

1. **This might not work.** Arbitrage opportunities may not exist at our capital/speed level. Phase 0 will tell us.

2. **We're competing against professionals.** We don't have their speed or capital. Our edge (if any) is in complexity, niche markets, and patience.

3. **Leg-out risk is real.** Some trades will fail partway through. We've designed for this but it will still cost money.

4. **Markets change.** An edge that exists today may disappear tomorrow as competition increases.

5. **We might lose money.** Even with good risk management, losing capital is possible. We're starting small for this reason.

---

## 13. Next Steps

1. **Review this revised architecture** - Any remaining concerns?
2. **Start Phase 0** - Build opportunity logging script
3. **Run validation for 7-14 days** - Collect real data
4. **Make go/no-go decision** - Based on data, not hope
5. **If go: proceed to Phase 1** - Build infrastructure

---

*This document is a living artifact. Version 0.3 adds opportunity discovery framework and "game the gamers" hypotheses to test.*
