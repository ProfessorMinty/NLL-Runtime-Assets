from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import validate_project_export as project
import validate_runtime_release as runtime


class ProjectExportTests(unittest.TestCase):
    def setUp(self):
        self.id = "sample-001"
        self.version = "sha256:" + "1" * 64
        self.commit = "a" * 40
        self.release_id = "runtime-v1-2026.01.01.1"
        self.row = {
            "assetId": self.id,
            "assetVersion": self.version,
            "readinessStatus": "READY",
            "deprecated": False,
            "fallbackAssetId": None,
        }
        self.catalog = {"assets": [self.row]}
        self.receipt = {
            "releaseId": self.release_id,
            "catalogSha256": runtime.sha256_bytes(runtime.canonical_json_bytes(self.catalog)),
        }
        self.asset = {"assetId": self.id, "assetVersion": self.version}
        self.export = {
            "assets": [self.asset],
            "projectId": "hughes-room-views",
            "releaseId": "hrv-v1-2026.01.02.1",
            "schemaVersion": 1,
            "sourceCatalog": dict(self.receipt, releaseArtifactCommit=self.commit),
        }

    def check(self):
        data = runtime.canonical_json_bytes(self.export)
        with (
            patch.object(runtime, "validate_repository") as verify_repo,
            patch.object(project, "_tag_object", return_value=(self.commit, runtime.canonical_json_bytes(self.receipt))),
            patch.object(project, "_git_blob", return_value=runtime.canonical_json_bytes(self.catalog)),
        ):
            digest = project.verify_candidate(data, ROOT, "0" * 40)
            verify_repo.assert_called_once_with(ROOT, "0" * 40)
        return digest

    def test_matches_exact_pinned_selection_and_returns_artifact_digest(self):
        self.assertEqual(self.check(), runtime.sha256_bytes(runtime.canonical_json_bytes(self.export)))

    def test_changed_pin_or_catalog_bytes_fail(self):
        for field, value in [("releaseArtifactCommit", "b" * 40), ("catalogSha256", "c" * 64)]:
            with self.subTest(field=field):
                with patch.dict(self.export["sourceCatalog"], {field: value}):
                    with self.assertRaises(runtime.ReleaseValidationError):
                        self.check()
        self.catalog["releaseId"] = self.release_id
        with self.assertRaises(runtime.ReleaseValidationError):
            self.check()

    def test_private_fields_and_invalid_dates_are_rejected(self):
        for key, value in [("projectId", "different-project"), ("notes", "review only"),
                           ("releaseId", "hrv-v1-2026.02.31.1"), ("assets", [])]:
            with self.subTest(key=key), patch.dict(self.export, {key: value}):
                with self.assertRaises(runtime.ReleaseValidationError):
                    self.check()

    def test_nonmembers_unavailable_and_implicit_fallbacks_are_rejected(self):
        for changes in [{"assetVersion": "sha256:" + "2" * 64}, {"assetId": "absent"},
                        {"readinessStatus": "UNAVAILABLE"}, {"deprecated": True},
                        {"fallbackAssetId": "missing"}]:
            with self.subTest(changes=changes), patch.dict(self.row, changes):
                with self.assertRaises(runtime.ReleaseValidationError):
                    project.verify_members([self.asset], self.catalog)

    def test_unique_ordered_members_with_explicit_fallback(self):
        fallback = {"assetId": "spare-002", "assetVersion": self.version}
        self.catalog["assets"].append(dict(deepcopy(self.row), **fallback))
        self.row["fallbackAssetId"] = fallback["assetId"]
        project.verify_members([self.asset, fallback], self.catalog)
        for bad in [[self.asset, self.asset], [fallback, self.asset]]:
            with self.subTest(bad=bad), self.assertRaises(runtime.ReleaseValidationError):
                project.verify_members(bad, self.catalog)
