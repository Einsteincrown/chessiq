"""Offline cryptography and RPC-contract tests; never fabricate live chain receipts."""
import base64
import copy
import json
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr
from solders.hash import Hash
from solders.keypair import Keypair
from solders.transaction import Transaction

from app.config import Settings
from app.integrations.solana import DEVNET_GENESIS, SolanaClient, SolanaError, build_transaction, verify_transaction


def fixture():
    signer = Keypair()
    payload = {"schema": "chessiq.attestation.v1", "competition_id": "fixture", "result_sha256": "a" * 64}
    encoded, signature = build_transaction(payload, signer, str(Hash.default()))
    row = SimpleNamespace(payload=payload, signed_transaction=encoded, signature=signature, signer=str(signer.pubkey()))
    result = {"meta": {"err": None}, "transaction": [encoded, "base64"], "slot": 42, "blockTime": 123}
    return signer, row, result


def test_real_local_signature_and_exact_memo_verification():
    _, row, result = fixture()
    tx = Transaction.from_bytes(base64.b64decode(row.signed_transaction))
    tx.verify()
    assert verify_transaction(result, row.signed_transaction, row.signature, row.signer, row.payload)["slot"] == 42
    assert verify_transaction(None, row.signed_transaction, row.signature, row.signer, row.payload) is None


@pytest.mark.parametrize("target", ["payload", "signer", "signature", "bytes", "failed"])
def test_mismatched_or_failed_transactions_are_rejected(target):
    _, row, result = fixture()
    if target == "payload": row.payload = {**row.payload, "result_sha256": "b" * 64}
    if target == "signer": row.signer = str(Keypair().pubkey())
    if target == "signature": row.signature = "invalid"
    if target == "bytes": result["transaction"][0] = "invalid"
    if target == "failed": result["meta"]["err"] = {"InstructionError": [0, "InvalidArgument"]}
    with pytest.raises(SolanaError):
        verify_transaction(result, row.signed_transaction, row.signature, row.signer, row.payload)


@pytest.mark.asyncio
async def test_non_devnet_endpoint_rejected_before_signing_or_send():
    methods = []
    async def handler(request):
        methods.append(json.loads(request.content)["method"])
        return httpx.Response(200, json={"result": "not-devnet"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = SolanaClient(Settings(_env_file=None), http)
        with pytest.raises(SolanaError, match="not Solana devnet"):
            await client.prepare({})
    assert methods == ["getGenesisHash"]


@pytest.mark.asyncio
async def test_prepare_broadcast_and_verify_rpc_contract():
    signer, _, _ = fixture()
    methods = []
    row = None
    async def handler(request):
        body = json.loads(request.content)
        method = body["method"]
        methods.append(method)
        if method == "getGenesisHash": value = DEVNET_GENESIS
        elif method == "getLatestBlockhash": value = {"value": {"blockhash": str(Hash.default()), "lastValidBlockHeight": 100}}
        elif method == "sendTransaction":
            assert body["params"][0] == row.signed_transaction
            assert body["params"][1]["skipPreflight"] is False
            value = row.signature
        elif method == "getTransaction":
            assert body["params"][1]["commitment"] == "finalized"
            value = {"meta": {"err": None}, "transaction": [row.signed_transaction, "base64"], "slot": 9}
        return httpx.Response(200, json={"result": value})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = SolanaClient(Settings(_env_file=None, solana_signer_key=SecretStr(str(signer))), http)
        payload = {"result_sha256": "a" * 64}
        prepared = await client.prepare(payload)
        row = SimpleNamespace(**prepared, payload=payload)
        await client.broadcast(row)
        assert (await client.verify(row))["commitment"] == "finalized"
    assert methods.count("getGenesisHash") == 3


@pytest.mark.asyncio
async def test_rpc_errors_do_not_expose_sensitive_response_or_url():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(403, text="SECRET"))) as http:
        client = SolanaClient(Settings(_env_file=None, solana_rpc_url="https://test.invalid/SECRET"), http)
        with pytest.raises(SolanaError) as error:
            await client.require_devnet()
        assert "SECRET" not in str(error.value)


def test_oversize_commitment_rejected():
    with pytest.raises(SolanaError, match="size"):
        build_transaction({"too_large": "x" * 600}, Keypair(), str(Hash.default()))
