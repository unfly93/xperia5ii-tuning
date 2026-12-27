import os
import struct

PATH = r"D:\Projects\xperia\dtbo_a_backup.img"
OUT_DIR = r"D:\Projects\xperia\dtbo_work\unpacked"


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(PATH, "rb") as f:
        data = f.read()

    print(f"File size: {len(data)} bytes ({len(data) / (1024 * 1024):.2f} MiB)")
    magic, total_size, header_size, dt_entry_size, dt_entry_count, dt_entries_offset, page_size, version = struct.unpack(
        ">8I", data[:32]
    )
    print(
        f"DTBO Header:\n"
        f"  magic             = 0x{magic:08x}\n"
        f"  total_size        = {total_size}\n"
        f"  header_size       = {header_size}\n"
        f"  dt_entry_size     = {dt_entry_size}\n"
        f"  dt_entry_count    = {dt_entry_count}\n"
        f"  dt_entries_offset = {dt_entries_offset}\n"
        f"  page_size         = {page_size}\n"
        f"  version           = {version}"
    )

    for i in range(dt_entry_count):
        off = dt_entries_offset + i * dt_entry_size
        dt_size, dt_offset, dt_id, dt_rev, c0, c1, c2, c3 = struct.unpack(">8I", data[off : off + 32])
        dtb = data[dt_offset : dt_offset + dt_size]
        dtb_magic = struct.unpack(">I", dtb[:4])[0]
        print(
            f"Entry {i}: size={dt_size}, offset={dt_offset}, id=0x{dt_id:08x}, rev=0x{dt_rev:08x}, "
            f"custom=({c0:#x}, {c1:#x}, {c2:#x}, {c3:#x}), dtb_magic=0x{dtb_magic:08x}"
        )
        out_dtb = os.path.join(OUT_DIR, f"dtbo.{i}.dtb")
        with open(out_dtb, "wb") as out:
            out.write(dtb)

    # Check bytes after total_size (e.g., AVB footer / partition padding)
    tail = data[total_size:]
    nz_indices = [idx for idx, b in enumerate(tail) if b != 0]
    print(f"Bytes after total_size: {len(tail)}, non-zero count: {len(nz_indices)}")
    if nz_indices:
        first = nz_indices[0]
        last = nz_indices[-1]
        print(f"  First non-zero at file offset {total_size + first} (0x{total_size + first:x}): {tail[first:first+64]!r}")
        print(f"  Last non-zero at file offset {total_size + last} (0x{total_size + last:x})")
        # Check last 64 bytes for AVBf footer
        print(f"  Last 64 bytes of image: {data[-64:]!r}")


if __name__ == "__main__":
    main()
