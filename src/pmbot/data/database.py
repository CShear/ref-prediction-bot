"""SQLite database layer for the hybrid trading system."""

import aiosqlite
from pathlib import Path

import structlog

from pmbot.config import settings

logger = structlog.get_logger()

SCHEMA = """
CREATE TABLE IF NOT EXISTS whale_wallets (
    wallet_address TEXT NOT NULL,
    username TEXT,
    rank INTEGER,
    category TEXT NOT NULL,
    time_period TEXT NOT NULL,
    total_pnl REAL,
    volume REAL,
    last_updated TIMESTAMP,
    PRIMARY KEY (wallet_address, category, time_period)
);

CREATE TABLE IF NOT EXISTS whale_trades (
    trade_id TEXT PRIMARY KEY,
    wallet_address TEXT NOT NULL,
    market_id TEXT NOT NULL,
    market_question TEXT,
    market_slug TEXT,
    token_id TEXT,
    side TEXT NOT NULL,
    outcome TEXT NOT NULL,
    size REAL,
    price REAL,
    timestamp TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market_id TEXT NOT NULL,
    market_question TEXT,
    estimated_probability REAL,
    market_price REAL,
    divergence REAL,
    divergence_pct REAL,
    reasoning TEXT,
    confidence REAL,
    individual_estimates TEXT,
    timestamp TIMESTAMP
);

CREATE TABLE IF NOT EXISTS trading_signals (
    signal_id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    market_question TEXT,
    market_slug TEXT,
    current_price REAL,
    recommended_side TEXT,
    ai_probability REAL,
    ai_reasoning TEXT,
    ai_confidence REAL,
    whale_consensus_pct REAL,
    whale_count INTEGER,
    whale_wallets TEXT,
    confidence_score REAL,
    suggested_position_size REAL,
    expected_edge REAL,
    status TEXT DEFAULT 'pending',
    created_at TIMESTAMP,
    expires_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS executed_trades (
    trade_id TEXT PRIMARY KEY,
    signal_id TEXT,
    market_id TEXT NOT NULL,
    market_question TEXT,
    side TEXT NOT NULL,
    size REAL,
    limit_price REAL,
    executed_price REAL,
    status TEXT,
    order_id TEXT,
    paper_trade BOOLEAN,
    executed_at TIMESTAMP,
    filled_at TIMESTAMP,
    resolved_at TIMESTAMP,
    outcome TEXT,
    pnl REAL,
    FOREIGN KEY (signal_id) REFERENCES trading_signals(signal_id)
);

CREATE TABLE IF NOT EXISTS daily_reports (
    date TEXT PRIMARY KEY,
    signals_generated INTEGER,
    signals_approved INTEGER,
    signals_skipped INTEGER,
    trades_executed INTEGER,
    total_pnl REAL,
    total_volume REAL,
    win_rate REAL,
    current_bankroll REAL,
    brier_score REAL,
    open_positions INTEGER
);

CREATE INDEX IF NOT EXISTS idx_whale_trades_market
    ON whale_trades(market_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_whale_trades_wallet
    ON whale_trades(wallet_address, timestamp);
CREATE INDEX IF NOT EXISTS idx_whale_trades_timestamp
    ON whale_trades(timestamp);
CREATE INDEX IF NOT EXISTS idx_ai_predictions_market
    ON ai_predictions(market_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_trading_signals_status
    ON trading_signals(status, created_at);
CREATE INDEX IF NOT EXISTS idx_executed_trades_status
    ON executed_trades(status, executed_at);
"""


def _db_path() -> str:
    return settings.database_path


