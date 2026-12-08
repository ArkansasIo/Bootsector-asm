# filesystem/

Filesystem specifications for the boot and OS research work. Nothing in this
folder is loaded at boot yet: Stage 2 still reads a fixed run of CHS sectors.

| Path | Contents |
|---|---|
| `NOVA-FAT/FORMAT.md` | Overview of the FAT32 and NOVA-FAT64 to FAT1024 family |
| `NOVA-FAT/ON_DISK_LAYOUT.md` | Byte offsets for the header, FAT and directory entries |

Host tools:

```sh
make nova-fat                                   # build all seven sample images in build/
python3 tools/make_nova_fat.py 128              # build one image
python3 tools/inspect_nova_fat.py build/nova-fat128.img
python3 tools/inspect_nova_fat.py build/nova-fat128.img --extract KERNEL.BIN -o build/KERNEL.BIN
```

See also [docs/NOVA_FAT_FAMILY.md](../docs/NOVA_FAT_FAMILY.md). These are
experimental formats for emulation only. Do not write them to a physical disk.
