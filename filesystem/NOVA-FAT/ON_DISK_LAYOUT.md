# NOVA-FAT on-disk layout (version 1)

This is the byte-level layout written by `tools/make_nova_fat.py` and read by
`tools/inspect_nova_fat.py`. It complements the overview in
[FORMAT.md](FORMAT.md). All integers are little-endian. Sector size is 512
bytes in every image produced today.

> Status: experimental. The FAT32 variant uses the NOVA header below, **not** a
> Microsoft FAT32 BPB, so standard tools will not mount these images. FAT64
> through FAT1024 are custom NOVA formats and are not official FAT standards.

## Regions

| Region | First sector | Length |
|---|---|---|
| Header | 0 | 1 sector |
| Allocation table (FAT) | `fat_offset` | `fat_sectors` |
| Data area | `data_offset` | `cluster_count * sectors_per_cluster` |

There is a single FAT copy. Data cluster `N` (with `N >= 2`) starts at sector
`data_offset + (N - 2) * sectors_per_cluster`.

## Header (sector 0)

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 8 | `magic` | `NOVA32F0` for FAT32; `NOVA0064`, `NOVA0096`, `NOVA0128`, `NOVA0256`, `NOVA0512`, `NOVA1024` for the others |
| 8 | 4 | `version` | `1` |
| 12 | 4 | `flags` | `0`; no flags are defined yet |
| 16 | 8 | `total_sectors` | Whole image size in sectors |
| 24 | 8 | `fat_offset` | First FAT sector |
| 32 | 8 | `fat_sectors` | FAT length in sectors |
| 40 | 8 | `root_cluster` | Cluster that holds the root directory (`2`) |
| 48 | 8 | `data_offset` | First data-area sector (`fat_offset + fat_sectors`) |
| 56 | 4 | `bytes_per_sector` | `512` |
| 60 | 4 | `sectors_per_cluster` | `1` |
| 64 | 8 | `cluster_count` | `total_sectors - data_offset` |
| 72 | 8 | `volume_id` | Arbitrary ID (`0x20261015` in generated images) |
| 80 | 430 | reserved | Zero |
| 510 | 2 | signature | `55 AA` |

The magic string tells you the format; the entry width follows from it:

| Format | Magic | Entry bytes | End-of-chain value |
|---|---|---:|---|
| FAT32 | `NOVA32F0` | 4 | `2^32 - 1` |
| NOVA-FAT64 | `NOVA0064` | 8 | `2^64 - 1` |
| NOVA-FAT96 | `NOVA0096` | 12 | `2^96 - 1` |
| NOVA-FAT128 | `NOVA0128` | 16 | `2^128 - 1` |
| NOVA-FAT256 | `NOVA0256` | 32 | `2^256 - 1` |
| NOVA-FAT512 | `NOVA0512` | 64 | `2^512 - 1` |
| NOVA-FAT1024 | `NOVA1024` | 128 | `2^1024 - 1` |

## Allocation table

The FAT is an array of fixed-width entries, with entry `N` at byte
`fat_offset * 512 + N * entry_bytes`.

- `0`: free cluster.
- All bits set: end of chain.
- Any other value: the next cluster in the chain.

Entries 0 and 1 are reserved and set to end-of-chain. The FAT must have room
for `cluster_count + 2` entries.

## Directory entries

A directory is a cluster chain of packed, fixed-size entries. Each entry is
`44 + entry_bytes` bytes long:

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 32 | `name` | ASCII, NUL-padded (for example `KERNEL.BIN`) |
| 32 | 4 | `attributes` | `0` for a regular file; no other bits are defined yet |
| 36 | `entry_bytes` | `first_cluster` | Same width as a FAT entry |
| 36 + `entry_bytes` | 8 | `size` | File length in bytes |

A name whose first byte is `0x00` ends the directory. With one 512-byte root
cluster, the root holds `floor(512 / (44 + entry_bytes))` entries: 10 for
FAT32 and 2 for FAT1024.

## Generated sample content

Each generated image has one root entry, `KERNEL.BIN`, in cluster 3. It holds
the 16-byte placeholder `NOVA-OS KERNEL\r\n`. A future filesystem-aware Stage 2
loader would find `KERNEL.BIN` by the same walk: header, root directory, FAT
chain, data clusters. `tools/inspect_nova_fat.py` does this walk on the host.

## Validation rules

`tools/inspect_nova_fat.py` rejects an image when any of these checks fail:

- The magic string is unknown, the version is not 1, or the signature is not `55 AA`.
- `bytes_per_sector` is not 512, or `sectors_per_cluster` is 0.
- `total_sectors * 512` does not match the file size.
- The regions overlap or run past the end of the image.
- The FAT cannot hold `cluster_count + 2` entries.
- A chain points at a cluster outside `2 .. cluster_count + 1`, points at a
  free cluster, or loops.
- A file's size is larger than its cluster chain.
