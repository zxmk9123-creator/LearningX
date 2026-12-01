"""A file already analysed in the same course is copied inside the store, never re-analysed."""
import json
import unittest
from unittest.mock import MagicMock

from fastapi import HTTPException

from learningx import private_store


C, A, B = "c" * 32, "a" * 32, "b" * 32


def entries(prefix):
    return [{"path": name, "key": f"{prefix}/files/{name}", "size": 3, "sha256": "x" * 64}
            for name in ("source.pdf", "parsed/document.json", "parsed/approved_evidence.json", "parsed/live-pages/p1.pdf")]


class CloneTests(unittest.TestCase):
    def store(self, files):
        store = private_store.PrivateArtifactStore.__new__(private_store.PrivateArtifactStore)
        store.bucket, store.client = "b", MagicMock()
        store._manifest = lambda prefix: {"files": files}
        saved = {}
        store._save_manifest = lambda prefix, manifest: saved.update({prefix: manifest})
        return store, saved

    def test_copies_inside_the_store_and_leaves_faculty_signatures_behind(self):
        src = f"materials/{C}/{A}"
        store, saved = self.store(entries(src))
        ref = store.clone_material(C, A, B)
        self.assertEqual(ref, f"s3://b/materials/{C}/{B}")
        paths = [item["path"] for item in saved[f"materials/{C}/{B}"]["files"]]
        self.assertNotIn("parsed/approved_evidence.json", paths)
        self.assertIn("parsed/live-pages/p1.pdf", paths)
        for item in saved[f"materials/{C}/{B}"]["files"]:
            self.assertTrue(item["key"].startswith(f"materials/{C}/{B}/files/"))
        self.assertEqual(store.client.copy_object.call_count, 3)
        store.client.get_object.assert_not_called()

    def test_refuses_a_source_without_canonical_artifacts(self):
        store, _ = self.store([e for e in entries(f"materials/{C}/{A}") if e["path"] != "parsed/document.json"])
        with self.assertRaises(HTTPException):
            store.clone_material(C, A, B)


if __name__ == "__main__":
    unittest.main()