async def init_database() -> None:
    """Create all tables if they don't exist."""
    path = Path(_db_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(_db_path()) as db:
        await db.executescript(SCHEMA)

        # Migrations — safe ALTER TABLE (no-op if columns already exist)
        for table, col, coltype in [
            ("ai_predictions", "outcome_price", "REAL"),
            ("ai_predictions", "game_start_time", "TEXT"),
            ("executed_trades", "midpoint_price", "REAL"),
            ("executed_trades", "spread_width", "REAL"),
            ("trading_signals", "token_id", "TEXT"),
        ]:
            try:
                await db.execute(
                    f"ALTER TABLE {table} ADD COLUMN {col} {coltype}"
                )
            except Exception:
                pass  # Column already exists

        await db.commit()
    logger.info("database_initialized", path=_db_path())


async def get_db() -> aiosqlite.Connection:
    """Get a database connection."""
    db = await aiosqlite.connect(_db_path())
    db.row_factory = aiosqlite.Row
    return db


# ---------------------------------------------------------------------------
# Whale wallets
# ---------------------------------------------------------------------------

async def upsert_whale_wallet(
    wallet_address: str,
    username: str | None,
    rank: int,
    category: str,
    time_period: str,
    total_pnl: float,
    volume: float,
    last_updated: str,
) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """INSERT INTO whale_wallets
               (wallet_address, username, rank, category, time_period, total_pnl, volume, last_updated)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(wallet_address, category, time_period) DO UPDATE SET
                 username=excluded.username,
                 rank=excluded.rank,
                 total_pnl=excluded.total_pnl,
                 volume=excluded.volume,
                 last_updated=excluded.last_updated
            """,
            (wallet_address, username, rank, category, time_period, total_pnl, volume, last_updated),
        )
        await db.commit()


async def get_all_watched_wallets() -> list[str]:
    """Return deduplicated list of all tracked wallet addresses."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT DISTINCT wallet_address FROM whale_wallets ORDER BY total_pnl DESC"
        )
        rows = await cursor.fetchall()
        return [r["wallet_address"] for r in rows]


# ---------------------------------------------------------------------------
# Whale trades
# ---------------------------------------------------------------------------

async def insert_whale_trade(
    trade_id: str,
    wallet_address: str,
    market_id: str,
    market_question: str,
    side: str,
    outcome: str,
    size: float,
    price: float,
    timestamp: str,
    market_slug: str = "",
    token_id: str = "",
) -> bool:
    """Insert a whale trade. Returns True if new, False if duplicate."""
    async with aiosqlite.connect(_db_path()) as db:
        try:
            await db.execute(
                """INSERT INTO whale_trades
                   (trade_id, wallet_address, market_id, market_question, market_slug,
                    token_id, side, outcome, size, price, timestamp)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (trade_id, wallet_address, market_id, market_question, market_slug,
                 token_id, side, outcome, size, price, timestamp),
            )
            await db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False


async def get_recent_whale_trades(hours_back: int = 24) -> list[dict]:
    """Get all whale trades within the lookback window."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT * FROM whale_trades
               WHERE timestamp >= datetime('now', ?)
               ORDER BY timestamp DESC""",
            (f"-{hours_back} hours",),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_whale_trades_for_market(market_id: str, hours_back: int = 24) -> list[dict]:
    """Get whale trades for a specific market."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT * FROM whale_trades
               WHERE market_id = ? AND timestamp >= datetime('now', ?)
               ORDER BY timestamp DESC""",
            (market_id, f"-{hours_back} hours"),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_whale_entry_summary(market_id: str) -> list[dict]:
    """Get the latest trade per whale for a market, with username.

    Returns list of dicts: {username, side, outcome, price, timestamp, trade_count}
    sorted by timestamp descending (most recent first).
    """
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """WITH latest AS (
                SELECT wallet_address, side, outcome, price, timestamp,
                       ROW_NUMBER() OVER (
                           PARTITION BY wallet_address ORDER BY timestamp DESC
                       ) as rn
                FROM whale_trades WHERE market_id = ?
            ),
            counts AS (
                SELECT wallet_address, COUNT(*) as trade_count
                FROM whale_trades WHERE market_id = ?
                GROUP BY wallet_address
            ),
            names AS (
                SELECT wallet_address,
                       MAX(username) as username
                FROM whale_wallets
                GROUP BY wallet_address
            )
            SELECT l.wallet_address,
                   COALESCE(n.username, SUBSTR(l.wallet_address, 1, 10)) as username,
                   l.side, l.outcome, l.price, l.timestamp,
                   c.trade_count
            FROM latest l
            LEFT JOIN names n ON l.wallet_address = n.wallet_address
            LEFT JOIN counts c ON l.wallet_address = c.wallet_address
            WHERE l.rn = 1
            ORDER BY l.timestamp DESC""",
            (market_id, market_id),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# AI predictions
