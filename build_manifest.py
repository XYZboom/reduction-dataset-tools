#!/usr/bin/env python3
"""Rebuild datasets/manifest.json from the per-entry metadata.json files.

The manifest is an index for tooling; it is always generated, never hand-edited.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DATASET_ROOT = Path(os.environ.get(
    "DATASET_ROOT", Path.home() / "Code" / "program-reduction-dataset"
))


def main() -> int:
    datasets = DATASET_ROOT / "datasets"
    entries: list[dict[str, Any]] = []
    for meta_path in sorted(datasets.glob("*/*/metadata.json")):
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        entry = {
            "entry_id": metadata["entry_id"],
            "compiler": metadata["compiler"],
            "bug_id": metadata["bug_id"],
            "language": metadata["language"],
            "defect_class": metadata.get("defect_class"),
            "path": meta_path.parent.relative_to(DATASET_ROOT).as_posix(),
            "image": metadata["image"],
            "image_id": metadata["image_id"],
            "canonical_oracle_sha256": metadata["oracle"]["canonical_sha256"],
            "oracle_variants": [v["path"] for v in metadata.get("oracle", {}).get("variants", [])],
            "num_golden": len(metadata.get("golden", [])),
            "source": metadata["source"],
        }
        # Only present when the entry actually carries a trajectory.
        trajectory = metadata.get("trajectory")
        if trajectory:
            entry["trajectory"] = {
                "labels_path": trajectory["labels_path"],
                "num_candidates": trajectory["num_candidates"],
            }
        entries.append(entry)

    manifest = {
        "schema_version": 1,
        "num_entries": len(entries),
        "compilers": sorted({entry["compiler"] for entry in entries}),
        "entries": entries,
    }
    # The manifest is a build-time index: it is written next to the tools, not
    # into the dataset repository (the dataset holds only what a user needs).
    out = Path(__file__).resolve().parent / "datasets-manifest.json"
    out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(entries)} entries, compilers: {manifest['compilers']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
