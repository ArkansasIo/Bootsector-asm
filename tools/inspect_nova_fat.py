#!/usr/bin/env python3
"""Inspect, validate and extract files from experimental NOVA-FAT images.

Read-only host tool. Layout: filesystem/NOVA-FAT/ON_DISK_LAYOUT.md.
"""
from dataclasses import dataclass
from pathlib import Path
import argparse
import sys

SECTOR = 512
SUPPORTED_VERSION = 1
MAGICS = {
    b"NOVA32F0": 32, b"NOVA0064": 64, b"NOVA0096": 96, b"NOVA0128": 128,
    b"NOVA0256": 256, b"NOVA0512": 512, b"NOVA1024": 1024,
}
NAME_BYTES = 32
ATTR_BYTES = 4
SIZE_BYTES = 8


class NovaFatError(ValueError):
    """Raised when an image breaks the NOVA-FAT v1 layout rules."""


def u(buf, off, width):
    return int.from_bytes(buf[off:off + width], "little")


@dataclass
class Header:
    bits: int
    magic: str
    version: int
    flags: int
    total_sectors: int
    fat_offset: int
    fat_sectors: int
    root_cluster: int
    data_offset: int
    bytes_per_sector: int
    sectors_per_cluster: int
    cluster_count: int
    volume_id: int

    @property
    def entry_bytes(self):
        return self.bits // 8

    @property
    def eoc(self):
        return (1 << self.bits) - 1

    @property
    def cluster_bytes(self):
        return self.bytes_per_sector * self.sectors_per_cluster

    @property
    def dirent_bytes(self):
        return NAME_BYTES + ATTR_BYTES + self.entry_bytes + SIZE_BYTES


@dataclass
class DirEntry:
    name: str
    attributes: int
    first_cluster: int
    size: int


