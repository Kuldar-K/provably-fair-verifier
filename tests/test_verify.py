"""Tests for provably-fair-audit 1.2.0.

Covers the v1.0.1 surface unchanged, the new Limbo family, audit-batch
(CSV/JSON/JSONL, clean and tampered), and the chi-squared stats command.
Run with: python3 -m unittest discover -s tests
"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import verify  # noqa: E402


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = verify.main(argv)
    return code, out.getvalue(), err.getvalue()


class CoreVectors(unittest.TestCase):
    """v1.0.1 vectors plus the new Limbo family."""

    def test_digest_vector(self):
        self.assertEqual(
            verify.digest_hex("cgb-demo-server-seed", "player-1", 1),
            "ea6a35e15852de7f78fb34381e1314eb2afc98803c2dd9e0f4985cdf92885588",
        )

    def test_dice_vectors(self):
        for server, client, nonce, digest, roll in verify.VECTORS:
            got = verify.dice_from_pair(server, client, nonce)
            self.assertEqual(got["digest"], digest)
            self.assertAlmostEqual(got["roll"], roll, places=2)
            self.assertEqual(got["bits_used"], 32)

    def test_crash_vectors(self):
        for server, client, nonce, edge, want in verify.CRASH_VECTORS:
            got = verify.crash_from_pair(server, client, nonce, edge)
            self.assertAlmostEqual(got["crash"], want, places=2)
            self.assertEqual(got["bits_used"], 52)

    def test_limbo_vectors(self):
        for server, client, nonce, edge, want in verify.LIMBO_VECTORS:
            got = verify.limbo_from_pair(server, client, nonce, edge)
            self.assertAlmostEqual(got["limbo"], want, places=2)
            self.assertEqual(got["bits_used"], 32)

    def test_limbo_uses_32_bits(self):
        digest = verify.digest_hex("cgb-demo-server-seed", "player-1", 1)
        expected = max(1.00, 0.99 / (1.0 - int(digest[:8], 16) / 2 ** 32))
        self.assertAlmostEqual(verify.limbo_multiplier(digest), expected, places=9)

    def test_limbo_floor_and_edge(self):
        zero_digest = "00" * 32
        self.assertEqual(verify.limbo_multiplier(zero_digest), 1.00)
        self.assertEqual(verify.crash_point(zero_digest), 1.00)
        self.assertAlmostEqual(
            verify.limbo_multiplier(verify.digest_hex("cgb-demo-server-seed", "player-1", 1), 0.05),
            11.27, places=2,
        )

    def test_edge_validation(self):
        digest = verify.digest_hex("a", "b", 1)
        for edge in (-0.1, 1.0, 1.5):
            with self.assertRaises(ValueError):
                verify.limbo_multiplier(digest, edge)
            with self.assertRaises(ValueError):
                verify.crash_point(digest, edge)

    def test_selftest_passes(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = verify.selftest()
        self.assertEqual(code, 0)
        self.assertIn("SELFTEST PASSED", out.getvalue())
        self.assertIn("limbo vectors", out.getvalue())


class BackwardCompatibility(unittest.TestCase):
    """The v1.0.1 CLI and import surface must keep working."""

    def test_public_functions_exist(self):
        for name in ("digest_hex", "dice_roll", "crash_point", "dice_from_pair",
                     "crash_from_pair", "simulate_dice", "simulate_crash", "selftest"):
            self.assertTrue(callable(getattr(verify, name)), name)

    def test_dice_cli(self):
        code, out, _ = run_cli(["dice", "--server-seed", "cgb-demo-server-seed",
                                "--client-seed", "player-1", "--nonce", "1", "--json"])
        self.assertEqual(code, 0)
        row = json.loads(out)
        self.assertEqual(row["roll"], 59.1)
        self.assertEqual(row["digest"][:8], "ea6a35e1")
        self.assertEqual(row["lattice"], 10001)

    def test_crash_cli(self):
        code, out, _ = run_cli(["crash", "--server-seed", "cgb-demo-server-seed",
                                "--client-seed", "player-1", "--nonce", "1", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["crash"], 11.74)

    def test_verify_match_and_mismatch(self):
        base = ["verify", "--game", "dice", "--server-seed", "cgb-demo-server-seed",
                "--client-seed", "player-1", "--nonce", "1"]
        code, out, _ = run_cli(base + ["--claimed", "59.10"])
        self.assertEqual(code, 0)
        self.assertIn("MATCH", out)
        code, out, _ = run_cli(base + ["--claimed", "60.00"])
        self.assertEqual(code, 2)
        self.assertIn("MISMATCH", out)

    def test_sim_cli(self):
        code, out, _ = run_cli(["sim", "--game", "dice", "--rounds", "5000",
                                "--seed", "1", "--json"])
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual(result["game"], "dice")
        self.assertAlmostEqual(result["rtp"], 0.99, delta=0.03)


class BatchAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def write(self, name, text):
        with open(self.path(name), "w", encoding="utf-8") as handle:
            handle.write(text)
        return self.path(name)

    def test_clean_csv(self):
        path = self.write("clean.csv",
                          "server_seed,client_seed,nonce,game,expected_outcome\n"
                          "cgb-demo-server-seed,player-1,1,dice,59.10\n"
                          "cgb-demo-server-seed,player-1,1,crash,11.74\n"
                          "cgb-demo-server-seed,player-1,1,limbo,11.74\n")
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["total"], 3)
        self.assertEqual(report["matched"], 3)
        self.assertEqual(report["mismatched"], 0)
        self.assertEqual(report["unchecked"], 0)

    def test_tampered_csv_reports_rows_and_exits_nonzero(self):
        path = self.write("tampered.csv",
                          "server_seed,client_seed,nonce,game,expected_outcome,tolerance\n"
                          "cgb-demo-server-seed,player-1,1,dice,59.10,0.001\n"
                          "cgb-demo-server-seed,player-1,2,dice,44.25,0.001\n"
                          "cgb-demo-server-seed,player-1,1,limbo,11.70,0.001\n"
                          "cgb-demo-server-seed,player-1,3,crash,,\n")
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertEqual(report["matched"], 1)
        self.assertEqual(report["mismatched"], 2)
        self.assertEqual(report["unchecked"], 1)
        self.assertEqual(report["mismatch_rows"], [2, 3])
        self.assertEqual(report["mismatch_indices"], [1, 2])
        self.assertEqual(report["rows"][1]["status"], "mismatch")
        self.assertEqual(report["rows"][3]["status"], "unchecked")

    def test_row_tolerance_is_honoured(self):
        path = self.write("tolerance.csv",
                          "server_seed,client_seed,nonce,game,expected_outcome,tolerance\n"
                          "cgb-demo-server-seed,player-1,2,dice,44.24,0.02\n")
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["matched"], 1)

    def test_json_array_and_object(self):
        rows = [{"server_seed": "cgb-demo-server-seed", "client_seed": "player-1",
                 "nonce": 1, "game": "dice", "expected_outcome": 59.10}]
        path = self.write("rows.json", json.dumps(rows))
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["matched"], 1)
        path = self.write("wrapped.json", json.dumps({"rows": rows}))
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["total"], 1)

    def test_jsonl(self):
        lines = [
            {"server_seed": "cgb-demo-server-seed", "client_seed": "player-1",
             "nonce": 1, "game": "dice", "expected_outcome": 59.10},
            {"server_seed": "cgb-demo-server-seed", "client_seed": "player-1",
             "nonce": 1, "game": "limbo", "expected_outcome": 11.74},
        ]
        path = self.write("rows.jsonl", "\n".join(json.dumps(x) for x in lines) + "\n")
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["matched"], 2)

    def test_invalid_rows_exit_two(self):
        path = self.write("bad-game.csv",
                          "server_seed,client_seed,nonce,game\n"
                          "a,b,1,keno\n")
        code, _, err = run_cli(["audit-batch", path])
        self.assertEqual(code, 2)
        self.assertIn("unknown game", err)

        path = self.write("missing-seed.csv",
                          "server_seed,client_seed,nonce,game\n"
                          ",b,1,dice\n")
        code, _, err = run_cli(["audit-batch", path])
        self.assertEqual(code, 2)
        self.assertIn("required", err)

    def test_empty_file_exits_two(self):
        path = self.write("empty.csv", "server_seed,client_seed,nonce,game\n")
        code, _, err = run_cli(["audit-batch", path])
        self.assertEqual(code, 2)
        self.assertIn("no data rows", err)


class Stats(unittest.TestCase):
    def test_chi2_critical_values(self):
        self.assertAlmostEqual(verify.chi2_sf(16.919, 9), 0.05, delta=1e-3)
        self.assertAlmostEqual(verify.chi2_sf(21.666, 9), 0.01, delta=1e-3)

    def test_chi2_edge_cases(self):
        self.assertEqual(verify.chi2_sf(0, 9), 1.0)
        with self.assertRaises(ValueError):
            verify.chi2_sf(-1, 9)
        with self.assertRaises(ValueError):
            verify.chi2_sf(1, 0)

    def test_uniform_sample(self):
        rolls = [round(verify.dice_roll(verify.digest_hex(
            "cgb-demo-server-seed", "player-1", nonce)), 2) for nonce in range(1, 2001)]
        report = verify.dice_stats(rolls)
        self.assertEqual(report["n"], 2000)
        self.assertEqual(sum(b["observed"] for b in report["bins"]), 2000)
        self.assertTrue(report["uniform_at_5pct"])
        self.assertGreater(report["p_value"], 0.05)
        self.assertAlmostEqual(report["mean"], 50.39, delta=1.0)
        self.assertAlmostEqual(report["stdev"], 28.59, delta=1.0)

    def test_biased_sample(self):
        report = verify.dice_stats([5.0] * 500)
        self.assertFalse(report["uniform_at_5pct"])
        self.assertLess(report["p_value"], 1e-6)
        self.assertEqual(report["bins"][0]["observed"], 500)
        self.assertGreater(report["chi2"], 100)

    def test_bins_include_100(self):
        self.assertEqual(verify.dice_bin(0.0), 0)
        self.assertEqual(verify.dice_bin(99.99), 9)
        self.assertEqual(verify.dice_bin(100.0), 9)
        report = verify.dice_stats([0.0, 10.0, 50.0, 100.0])
        self.assertEqual([b["observed"] for b in report["bins"]],
                         [1, 1, 0, 0, 0, 1, 0, 0, 0, 1])

    def test_stats_cli_generated(self):
        code, out, _ = run_cli(["stats", "--server-seed", "cgb-demo-server-seed",
                                "--client-seed", "player-1", "--count", "2000", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["n"], 2000)
        self.assertEqual(report["df"], 9)
        self.assertTrue(report["uniform_at_5pct"])

    def test_stats_cli_batch_skips_non_dice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mixed.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("server_seed,client_seed,nonce,game\n"
                             "cgb-demo-server-seed,player-1,1,dice\n"
                             "cgb-demo-server-seed,player-1,2,dice\n"
                             "cgb-demo-server-seed,player-1,1,crash\n")
            code, out, _ = run_cli(["stats", path, "--json"])
            self.assertEqual(code, 0)
            report = json.loads(out)
            self.assertEqual(report["n"], 2)
            self.assertEqual(report["skipped_rows"], 1)

    def test_stats_requires_input(self):
        code, _, err = run_cli(["stats"])
        self.assertEqual(code, 2)
        self.assertIn("provide", err)
        code, _, err = run_cli(["stats", "--server-seed", "a", "--client-seed", "b"])
        self.assertEqual(code, 2)

    def test_stats_rejects_mixed_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rows.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("server_seed,client_seed,nonce,game\n"
                             "a,b,1,dice\n")
            code, _, err = run_cli(["stats", path, "--count", "10"])
            self.assertEqual(code, 2)
            self.assertIn("either", err)


class SeedHashCommitment(unittest.TestCase):
    """SHA-256 server-seed commitment checks: single-round and batch."""

    DEMO_SEED = "cgb-demo-server-seed"
    DEMO_HASH = "3cfac31a5087c94846427e92046e793adb2a6ea5cb51d338c129ce8e21e71c74"
    BAD_HASH = "0" * 64

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_seed_hash_of_demo_seed(self):
        self.assertEqual(verify.seed_hash(self.DEMO_SEED), self.DEMO_HASH)

    def test_seed_hash_matches_helper(self):
        self.assertTrue(verify.seed_hash_matches(self.DEMO_SEED, self.DEMO_HASH))
        self.assertTrue(verify.seed_hash_matches(self.DEMO_SEED, self.DEMO_HASH.upper()))
        self.assertFalse(verify.seed_hash_matches(self.DEMO_SEED, self.BAD_HASH))
        self.assertFalse(verify.seed_hash_matches("other-seed", self.DEMO_HASH))
        self.assertFalse(verify.seed_hash_matches(self.DEMO_SEED, ""))

    def test_verify_cli_accepts_matching_hash(self):
        code, out, err = run_cli(["verify", "--game", "dice", "--server-seed", self.DEMO_SEED,
                                  "--client-seed", "player-1", "--nonce", "1",
                                  "--claimed", "59.10", "--server-seed-hash", self.DEMO_HASH])
        self.assertEqual(code, 0, err)
        self.assertIn("hash      MATCH", out)
        self.assertIn("MATCH", out)

    def test_verify_cli_accepts_uppercase_hash(self):
        code, _, err = run_cli(["verify", "--game", "dice", "--server-seed", self.DEMO_SEED,
                                "--client-seed", "player-1", "--nonce", "1",
                                "--claimed", "59.10", "--server-seed-hash", " " + self.DEMO_HASH.upper() + " "])
        self.assertEqual(code, 0, err)

    def test_verify_cli_rejects_tampered_hash(self):
        code, out, err = run_cli(["verify", "--game", "dice", "--server-seed", self.DEMO_SEED,
                                  "--client-seed", "player-1", "--nonce", "1",
                                  "--claimed", "59.10", "--server-seed-hash", self.BAD_HASH])
        self.assertEqual(code, 2)
        self.assertIn("MISMATCH", out)
        self.assertIn("server seed hash mismatch", err)

    def test_verify_cli_json_reports_hash_fields(self):
        code, out, _ = run_cli(["verify", "--game", "dice", "--server-seed", self.DEMO_SEED,
                                "--client-seed", "player-1", "--nonce", "1",
                                "--claimed", "59.10", "--server-seed-hash", self.DEMO_HASH,
                                "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertTrue(payload["seed_hash_match"])
        self.assertEqual(payload["seed_hash_expected"], self.DEMO_HASH)
        self.assertEqual(payload["server_seed_hash"], self.DEMO_HASH)

    def test_audit_batch_verifies_matching_hash_column(self):
        path = self.write("hashes.csv",
                          "server_seed_hash,server_seed,client_seed,nonce,game,expected_outcome\n"
                          f"{self.DEMO_HASH},cgb-demo-server-seed,player-1,1,dice,59.10\n"
                          f"{self.DEMO_HASH},cgb-demo-server-seed,player-1,2,dice,44.24\n")
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["seed_hash_checked"], 2)
        self.assertEqual(report["seed_hash_verified"], 2)
        self.assertEqual(report["seed_hash_mismatched"], 0)
        self.assertEqual(report["seed_hash_missing"], 0)
        self.assertTrue(all(row["seed_hash_match"] for row in report["rows"]))

    def test_audit_batch_rejects_mismatched_hash(self):
        path = self.write("bad-hash.csv",
                          "server_seed_hash,server_seed,client_seed,nonce,game,expected_outcome\n"
                          f"{self.DEMO_HASH},cgb-demo-server-seed,player-1,1,dice,59.10\n"
                          f"{self.BAD_HASH},cgb-demo-server-seed,player-1,2,dice,44.24\n")
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["mismatched"], 0)
        self.assertEqual(report["seed_hash_mismatched"], 1)
        self.assertEqual(report["seed_hash_mismatch_rows"], [2])
        self.assertFalse(report["rows"][1]["seed_hash_match"])
        self.assertTrue(report["rows"][0]["seed_hash_match"])

    def test_audit_batch_text_reports_hash_failure(self):
        path = self.write("bad-hash.csv",
                          "server_seed_hash,server_seed,client_seed,nonce,game,expected_outcome\n"
                          f"{self.BAD_HASH},cgb-demo-server-seed,player-1,1,dice,59.10\n")
        code, out, _ = run_cli(["audit-batch", path])
        self.assertEqual(code, 1)
        self.assertIn("seed hashes 0 verified, 1 mismatched, 0 missing", out)
        self.assertIn("hash mismatch  row 1", out)
        self.assertIn("RESULT      FAIL", out)

    def test_audit_batch_without_hash_column_passes_unchanged(self):
        path = self.write("no-hashes.csv",
                          "server_seed,client_seed,nonce,game,expected_outcome\n"
                          "cgb-demo-server-seed,player-1,1,dice,59.10\n")
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["matched"], 1)
        self.assertEqual(report["seed_hash_checked"], 0)
        self.assertEqual(report["seed_hash_verified"], 0)
        self.assertEqual(report["seed_hash_missing"], 1)
        self.assertIsNone(report["rows"][0]["seed_hash_match"])

    def test_audit_batch_require_seed_hash_fails_when_missing(self):
        path = self.write("no-hashes.csv",
                          "server_seed,client_seed,nonce,game,expected_outcome\n"
                          "cgb-demo-server-seed,player-1,1,dice,59.10\n")
        code, out, _ = run_cli(["audit-batch", path, "--require-seed-hash", "--json"])
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertTrue(report["require_seed_hash"])
        self.assertEqual(report["seed_hash_missing"], 1)

    def test_audit_batch_require_seed_hash_passes_with_column(self):
        path = self.write("hashes.csv",
                          "server_seed_hash,server_seed,client_seed,nonce,game,expected_outcome\n"
                          f"{self.DEMO_HASH},cgb-demo-server-seed,player-1,1,dice,59.10\n")
        code, out, _ = run_cli(["audit-batch", path, "--require-seed-hash", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["seed_hash_verified"], 1)

    def test_audit_batch_accepts_hash_in_json_rows(self):
        rows = [{"server_seed": "cgb-demo-server-seed", "client_seed": "player-1", "nonce": 1,
                 "game": "dice", "expected_outcome": 59.10, "server_seed_hash": self.DEMO_HASH}]
        path = self.write("rows.json", json.dumps(rows))
        code, out, _ = run_cli(["audit-batch", path, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["seed_hash_verified"], 1)

    def test_committed_vectors_pass_commitment_check(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        vectors = os.path.join(repo_root, "vectors", "test-vectors.csv")
        code, out, _ = run_cli(["audit-batch", vectors, "--require-seed-hash", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["total"], 25)
        self.assertEqual(report["seed_hash_verified"], 25)
        self.assertEqual(report["seed_hash_mismatched"], 0)
        self.assertEqual(report["seed_hash_missing"], 0)


if __name__ == "__main__":
    unittest.main()
