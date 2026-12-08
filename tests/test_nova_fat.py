"""Round-trip tests for the NOVA-FAT image generator and inspector."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


maker = load("make_nova_fat", "tools/make_nova_fat.py")
inspector = load("inspect_nova_fat", "tools/inspect_nova_fat.py")
KERNEL = b"NOVA-OS KERNEL\r\n"


class NovaFatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def build(self, bits):
        path = Path(self.tmp.name) / f"nova-fat{bits}.img"
        maker.make(bits, path)
        return path

    def test_every_format_round_trips(self):
        for bits, entry_bytes in maker.FORMATS.items():
            with self.subTest(bits=bits):
                img = inspector.NovaFatImage.open(self.build(bits))
                self.assertEqual(img.header.bits, bits)
                self.assertEqual(img.header.entry_bytes, entry_bytes)
                self.assertEqual([e.name for e in img.validate()], ["KERNEL.BIN"])
                self.assertEqual(img.read_file("kernel.bin"), KERNEL)

    def test_inspector_knows_every_generator_magic(self):
        self.assertEqual(sorted(inspector.MAGICS.values()), sorted(maker.FORMATS))

    def test_header_fields(self):
        h = inspector.NovaFatImage.open(self.build(128)).header
        self.assertEqual(h.version, 1)
        self.assertEqual(h.bytes_per_sector, 512)
        self.assertEqual(h.data_offset, h.fat_offset + h.fat_sectors)
        self.assertEqual(h.cluster_count, h.total_sectors - h.data_offset)

    def corrupt(self, bits, offset, value):
        data = bytearray(self.build(bits).read_bytes())
        data[offset:offset + len(value)] = value
        return data

    def test_rejects_bad_signature(self):
        with self.assertRaises(inspector.NovaFatError):
            inspector.NovaFatImage(self.corrupt(64, 510, b"\x00\x00"))

    def test_rejects_unknown_magic(self):
        with self.assertRaises(inspector.NovaFatError):
            inspector.NovaFatImage(self.corrupt(64, 0, b"BOGUS000"))

    def test_rejects_truncated_image(self):
        data = self.build(64).read_bytes()[:-512]
        with self.assertRaises(inspector.NovaFatError):
            inspector.NovaFatImage(data)

    def test_rejects_chain_loop(self):
        # Point cluster 3 (the kernel) back at itself.
        h = inspector.NovaFatImage.open(self.build(64)).header
        off = h.fat_offset * 512 + 3 * h.entry_bytes
        img = inspector.NovaFatImage(self.corrupt(64, off, (3).to_bytes(8, "little")))
        with self.assertRaises(inspector.NovaFatError):
            img.read_file("KERNEL.BIN")

    def test_rejects_link_to_free_cluster(self):
        h = inspector.NovaFatImage.open(self.build(32)).header
        off = h.fat_offset * 512 + 3 * h.entry_bytes
        img = inspector.NovaFatImage(self.corrupt(32, off, (9).to_bytes(4, "little")))
        with self.assertRaises(inspector.NovaFatError):
            img.read_file("KERNEL.BIN")

    def test_cli_extract(self):
        path = self.build(256)
        out = Path(self.tmp.name) / "KERNEL.BIN"
        self.assertEqual(inspector.main([str(path), "--extract", "KERNEL.BIN", "-o", str(out)]), 0)
        self.assertEqual(out.read_bytes(), KERNEL)

    def test_cli_reports_failure(self):
        bad = Path(self.tmp.name) / "bad.img"
        bad.write_bytes(b"\0" * 1024)
        self.assertEqual(inspector.main([str(bad)]), 1)


if __name__ == "__main__":
    unittest.main()
