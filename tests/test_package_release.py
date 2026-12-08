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

    def test_movement_archive_preserves_player_collision_type(self):
        folder = self.build / "movement"
        folder.mkdir()
        mesh = folder / "de_mirage.movement"
        payload = struct.pack("<4sIII9f3I", b"AWMV", 1, 3, 1, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 2)
        mesh.write_bytes(payload)
        release.package("test")
        manifest = json.loads((self.dist / "manifest.json").read_bytes())
        self.assertEqual(manifest["artifacts"]["movement.zip"]["maps"], ["de_mirage"])
        mesh.write_bytes(b"AWMH" + payload[4:])
        with self.assertRaisesRegex(ValueError, "de_mirage.movement"):
            release.package("test")

    def test_packages_the_callout_file_and_lists_its_maps(self):
        data = b'{"de_anubis":[]}'
        (self.build / "callouts.json").write_bytes(data)
        release.package("test")
        self.assertEqual((self.dist / "callouts.json").read_bytes(), data)
        manifest = json.loads((self.dist / "manifest.json").read_bytes())
        self.assertEqual(manifest["artifacts"]["callouts.json"]["maps"], ["de_anubis"])
