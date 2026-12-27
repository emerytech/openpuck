import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path

from release_uf2 import mirror, stage, verify_image, version_number


VERSION = "0.9.41"
COMMIT = "88fe3406"
NAME = f"OpenPuck-{VERSION}-standard.uf2"


def fixture():
    data = bytearray(1024)
    for i in range(2):
        struct.pack_into("<8I", data, i * 512, 0x0A324655, 0x9E5D5157, 0x2000,
                         0x26000 + i * 256, 256, i, 2, 0xADA52840)
        struct.pack_into("<I", data, i * 512 + 508, 0x0AB16F30)
    # The panel marker can straddle a UF2 block boundary.
    data[256:288] = f"{VERSION}\0{COMMIT}\0".encode().ljust(32, b"\0")
    data[284:288] = b"OPK-"
    data[544:552] = b"FWUP-v1\0"
    return bytes(data)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "OpenPuck.ino.uf2"
        self.source.write_bytes(fixture())
        self.assets = Path(tmp.name) / "assets"
        self.mirror = Path(tmp.name) / "mirror"
        self.mirror.mkdir()

    def test_versions(self):
        self.assertLess(version_number("0.9.9"), version_number("0.9.41"))
        for v in ("v0.9.41", "0.09.41", "0.9.41-rc", "1234.1234.1234", "../bad"):
            with self.subTest(version=v), self.assertRaises(ValueError):
                version_number(v)

    def test_invalid_image(self):
        data = fixture()
        for pos in (0, 8, 16, 28, 256, 266, 508, 524, 532, 536, 544):
            bad = bytearray(data)
            bad[pos] ^= 1
            with self.subTest(position=pos), self.assertRaises(ValueError):
                verify_image(bad, VERSION, COMMIT)
        with self.assertRaises(ValueError):
            verify_image(data.replace(b"\x000.9.41", b"10.9.41"), VERSION, COMMIT)
        for bad in (data[:-1], b"", bytes(1537 * 512)):
            with self.assertRaises(ValueError):
                verify_image(bad, VERSION, COMMIT)

    def test_same_bytes_and_previous_manifest_preserved(self):
        stage(VERSION, COMMIT, self.source, self.assets)
        digest = hashlib.sha256(fixture()).hexdigest()
        self.assertEqual((self.assets / "SHA256SUMS.txt").read_text(), f"{digest}  {NAME}\n")
        manifest = self.mirror / "manifest.json"
        entries = {"old.uf2": {"panelUpdate": False}}
        manifest.write_text(json.dumps(entries))
        for _ in range(2):
            mirror(VERSION, COMMIT, self.assets, self.mirror)
        self.assertEqual((self.mirror / NAME).read_bytes(), fixture())
        self.assertEqual(json.loads(manifest.read_text()), {**entries, NAME: {"panelUpdate": True}})

    def test_refuse_overwrite_and_tampered_download(self):
        stage(VERSION, COMMIT, self.source, self.assets)
        with self.assertRaises(FileExistsError):
            stage(VERSION, COMMIT, self.source, self.assets)
        out = self.mirror / NAME
        out.write_bytes(b"previous")
        with self.assertRaises(ValueError):
            mirror(VERSION, COMMIT, self.assets, self.mirror)
        self.assertEqual(out.read_bytes(), b"previous")
        out.unlink()
        (self.assets / "SHA256SUMS.txt").write_text("wrong")
        with self.assertRaises(ValueError):
            mirror(VERSION, COMMIT, self.assets, self.mirror)
        self.assertEqual(list(self.mirror.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
