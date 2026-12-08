"""Review an HRV project export candidate against a reviewed immutable release."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys

# This tool imports only the checked-out repository tooling. Run the installed
# validator from its trusted checkout, passing the staged JSON as data.
import validate_runtime_release as runtime
from validate_runtime_release_v1 import _git_blob, _tag_object


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schemas" / "nl-asset-project-export-v1.schema.json"


def verify_members(selected: list[dict], catalog: dict) -> None:
    rows = {row["assetId"]: row for row in catalog["assets"]}
    ids = [item["assetId"] for item in selected]
    selected_ids = set(ids)
    if ids != sorted(selected_ids):
        raise runtime.ReleaseValidationError("Select each asset ID once, in ordinal order.")

    for choice in selected:
        asset = rows.get(choice["assetId"])
        if not asset or asset["assetVersion"] != choice["assetVersion"]:
            raise runtime.ReleaseValidationError("A selected asset version is absent from the pinned catalog.")
        if asset["readinessStatus"] != "READY" or asset["deprecated"]:
            raise runtime.ReleaseValidationError("A selected asset is unavailable or deprecated.")
        if asset["fallbackAssetId"] and asset["fallbackAssetId"] not in selected_ids:
            raise runtime.ReleaseValidationError("A selected fallback must be included in the project export.")


def verify_candidate(data: bytes, repo: Path, main_commit: str) -> str:
    candidate = runtime.load_json_bytes(data, "HRV project export")
    runtime.validate_schema(candidate, runtime.load_json_file(SCHEMA), "HRV project export")
    runtime.require_canonical_json(data, candidate, "HRV project export")
    runtime.reject_private_strings(candidate, "HRV project export")
    release_date = candidate["releaseId"].removeprefix("hrv-v1-").rsplit(".", 1)[0]
    try:
        date.fromisoformat(release_date.replace(".", "-"))
    except ValueError as exc:
        raise runtime.ReleaseValidationError("The HRV release ID has an invalid date.") from exc

    # The repository dispatcher validates annotated runtime tags, immutable
    # artifact intros, pointer histories and their catalog hashes at this main.
    runtime.validate_repository(repo, main_commit)
    source = candidate["sourceCatalog"]
    commit, receipt_bytes = _tag_object(repo, source["releaseId"])
    receipt = runtime.load_json_bytes(receipt_bytes, "annotated runtime tag receipt")
    if (
        commit != source["releaseArtifactCommit"]
        or receipt["releaseId"] != source["releaseId"]
        or receipt["catalogSha256"] != source["catalogSha256"]
    ):
        raise runtime.ReleaseValidationError("The source catalog does not match the reviewed release receipt.")

    catalog_bytes = _git_blob(repo, commit, runtime.consumer_catalog_path(source["releaseId"]).as_posix())
    if runtime.sha256_bytes(catalog_bytes) != source["catalogSha256"]:
        raise runtime.ReleaseValidationError("The pinned catalog bytes do not match the supplied hash.")
    verify_members(candidate["assets"], runtime.load_json_bytes(catalog_bytes, "pinned consumer catalog"))
    return runtime.sha256_bytes(data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, help="Canonical JSON produced for private review.")
    parser.add_argument("--main", required=True, help="Full SHA of the independently fetched runtime main.")
    args = parser.parse_args()
    try:
        digest = verify_candidate(args.candidate.read_bytes(), ROOT, args.main)
    except (OSError, runtime.ReleaseValidationError):
        print("Project export validation failed. Check the selection, catalog pin and runtime history.", file=sys.stderr)
        return 1
    print(f"Verified HRV project export candidate SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
