from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.release.collect_assets import collect_macos, combine_checksums


class ReleaseAssetTests(unittest.TestCase):
    def test_macos_metadata_can_be_generated_from_the_accepted_dmg(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "accepted.dmg"
            output = root / "release"
            source.write_bytes(b"accepted macOS artifact")

            assets = collect_macos(root, output, "v2.0-dual-platform-ready")

            self.assertEqual(len(assets), 1)
            metadata = json.loads((output / "BUILD-METADATA.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["tag"], "v2.0-dual-platform-ready")
            self.assertEqual(metadata["platform"], "macos")
            expected_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            self.assertEqual(metadata["assets"][0]["sha256"], expected_hash)

    def test_combined_checksums_include_binaries_not_metadata_or_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            windows_asset = root / "app-setup.exe"
            macos_asset = root / "app.dmg"
            windows_asset.write_bytes(b"windows")
            macos_asset.write_bytes(b"macos")
            (root / "app-setup.exe.sha256").write_text("sidecar", encoding="utf-8")
            (root / "BUILD-METADATA-windows.json").write_text("{}", encoding="utf-8")
            (root / "BUILD-METADATA-macos.json").write_text("{}", encoding="utf-8")

            manifest = combine_checksums(root)

            expected = "".join(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                for path in sorted((macos_asset, windows_asset), key=lambda item: item.name)
            )
            self.assertEqual(manifest.read_text(encoding="utf-8"), expected)


if __name__ == "__main__":
    unittest.main()
