"""Solana mint parser tests, including synthetic Token-2022 buffers whose
layout mirrors the live PYUSD mint verified on 2026-12-07."""
import struct
import unittest

from tpb import solana


def legacy_mint(freeze=False):
    raw = bytearray(82)
    struct.pack_into("<I", raw, 46, 1 if freeze else 0)
    return bytes(raw)


def token2022_mint(extensions, freeze=False):
    """extensions: list of (type_id, value_bytes)."""
    raw = bytearray(166)
    struct.pack_into("<I", raw, 46, 1 if freeze else 0)
    raw[165] = 1  # account type: mint
    for etype, value in extensions:
        hdr = struct.pack("<HH", etype, len(value))
        raw.extend(hdr)
        raw.extend(value)
    return bytes(raw)


def fee_config_value(older_bps, newer_bps):
    value = bytearray(108)
    struct.pack_into("<H", value, 88, older_bps)
    struct.pack_into("<H", value, 106, newer_bps)
    return bytes(value)


class LegacyMintTests(unittest.TestCase):
    def test_clean_legacy_mint(self):
        info = solana.parse_mint(legacy_mint(), solana.TOKEN_PROGRAM, "M")
        self.assertEqual(info.program, "spl-token")
        self.assertFalse(info.freeze_authority)
        self.assertEqual(info.transfer_fee_bps, 0)  # impossible on legacy
        self.assertIsNone(info.error)

    def test_legacy_freeze_authority(self):
        info = solana.parse_mint(legacy_mint(freeze=True), solana.TOKEN_PROGRAM, "M")
        self.assertTrue(info.freeze_authority)


class Token2022MintTests(unittest.TestCase):
    def test_transfer_fee_read_from_extension(self):
        raw = token2022_mint([(1, fee_config_value(100, 250))])
        info = solana.parse_mint(raw, solana.TOKEN2022_PROGRAM, "M")
        self.assertEqual(info.program, "token-2022")
        # The larger of older/newer applies, so costs are never understated.
        self.assertEqual(info.transfer_fee_bps, 250)
        self.assertIn(1, info.extensions)

    def test_walks_past_other_extensions(self):
        raw = token2022_mint([
            (3, bytes(32)),                    # MintCloseAuthority first
            (1, fee_config_value(0, 75)),      # then the fee config
        ])
        info = solana.parse_mint(raw, solana.TOKEN2022_PROGRAM, "M")
        self.assertEqual(info.extensions, [3, 1])
        self.assertEqual(info.transfer_fee_bps, 75)

    def test_no_fee_extension_means_zero_fee(self):
        raw = token2022_mint([(3, bytes(32))])
        info = solana.parse_mint(raw, solana.TOKEN2022_PROGRAM, "M")
        self.assertEqual(info.transfer_fee_bps, 0)

    def test_freeze_authority_on_2022_mint(self):
        raw = token2022_mint([], freeze=True)
        info = solana.parse_mint(raw, solana.TOKEN2022_PROGRAM, "M")
        self.assertTrue(info.freeze_authority)


class BrokenMintTests(unittest.TestCase):
    def test_truncated_account_reports_error(self):
        info = solana.parse_mint(bytes(40), solana.TOKEN_PROGRAM, "M")
        self.assertIsNotNone(info.error)
        self.assertIsNone(info.transfer_fee_bps)

    def test_unknown_owner_program(self):
        info = solana.parse_mint(legacy_mint(), "SomeOtherProgram111", "M")
        self.assertEqual(info.program, "other")
        self.assertIsNotNone(info.error)


if __name__ == "__main__":
    unittest.main()