class NovaFatImage:
    def __init__(self, data):
        self.data = bytes(data)
        self.header = self._parse_header()

    @classmethod
    def open(cls, path):
        return cls(Path(path).read_bytes())

    def _parse_header(self):
        d = self.data
        if len(d) < SECTOR:
            raise NovaFatError("image is smaller than one sector")
        magic = d[0:8]
        if magic not in MAGICS:
            raise NovaFatError(f"unknown magic {magic!r}")
        if d[510:512] != b"\x55\xaa":
            raise NovaFatError("missing 55 AA signature at offset 510")
        h = Header(
            bits=MAGICS[magic], magic=magic.decode("ascii"),
            version=u(d, 8, 4), flags=u(d, 12, 4), total_sectors=u(d, 16, 8),
            fat_offset=u(d, 24, 8), fat_sectors=u(d, 32, 8), root_cluster=u(d, 40, 8),
            data_offset=u(d, 48, 8), bytes_per_sector=u(d, 56, 4),
            sectors_per_cluster=u(d, 60, 4), cluster_count=u(d, 64, 8), volume_id=u(d, 72, 8),
        )
        if h.version != SUPPORTED_VERSION:
            raise NovaFatError(f"unsupported version {h.version}")
        if h.bytes_per_sector != SECTOR:
            raise NovaFatError(f"bytes_per_sector must be {SECTOR}, got {h.bytes_per_sector}")
        if h.sectors_per_cluster == 0:
            raise NovaFatError("sectors_per_cluster must be non-zero")
        if h.total_sectors * SECTOR != len(d):
            raise NovaFatError(f"total_sectors {h.total_sectors} does not match file size {len(d)}")
        if h.fat_offset < 1 or h.fat_sectors == 0:
            raise NovaFatError("FAT must start after the header and be non-empty")
        if h.data_offset < h.fat_offset + h.fat_sectors:
            raise NovaFatError("data area overlaps the FAT")
        if h.data_offset + h.cluster_count * h.sectors_per_cluster > h.total_sectors:
            raise NovaFatError("data area runs past the end of the image")
        if (h.cluster_count + 2) * h.entry_bytes > h.fat_sectors * SECTOR:
            raise NovaFatError("FAT is too small for cluster_count")
        if not self._cluster_in_range(h, h.root_cluster):
            raise NovaFatError(f"root cluster {h.root_cluster} is out of range")
        return h

    @staticmethod
    def _cluster_in_range(h, c):
        return 2 <= c < h.cluster_count + 2

    def fat_entry(self, cluster):
        h = self.header
        return u(self.data, h.fat_offset * SECTOR + cluster * h.entry_bytes, h.entry_bytes)

    def chain(self, first):
        h = self.header
        seen, out, c = set(), [], first
        while True:
            if not self._cluster_in_range(h, c):
                raise NovaFatError(f"cluster {c} is out of range")
            if c in seen:
                raise NovaFatError(f"cluster chain loops at {c}")
            seen.add(c)
            out.append(c)
            nxt = self.fat_entry(c)
            if nxt == h.eoc:
                return out
            if nxt == 0:
                raise NovaFatError(f"cluster {c} links to a free cluster")
            c = nxt

    def read_chain(self, first):
        h = self.header
        parts = []
        for c in self.chain(first):
            start = (h.data_offset + (c - 2) * h.sectors_per_cluster) * SECTOR
            parts.append(self.data[start:start + h.cluster_bytes])
        return b"".join(parts)

    def root_entries(self):
        h = self.header
        raw = self.read_chain(h.root_cluster)
        size, eb = h.dirent_bytes, h.entry_bytes
        entries = []
        for off in range(0, len(raw) - size + 1, size):
            rec = raw[off:off + size]
            if rec[0] == 0:
                break
            entries.append(DirEntry(
                name=rec[:NAME_BYTES].rstrip(b"\0").decode("ascii", "replace"),
                attributes=u(rec, NAME_BYTES, ATTR_BYTES),
                first_cluster=u(rec, NAME_BYTES + ATTR_BYTES, eb),
                size=u(rec, NAME_BYTES + ATTR_BYTES + eb, SIZE_BYTES),
            ))
        return entries

    def find(self, name):
        for e in self.root_entries():
            if e.name.upper() == name.upper():
                return e
        raise FileNotFoundError(name)

    def read_file(self, name):
        e = self.find(name)
        data = self.read_chain(e.first_cluster)
        if e.size > len(data):
            raise NovaFatError(f"{e.name}: size {e.size} exceeds its cluster chain ({len(data)} bytes)")
        return data[:e.size]

    def validate(self):
        """Walk every root entry and its chain. Returns the entries."""
        entries = self.root_entries()
        for e in entries:
            self.read_file(e.name)
        return entries


def main(argv=None):
    ap = argparse.ArgumentParser(description="Inspect a NOVA-FAT image (read-only)")
    ap.add_argument("image")
    ap.add_argument("--extract", metavar="NAME", help="copy a root-directory file out of the image")
    ap.add_argument("-o", "--output", help="output path for --extract (default: stdout)")
    args = ap.parse_args(argv)
    try:
        img = NovaFatImage.open(args.image)
        entries = img.validate()
        if args.extract:
            data = img.read_file(args.extract)
            if args.output:
                Path(args.output).write_bytes(data)
                print(f"extracted {args.extract}: {len(data)} bytes -> {args.output}")
            else:
                sys.stdout.buffer.write(data)
            return 0
    except (OSError, NovaFatError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    h = img.header
    fat_label = "FAT32" if h.bits == 32 else f"NOVA-FAT{h.bits}"
    print(f"format:          {fat_label} ({h.magic}, v{h.version})")
    print(f"entry width:     {h.entry_bytes} bytes")
    print(f"total sectors:   {h.total_sectors}")
    print(f"FAT:             sectors {h.fat_offset}..{h.fat_offset + h.fat_sectors - 1}")
    print(f"data:            sector {h.data_offset}, {h.cluster_count} clusters of {h.cluster_bytes} bytes")
    print(f"root cluster:    {h.root_cluster}")
    print(f"volume id:       0x{h.volume_id:08X}")
    print("root directory:")
    for e in entries:
        print(f"  {e.name:<32} {e.size:>10} bytes  cluster {e.first_cluster}")
    print("PASS: image is consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
