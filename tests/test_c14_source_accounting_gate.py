"""Fail-closed public metadata contract; no private source data are included."""
import json
import unittest
from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "config" / "federation" / "c14_source_accounting_gate.v1.json"

class C14SourceAccountingGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(DOC.read_text(encoding="utf-8"))

    def test_declared_partition_not_identity_proof(self):
        c = self.data["counts"]
        self.assertEqual(c["sidebar_rows_declared"] - c["boundary_overlaps_declared"], c["unique_chats_declared"])
        self.assertEqual(c["safe_candidates_declared"] + c["verify_local_declared"] + c["keep_or_hold_declared"], c["unique_chats_declared"])
        self.assertEqual(c["independently_verified_chat_ids"], 0)
        self.assertEqual(c["deletion_eligible"], 0)

    def test_actual_byte_boundary(self):
        f = self.data["file_fidelity"]
        self.assertEqual(f["raw_source_bytes_locally_hashed"], 3)
        self.assertEqual(f["google_doc_text_exports_hashed"], 2)
        self.assertFalse(f["original_html_and_txt_byte_equivalence_proven"])

    def test_authority_locks(self):
        self.assertTrue(all(v is False for v in self.data["governance"].values()))
        self.assertIn("HOLD", self.data["disposition"])

    def test_public_safe_metadata_only(self):
        raw = DOC.read_text(encoding="utf-8")
        for bad in ("drive.google.com/file/d/", "docs.google.com/document/d/", "ALX/", "MIN-", "chat_id_original"):
            self.assertNotIn(bad, raw)
        self.assertNotIn("source_contents", self.data)

    def test_recount_rows_add_up_and_v3_headline_does_not(self):
        recount = self.data["recount_20261225"]
        totals = {}
        for version in ("v3_per_tranche", "v4_per_tranche"):
            rows = recount[version]
            self.assertEqual(list(rows), list("ABCDEFGH"))
            for row in rows.values():
                self.assertEqual(row["unique"], row["safe"] + row["verify_local"] + row["keep_or_hold"])
            totals[version] = {
                key: sum(row[key] for row in rows.values())
                for key in ("unique", "safe", "verify_local", "keep_or_hold")
            }
        self.assertEqual(totals["v3_per_tranche"], {"unique": 136, "safe": 132, "verify_local": 0, "keep_or_hold": 4})
        self.assertNotEqual(totals["v3_per_tranche"]["unique"], recount["v3_headline_declared"]["unique"])
        c = self.data["counts"]
        self.assertEqual(totals["v4_per_tranche"], {
            "unique": c["unique_chats_declared"], "safe": c["safe_candidates_declared"],
            "verify_local": c["verify_local_declared"], "keep_or_hold": c["keep_or_hold_declared"]})
        self.assertEqual(
            sum(row["sidebar_rows"] for row in recount["v4_per_tranche"].values()), c["sidebar_rows_declared"])
        added = {
            t: recount["v4_per_tranche"][t]["unique"] - recount["v3_per_tranche"][t]["unique"] for t in "ABCDEFGH"}
        self.assertEqual({t: n for t, n in added.items() if n}, recount["unexplained_v3_to_v4_additions"])

    def test_finding_files_does_not_make_a_chat_deletable(self):
        check = self.data["recount_20261225"]["verify_local_check"]
        self.assertEqual(sum(check["chats_by_result"].values()), check["chats_flagged"])
        self.assertEqual(check["chats_flagged"], self.data["counts"]["verify_local_declared"])
        self.assertGreater(check["chats_by_result"]["not_found"], 0)
        self.assertEqual(check["chat_content_compared"], 0)
        self.assertEqual(self.data["counts"]["deletion_eligible"], 0)

if __name__ == "__main__":
    unittest.main()
