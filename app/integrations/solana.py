"""Devnet-only signed Memo commitments, with finalized transaction verification."""
import base64

import httpx
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.transaction import Transaction

from app.challenges.service import _canonical

DEVNET_GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
MEMO_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"


class SolanaError(RuntimeError):
    pass


def build_transaction(payload, signer, blockhash):
    memo = _canonical(payload)
    if len(memo) > 500:
        raise SolanaError("attestation exceeds memo size limit")
    ix = Instruction(Pubkey.from_string(MEMO_PROGRAM), memo, [AccountMeta(signer.pubkey(), True, False)])
    tx = Transaction.new_signed_with_payer([ix], signer.pubkey(), [signer], Hash.from_string(blockhash))
    return base64.b64encode(bytes(tx)).decode(), str(tx.signatures[0])


def verify_transaction(result, encoded, signature, signer, payload):
    """Compare chain-returned bytes to locally persisted, cryptographically checked transaction."""
    if result is None:
        return None
    try:
        if not isinstance(result.get("meta"), dict) or result["meta"].get("err") is not None:
            raise SolanaError("attestation transaction failed")
        returned = result["transaction"]
        if returned[1] != "base64" or returned[0] != encoded:
            raise SolanaError("on-chain transaction differs from persisted attestation")
        tx = Transaction.from_bytes(base64.b64decode(encoded, validate=True))
        tx.verify()
        if str(tx.signatures[0]) != signature or str(tx.message.account_keys[0]) != signer:
            raise SolanaError("attestation signature or signer mismatch")
        if len(tx.message.instructions) != 1:
            raise SolanaError("unexpected attestation instructions")
        ix = tx.message.instructions[0]
        if (str(tx.message.account_keys[ix.program_id_index]) != MEMO_PROGRAM or bytes(ix.data) != _canonical(payload)
                or list(ix.accounts) != [0] or tx.message.header.num_required_signatures != 1):
            raise SolanaError("memo content or signer mismatch")
        return {"slot": result["slot"], "block_time": result.get("blockTime"), "commitment": "finalized"}
    except SolanaError:
        raise
    except Exception as exc:
        raise SolanaError("invalid attestation transaction response") from exc


class SolanaClient:
    def __init__(self, settings, client=None):
        self.settings = settings
        self.client = client or httpx.AsyncClient(timeout=settings.solana_rpc_timeout_seconds)
        self.owns_client = client is None

    async def close(self):
        if self.owns_client:
            await self.client.aclose()

    async def rpc(self, method, params=None):
        try:
            response = await self.client.post(self.settings.solana_rpc_url,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []})
            response.raise_for_status()
            data = response.json()
            if data.get("error") or "result" not in data:
                raise SolanaError("Solana RPC rejected " + method)
            return data["result"]
        except SolanaError:
            raise
        except Exception as exc:
            # Never log remote response bodies, credential-bearing URLs or signer material.
            raise SolanaError("Solana RPC unavailable") from exc

    async def require_devnet(self):
        if await self.rpc("getGenesisHash") != DEVNET_GENESIS:
            raise SolanaError("RPC is not Solana devnet")

    async def prepare(self, payload):
        await self.require_devnet()
        secret = self.settings.solana_signer_key
        if secret is None or not secret.get_secret_value():
            raise SolanaError("devnet signer is not configured")
        try:
            signer = Keypair.from_base58_string(secret.get_secret_value())
        except Exception as exc:
            raise SolanaError("devnet signer configuration is invalid") from exc
        latest = await self.rpc("getLatestBlockhash", [{"commitment": "finalized"}])
        try:
            encoded, signature = build_transaction(payload, signer, latest["value"]["blockhash"])
            return {"signed_transaction": encoded, "signature": signature, "signer": str(signer.pubkey()),
                    "last_valid_block_height": latest["value"]["lastValidBlockHeight"]}
        except (KeyError, TypeError, ValueError) as exc:
            raise SolanaError("invalid recent blockhash response") from exc

    async def broadcast(self, row):
        await self.require_devnet()
        signature = await self.rpc("sendTransaction", [row.signed_transaction,
            {"encoding": "base64", "skipPreflight": False, "preflightCommitment": "finalized", "maxRetries": 3}])
        if signature != row.signature:
            raise SolanaError("RPC returned a different transaction signature")

    async def verify(self, row):
        await self.require_devnet()
        result = await self.rpc("getTransaction", [row.signature,
            {"encoding": "base64", "commitment": "finalized", "maxSupportedTransactionVersion": 0}])
        return verify_transaction(result, row.signed_transaction, row.signature, row.signer, row.payload)
