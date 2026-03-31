"""Position redeemer — claims winnings from resolved Polymarket markets.

Routes redemption calls through the Gnosis Safe proxy wallet using
execTransaction, since positions (ERC-1155 tokens) are held by the Safe.
"""

import asyncio
from typing import Any

import httpx
import structlog
from eth_account import Account
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

from pmbot.config import settings

logger = structlog.get_logger()

# ── Contract addresses (Polygon mainnet) ──────────────────────────────────────
USDC_ADDRESS = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")
CTF_ADDRESS = Web3.to_checksum_address("0x4D97DCd97eC945f40cF65F87097ACe5EA0476045")
NEG_RISK_ADAPTER = Web3.to_checksum_address("0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296")
ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"

# ── Minimal ABIs ──────────────────────────────────────────────────────────────

SAFE_ABI = [
    {
        "name": "execTransaction",
        "type": "function",
        "inputs": [
            {"name": "to", "type": "address"},
            {"name": "value", "type": "uint256"},
            {"name": "data", "type": "bytes"},
            {"name": "operation", "type": "uint8"},
            {"name": "safeTxGas", "type": "uint256"},
            {"name": "baseGas", "type": "uint256"},
            {"name": "gasPrice", "type": "uint256"},
            {"name": "gasToken", "type": "address"},
            {"name": "refundReceiver", "type": "address"},
            {"name": "signatures", "type": "bytes"},
        ],
        "outputs": [{"name": "success", "type": "bool"}],
    },
    {
        "name": "nonce",
        "type": "function",
        "inputs": [],
        "outputs": [{"name": "", "type": "uint256"}],
    },
    {
        "name": "getTransactionHash",
        "type": "function",
        "inputs": [
            {"name": "to", "type": "address"},
            {"name": "value", "type": "uint256"},
            {"name": "data", "type": "bytes"},
            {"name": "operation", "type": "uint8"},
            {"name": "safeTxGas", "type": "uint256"},
            {"name": "baseGas", "type": "uint256"},
            {"name": "gasPrice", "type": "uint256"},
            {"name": "gasToken", "type": "address"},
            {"name": "refundReceiver", "type": "address"},
            {"name": "nonce", "type": "uint256"},
        ],
        "outputs": [{"name": "", "type": "bytes32"}],
    },
]

CTF_ABI = [
    {
        "name": "redeemPositions",
        "type": "function",
        "inputs": [
            {"name": "collateralToken", "type": "address"},
            {"name": "parentCollectionId", "type": "bytes32"},
            {"name": "conditionId", "type": "bytes32"},
            {"name": "indexSets", "type": "uint256[]"},
        ],
        "outputs": [],
    },
    {
        "name": "balanceOf",
        "type": "function",
        "inputs": [
            {"name": "account", "type": "address"},
            {"name": "id", "type": "uint256"},
        ],
        "outputs": [{"name": "", "type": "uint256"}],
    },
]

# NegRisk Adapter uses a simplified signature: (conditionId, amounts[])
NEG_RISK_REDEEM_ABI = [
    {
        "name": "redeemPositions",
        "type": "function",
        "inputs": [
            {"name": "conditionId", "type": "bytes32"},
            {"name": "amounts", "type": "uint256[]"},
        ],
        "outputs": [],
    },
]