# ---------------------------------------------------------------------------

async def insert_ai_prediction(
    market_id: str,
    market_question: str,
    estimated_probability: float,
    market_price: float,
    divergence: float,
    divergence_pct: float,
    reasoning: str,
    confidence: float,
    individual_estimates: str,
    timestamp: str,
) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """INSERT INTO ai_predictions
               (market_id, market_question, estimated_probability, market_price,
                divergence, divergence_pct, reasoning, confidence, individual_estimates, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (market_id, market_question, estimated_probability, market_price,
             divergence, divergence_pct, reasoning, confidence, individual_estimates, timestamp),
        )
        await db.commit()


async def get_unresolved_prediction_markets() -> list[dict]:
    """Return distinct market_id + market_slug pairs for unresolved AI predictions."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT DISTINCT ap.market_id,
                   COALESCE(
                       (SELECT ts.market_slug FROM trading_signals ts
                        WHERE ts.market_id = ap.market_id AND ts.market_slug != '' LIMIT 1),
                       (SELECT wt.market_slug FROM whale_trades wt
                        WHERE wt.market_id = ap.market_id AND wt.market_slug != '' LIMIT 1),
                       ''
                   ) as market_slug
               FROM ai_predictions ap
               WHERE ap.outcome_price IS NULL"""
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def resolve_prediction_outcomes(market_id: str, outcome_price: float) -> int:
    """Set outcome_price on all predictions for a resolved market. Returns rows updated."""
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            """UPDATE ai_predictions SET outcome_price = ?
               WHERE market_id = ? AND outcome_price IS NULL""",
            (outcome_price, market_id),
        )
        await db.commit()
        return cursor.rowcount


async def update_prediction_game_start(market_id: str, game_start_time: str) -> None:
    """Set game_start_time on the most recent prediction for a market."""
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """UPDATE ai_predictions SET game_start_time = ?
               WHERE id = (
                   SELECT id FROM ai_predictions
                   WHERE market_id = ? ORDER BY timestamp DESC LIMIT 1
               )""",
            (game_start_time, market_id),
        )
        await db.commit()


# ---------------------------------------------------------------------------
# Trading signals
# ---------------------------------------------------------------------------

async def insert_trading_signal(
    signal_id: str,
    market_id: str,
    market_question: str,
    market_slug: str,
    current_price: float,
    recommended_side: str,
    ai_probability: float,
    ai_reasoning: str,
    ai_confidence: float,
    whale_consensus_pct: float,
    whale_count: int,
    whale_wallets: str,
    confidence_score: float,
    suggested_position_size: float,
    expected_edge: float,
    status: str,
    created_at: str,
    expires_at: str,
    token_id: str = "",
) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """INSERT INTO trading_signals
               (signal_id, market_id, market_question, market_slug, current_price,
                recommended_side, ai_probability, ai_reasoning, ai_confidence,
                whale_consensus_pct, whale_count, whale_wallets,
                confidence_score, suggested_position_size, expected_edge,
                status, created_at, expires_at, token_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (signal_id, market_id, market_question, market_slug, current_price,
             recommended_side, ai_probability, ai_reasoning, ai_confidence,
             whale_consensus_pct, whale_count, whale_wallets,
             confidence_score, suggested_position_size, expected_edge,
             status, created_at, expires_at, token_id),
        )
        await db.commit()


async def update_signal_status(signal_id: str, status: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "UPDATE trading_signals SET status = ? WHERE signal_id = ?",
            (status, signal_id),
        )
        await db.commit()


async def get_signal(signal_id: str) -> dict | None:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM trading_signals WHERE signal_id = ?", (signal_id,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None


# ---------------------------------------------------------------------------
# Executed trades
# ---------------------------------------------------------------------------

