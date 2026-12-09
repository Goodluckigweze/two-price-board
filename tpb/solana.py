"""Read-only Solana mint inspection for the TAX TOKEN trap check.

Parses a mint account directly:
- Base mint layout (82 bytes): freeze authority is a COption at offset 46
  (4-byte tag, 1 means an authority is set).
- Token-2022 mints pad the base to 165 bytes, put an account-type byte at
  offset 165, then TLV extension entries from offset 166
  (u16 type, u16 length, value). Extension type 1 is TransferFeeConfig.
  Inside it, authorities are OptionalNonZeroPubkey (32 bytes each, no tag),
  so the fee basis points sit at value offsets 88 (older fee) and 106
  (newer fee). This layout was verified against the live PYUSD mint on
  2026-12-07: a clean TLV walk with a 108-byte TransferFeeConfig.

Legacy SPL mints cannot carry a transfer fee by construction.
Anything that cannot be parsed is reported as unknown, never guessed.
"""
import base64
import json
import struct
import time
import urllib.request

from . import config

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

MINT_BASE_LEN = 82
TLV_TYPE_BYTE_OFFSET = 165
TLV_START = 166
EXT_TRANSFER_FEE_CONFIG = 1


class MintInfo:
    def __init__(self, mint):
        self.mint = mint
        self.program = None            # "spl-token" | "token-2022" | "other"
        self.freeze_authority = None   # True | False | None (unknown)
        self.transfer_fee_bps = None   # int | None (unknown)
        self.extensions = []           # Token-2022 extension type ids seen
        self.error = None              # fetch or parse failure, plain words
        self.fetched_at = None         # epoch seconds

    def to_dict(self):
        return {
            "mint": self.mint, "program": self.program,
            "freeze_authority": self.freeze_authority,
            "transfer_fee_bps": self.transfer_fee_bps,
            "extensions": self.extensions, "error": self.error,
            "fetched_at": self.fetched_at,
        }


def parse_mint(raw, owner, mint=""):
    """Parse raw mint account bytes. Pure function; unit-tested."""
    info = MintInfo(mint)
    if owner == TOKEN_PROGRAM:
        info.program = "spl-token"
    elif owner == TOKEN2022_PROGRAM:
        info.program = "token-2022"
    else:
        info.program = "other"
        info.error = f"unexpected mint owner program: {owner}"
        return info
    if raw is None or len(raw) < MINT_BASE_LEN:
        info.error = "mint account data too short to parse"
        return info

    tag = struct.unpack_from("<I", raw, 46)[0]
    if tag == 1:
        info.freeze_authority = True
    elif tag == 0:
        info.freeze_authority = False
    # any other tag value leaves freeze_authority unknown (None)

    if info.program == "spl-token":
        # The legacy program has no transfer-fee mechanism at all.
        info.transfer_fee_bps = 0
        return info

    # Token-2022: walk the TLV extension region if it is present.
    info.transfer_fee_bps = 0  # until a TransferFeeConfig says otherwise
    if len(raw) <= TLV_START or raw[TLV_TYPE_BYTE_OFFSET] not in (1, 2):
        return info
    off = TLV_START
    fee_seen = False
    while off + 4 <= len(raw):
        etype, elen = struct.unpack_from("<HH", raw, off)
        if etype == 0 or off + 4 + elen > len(raw):
            break
        info.extensions.append(etype)
        if etype == EXT_TRANSFER_FEE_CONFIG:
            if elen >= 108:
                v = off + 4
                older_bps = struct.unpack_from("<H", raw, v + 88)[0]
                newer_bps = struct.unpack_from("<H", raw, v + 106)[0]
                # The applicable fee depends on the current epoch; take the
                # larger of the two so the cost stack never understates it.
                info.transfer_fee_bps = max(older_bps, newer_bps)
                fee_seen = True
            else:
                info.transfer_fee_bps = None
                info.error = "transfer fee extension present but malformed"
        off += 4 + elen
    if not fee_seen and info.error is None:
        info.transfer_fee_bps = 0
    return info


def fetch_mint(mint, rpc_url=config.SOLANA_RPC, retries=2):
    """Fetch and parse a mint account via read-only RPC. Never raises."""
    info = MintInfo(mint)
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "getAccountInfo",
        "params": [mint, {"encoding": "base64"}],
    }).encode()
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                rpc_url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.load(resp)
            value = ((payload.get("result") or {}).get("value")) or None
            if value is None:
                info.error = "mint account not found on chain"
                info.fetched_at = time.time()
                return info
            raw = base64.b64decode((value.get("data") or [""])[0])
            parsed = parse_mint(raw, value.get("owner") or "", mint)
            parsed.fetched_at = time.time()
            return parsed
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    info.error = f"RPC read failed: {last_err}"
    info.fetched_at = time.time()
    return info
