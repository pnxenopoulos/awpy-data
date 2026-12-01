import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import package_release as release


class ReleasePackageTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.build = root / "build"
        self.dist = root / "dist"
        self.enterContext(patch.multiple(release.lib, BUILD=self.build, DIST=self.dist))
        self.enterContext(patch.object(release.lib, "cs2_root", return_value=root))
        for sub in ("geometry", "radars", "nav"):
            (self.build / sub).mkdir(parents=True)
        (self.build / "nav/de_inferno.nav").touch()

    def test_missing_mesh_blocks_release_even_if_nav_exists(self):
        with self.assertRaisesRegex(ValueError, "missing required meshes: .*de_inferno"):
            release.package("test", release=True)
        self.assertFalse((self.dist / "manifest.json").exists())

    def test_partial_package_reports_each_archives_maps(self):
        mesh = struct.pack("<4sIII9f3I", b"AWMH", 1, 3, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 1, 2)
        (self.build / "geometry/de_nuke.mesh").write_bytes(mesh)
        for name in ("de_nuke", "de_nuke_lower"):
            (self.build / f"radars/{name}.png").touch()
        release.package("test")
        manifest = json.loads((self.dist / "manifest.json").read_text())
        self.assertEqual(manifest["maps"], ["de_inferno", "de_nuke"])
        self.assertEqual({k: v["maps"] for k, v in manifest["artifacts"].items()},
                         {"geometry.zip": ["de_nuke"], "navs.zip": ["de_inferno"],
                          "images.zip": ["de_nuke"]})

    def test_rejects_empty_and_truncated_mesh_members(self):
        mesh = self.build / "geometry/de_inferno.mesh"
        for data in (b"", struct.pack("<4sIII", b"AWMH", 1, 0, 0),
                     struct.pack("<4sIII", b"AWMH", 1, 3, 1)):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "de_inferno.mesh"):
                mesh.write_bytes(data)
                release.package("test")