async def insert_executed_trade(
    trade_id: str,
    signal_id: str,
    market_id: str,
    market_question: str,
    side: str,
    size: float,
    limit_price: float,
    executed_price: float | None,
    status: str,
    order_id: str | None,
    paper_trade: bool,
    executed_at: str,
    filled_at: str | None = None,
    midpoint_price: float | None = None,
    spread_width: float | None = None,
) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """INSERT INTO executed_trades
               (trade_id, signal_id, market_id, market_question, side, size,
                limit_price, executed_price, status, order_id, paper_trade, executed_at,
                filled_at, midpoint_price, spread_width)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (trade_id, signal_id, market_id, market_question, side, size,
             limit_price, executed_price, status, order_id, paper_trade, executed_at,
             filled_at, midpoint_price, spread_width),
        )
        await db.commit()


async def has_open_trade_for_market(market_id: str) -> bool:
    """Check if a market already has an open (unresolved) trade."""
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "SELECT 1 FROM executed_trades WHERE market_id = ? AND outcome IS NULL LIMIT 1",
            (market_id,),
        )
        return await cursor.fetchone() is not None


async def has_any_trade_for_market(market_id: str, paper: bool | None = None) -> bool:
    """Check if a market has any executed trade (open or resolved).

    Used to prevent duplicate trades — once we've traded a market,
    don't trade it again regardless of outcome.
    """
    async with aiosqlite.connect(_db_path()) as db:
        query = "SELECT 1 FROM executed_trades WHERE market_id = ?"
        params: list = [market_id]
        if paper is not None:
            query += " AND paper_trade = ?"
            params.append(paper)
        query += " LIMIT 1"
        cursor = await db.execute(query, params)
        return await cursor.fetchone() is not None


async def get_open_trades(paper: bool | None = None) -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        query = "SELECT * FROM executed_trades WHERE (status IN ('pending', 'filled') AND outcome = 'open') OR outcome IS NULL"
        params = ()
        if paper is not None:
            query += " AND paper_trade = ?"
            params = (paper,)
        cursor = await db.execute(query, params)
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_trades_summary() -> dict:
    """Get summary stats for reporting."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT
                 COUNT(*) as total_trades,
                 SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as wins,
                 SUM(CASE WHEN pnl < 0 THEN 1 ELSE 0 END) as losses,
                 SUM(COALESCE(pnl, 0)) as total_pnl,
                 SUM(size) as total_volume
               FROM executed_trades
               WHERE executed_at >= date('now')"""
        )
        row = await cursor.fetchone()
        return dict(row) if row else {}


async def get_full_stats(paper: bool | None = None) -> dict:
    """Get comprehensive stats for daily reporting."""
    async with aiosqlite.connect(_db_path()) as conn:
        conn.row_factory = aiosqlite.Row
        where = ""
        params: list = []
        if paper is not None:
            where = " WHERE paper_trade = ?"
            params = [paper]

        # Overall stats
        cursor = await conn.execute(
            f"""SELECT
                 COUNT(*) as total_trades,
                 SUM(CASE WHEN outcome = 'won' THEN 1 ELSE 0 END) as wins,
                 SUM(CASE WHEN outcome = 'lost' THEN 1 ELSE 0 END) as losses,
                 SUM(CASE WHEN outcome IS NOT NULL AND outcome != 'open' THEN 1 ELSE 0 END) as resolved_trades,
                 SUM(COALESCE(pnl, 0)) as total_pnl,
                 SUM(size) as total_volume
               FROM executed_trades{where}""",
            params,
        )
        overall = dict(await cursor.fetchone())

        # Today's stats
        today_where = f"{where} {'AND' if where else 'WHERE'} executed_at >= date('now')"
        cursor = await conn.execute(
            f"""SELECT COUNT(*) as trades_today,
                 SUM(COALESCE(pnl, 0)) as pnl_today
               FROM executed_trades{today_where}""",
            params,
        )
        today = dict(await cursor.fetchone())

        # Open positions
        open_where = f"{where} {'AND' if where else 'WHERE'} (outcome IS NULL OR outcome = 'open')"
        cursor = await conn.execute(
            f"""SELECT COUNT(*) as open_positions,
                 SUM(size) as open_exposure
               FROM executed_trades{open_where}""",
            params,
        )
        open_stats = dict(await cursor.fetchone())

        # Signals today
        cursor = await conn.execute(
            "SELECT COUNT(*) as cnt FROM trading_signals WHERE created_at >= date('now')"
        )
        signals_row = await cursor.fetchone()

        return {
            **overall,
            **today,
            **open_stats,
            "signals_today": signals_row["cnt"] if signals_row else 0,
        }
