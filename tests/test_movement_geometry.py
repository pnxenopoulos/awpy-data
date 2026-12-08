import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import process_geometry as geometry


class MovementGeometryTests(unittest.TestCase):
    def test_batch_keeps_player_clips_glass_and_subgrid_features(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        extracted = root / "extracted" / "geometry"
        extracted.mkdir(parents=True)
        materials = ["physics_group_concrete_material", "physics_npcclip_playerclip_material",
                     "physics_group_glass_material", "physics_csgo_grenadeclip_material"]
        binary = b"".join(struct.pack("<9f", x, 0, 0, x+1, 0, 0, x, 1, 0)
                          for x in range(0, 40, 10))
        scene = {"materials": [{"name": name} for name in materials],
                 "bufferViews": [{"byteOffset": i*36} for i in range(4)],
                 "accessors": [{"bufferView": i, "count": 3} for i in range(4)],
                 "meshes": [{"primitives": [{"material": i, "attributes": {"POSITION": i}}
                                             for i in range(4)]}]}
        desc = json.dumps(scene).encode()
        desc += b" " * (-len(desc) % 4)
        body = struct.pack("<I4s", len(desc), b"JSON") + desc
        body += struct.pack("<I4s", len(binary), b"BIN\0") + binary
        (extracted / "de_test.glb").write_bytes(struct.pack("<4sII", b"glTF", 2, 12+len(body)) + body)
        with patch.multiple(geometry.lib, BUILD=root / "build", EXTRACTED=extracted.parent):
            geometry.batch()
        result = (root / "build/movement/de_test.movement").read_bytes()
        self.assertEqual(struct.unpack_from("<4sIII", result), (b"AWMV", 1, 9, 3))
        self.assertEqual(result[16:16+108], binary[:108])