class PositionRedeemer:
    """Redeems resolved Polymarket positions via the Gnosis Safe proxy wallet."""

    def __init__(self):
        self._w3: Web3 | None = None
        self._account = None
        self._safe_contract = None

    def _init_web3(self):
        """Initialize Web3 connection and contracts."""
        if self._w3 is not None:
            return

        if not settings.polygon_private_key:
            raise ValueError("POLYGON_PRIVATE_KEY required for redemption")
        if not settings.polygon_proxy_wallet:
            raise ValueError("POLYGON_PROXY_WALLET required for redemption")

        rpc_url = settings.polygon_rpc_url
        self._w3 = Web3(Web3.HTTPProvider(rpc_url))
        self._w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)

        if not self._w3.is_connected():
            raise ConnectionError(f"Cannot connect to Polygon RPC: {rpc_url}")

        self._account = Account.from_key(settings.polygon_private_key)
        self._safe_address = Web3.to_checksum_address(settings.polygon_proxy_wallet)
        self._safe_contract = self._w3.eth.contract(
            address=self._safe_address, abi=SAFE_ABI
        )

        logger.info(
            "redeemer_initialized",
            eoa=self._account.address,
            safe=self._safe_address,
            rpc=rpc_url[:40],
        )

    async def get_redeemable_positions(self) -> list[dict]:
        """Fetch all redeemable positions from Polymarket Data API."""
        proxy = settings.polygon_proxy_wallet
        if not proxy:
            raise ValueError("POLYGON_PROXY_WALLET required")

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{settings.polymarket_data_api_url}/positions",
                params={"user": proxy.lower(), "sizeThreshold": "0"},
            )
            resp.raise_for_status()
            positions = resp.json()

        redeemable = []
        for p in positions:
            if not p.get("redeemable"):
                continue
            size = float(p.get("size", 0))
            if size <= 0:
                continue
            redeemable.append({
                "title": p.get("title", ""),
                "condition_id": p.get("conditionId", ""),
                "asset": p.get("asset", ""),
                "outcome": p.get("outcome", ""),
                "size": size,
                "current_value": float(p.get("currentValue", 0) or 0),
                "neg_risk": p.get("negativeRisk", False) or p.get("negRisk", False),
                "slug": p.get("slug", "") or p.get("market", {}).get("slug", ""),
                "event_slug": p.get("eventSlug", ""),
                "mergeable": p.get("mergeable", False),
            })

        return redeemable

    async def redeem_position(self, position: dict) -> str | None:
        """Redeem a single resolved position. Returns tx hash or None on failure."""
        await asyncio.to_thread(self._init_web3)

        condition_id = position["condition_id"]
        neg_risk = position["neg_risk"]

        if not condition_id:
            logger.warning("skip_no_condition_id", title=position["title"][:40])
            return None

        condition_bytes = bytes.fromhex(condition_id.replace("0x", ""))

        if neg_risk:
            calldata = self._build_negrisk_calldata(position, condition_bytes)
            target = NEG_RISK_ADAPTER
        else:
            contract = self._w3.eth.contract(address=CTF_ADDRESS, abi=CTF_ABI)
            calldata = contract.encode_abi(
                "redeemPositions",
                args=[USDC_ADDRESS, b"\x00" * 32, condition_bytes, [1, 2]],
            )
            target = CTF_ADDRESS

        tx_hash = await self._exec_safe_transaction(
            target, bytes.fromhex(calldata[2:])
        )
        if tx_hash:
            logger.info(
                "position_redeemed",
                title=position["title"][:40],
                condition_id=condition_id[:16] + "...",
                neg_risk=neg_risk,
                tx_hash=tx_hash,
            )
        return tx_hash

    def _build_negrisk_calldata(self, position: dict, condition_bytes: bytes) -> str:
        """Build calldata for NegRisk Adapter redemption.

        NegRisk uses: redeemPositions(bytes32 conditionId, uint256[] amounts)
        where amounts = [YES_balance, NO_balance]. We look up the on-chain
        balance of the CLOB token to determine how much to redeem.
        """
        asset = position.get("asset", "")
        outcome = position.get("outcome", "").upper()

        # Look up actual on-chain CTF balance for this token
        balance = 0
        if asset:
            ctf = self._w3.eth.contract(address=CTF_ADDRESS, abi=CTF_ABI)
            balance = ctf.functions.balanceOf(self._safe_address, int(asset)).call()

        if balance == 0:
            raise ValueError(f"No CTF balance for token {asset[:20]}...")

        # amounts = [YES_amount, NO_amount]
        if outcome == "YES":
            amounts = [balance, 0]
        else:
            amounts = [0, balance]

        contract = self._w3.eth.contract(
            address=NEG_RISK_ADAPTER, abi=NEG_RISK_REDEEM_ABI
        )
        return contract.encode_abi(
            "redeemPositions",
            args=[condition_bytes, amounts],
        )

    async def _exec_safe_transaction(self, to: str, data: bytes) -> str | None:
        """Execute a transaction through the Gnosis Safe.

        Uses the Safe's own getTransactionHash for correct EIP-712 hashing,
        then signs with the EOA (sole owner of the 1-of-1 Safe).
        """

        def _build_and_send():
            safe = self._safe_contract
            w3 = self._w3
            to_addr = Web3.to_checksum_address(to)

            # Get Safe nonce
            nonce = safe.functions.nonce().call()

            # Use the Safe contract's own getTransactionHash — guaranteed correct
            safe_tx_hash = safe.functions.getTransactionHash(
                to_addr, 0, data, 0, 0, 0, 0, ZERO_ADDRESS, ZERO_ADDRESS, nonce
            ).call()

            # Sign the hash with EOA private key
            signed = Account._sign_hash(safe_tx_hash, settings.polygon_private_key)
            sig_bytes = (
                signed.r.to_bytes(32, "big")
                + signed.s.to_bytes(32, "big")
                + bytes([signed.v])
            )

            # Build execTransaction
            exec_tx = safe.functions.execTransaction(
                to_addr, 0, data, 0, 0, 0, 0,
                ZERO_ADDRESS, ZERO_ADDRESS, sig_bytes,
            )

            # Estimate gas and build raw transaction
            eoa_address = self._account.address
            gas_estimate = exec_tx.estimate_gas({"from": eoa_address})
            gas_price = w3.eth.gas_price

            raw_tx = exec_tx.build_transaction({
                "from": eoa_address,
                "gas": int(gas_estimate * 1.2),
                "gasPrice": gas_price,
                "nonce": w3.eth.get_transaction_count(eoa_address),
                "chainId": 137,
            })

            signed_tx = w3.eth.account.sign_transaction(
                raw_tx, settings.polygon_private_key
            )
            tx_hash = w3.eth.send_raw_transaction(signed_tx.raw_transaction)
            receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)

            if receipt["status"] != 1:
                raise RuntimeError(f"Transaction reverted: {tx_hash.hex()}")

            return tx_hash.hex()

        try:
            return await asyncio.to_thread(_build_and_send)
        except Exception as e:
            logger.error("safe_exec_failed", error=str(e))
            return None

    async def redeem_all(self, positions: list[dict] | None = None) -> list[dict]:
        """Redeem positions. If none provided, fetches all redeemable ones."""
        if positions is None:
            positions = await self.get_redeemable_positions()
        if not positions:
            logger.info("no_redeemable_positions")
            return []

        total_value = sum(p["current_value"] for p in positions)
        logger.info(
            "redeemable_positions_found",
            count=len(positions),
            total_value=f"${total_value:.2f}",
        )

        results = []
        for pos in positions:
            try:
                tx_hash = await self.redeem_position(pos)
                results.append({
                    "title": pos["title"],
                    "condition_id": pos["condition_id"],
                    "value": pos["current_value"],
                    "neg_risk": pos["neg_risk"],
                    "tx_hash": tx_hash,
                    "success": tx_hash is not None,
                })
            except Exception as e:
                logger.error(
                    "redeem_failed",
                    title=pos["title"][:40],
                    error=str(e),
                )
                results.append({
                    "title": pos["title"],
                    "condition_id": pos["condition_id"],
                    "value": pos["current_value"],
                    "neg_risk": pos["neg_risk"],
                    "tx_hash": None,
                    "success": False,
                    "error": str(e),
                })

            # Small delay between redemptions to avoid nonce issues
            await asyncio.sleep(2)

        succeeded = sum(1 for r in results if r["success"])
        total_redeemed = sum(r["value"] for r in results if r["success"])
        logger.info(
            "redemption_complete",
            succeeded=succeeded,
            failed=len(results) - succeeded,
            total_redeemed=f"${total_redeemed:.2f}",
        )

        return results
