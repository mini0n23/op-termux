#!/usr/bin/env python3
"""Small pure-Python ELF inspector used to verify Android (bionic) artifacts without external tools."""

from __future__ import annotations

import struct
from pathlib import Path

MACHINES = {62: "x86_64", 183: "aarch64", 3: "x86", 40: "arm"}
ALLOWED_BIONIC_NEEDED = {"libc.so", "libm.so", "libdl.so", "liblog.so", "libandroid.so", "libc++_shared.so"}
GLIBC_MARKERS = (b"libc.so.6", b"ld-linux", b"libpthread.so.0", b"libstdc++.so.6", b"libgcc_s.so.1", b"GLIBC_2.")


class ElfInfo:
    def __init__(self, data: bytes):
        if data[:4] != b"\x7fELF":
            raise ValueError("not an ELF file")
        self.elf_class = data[4]
        self.endian = "<" if data[5] == 1 else ">"
        if self.elf_class != 2:
            raise ValueError(f"only 64-bit ELF is expected, got class {self.elf_class}")
        self.e_type = struct.unpack_from(self.endian + "H", data, 16)[0]
        self.machine_id = struct.unpack_from(self.endian + "H", data, 18)[0]
        self.machine = MACHINES.get(self.machine_id, f"machine-{self.machine_id}")
        self.interp: str | None = None
        self.needed: list[str] = []
        self.soname: str | None = None
        self.rpath: str | None = None
        self.runpath: str | None = None
        self._parse(data)

    def _parse(self, data: bytes) -> None:
        e = self.endian
        e_phoff = struct.unpack_from(e + "Q", data, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from(e + "HH", data, 54)
        dynamic_off = dynamic_size = None
        for i in range(e_phnum):
            off = e_phoff + i * e_phentsize
            p_type, _p_flags, p_offset, p_vaddr, _p_paddr, p_filesz = struct.unpack_from(e + "IIQQQQ", data, off)
            if p_type == 3 and p_filesz:  # PT_INTERP
                self.interp = data[p_offset : p_offset + p_filesz].split(b"\0", 1)[0].decode("utf-8", "replace")
            elif p_type == 2:  # PT_DYNAMIC
                dynamic_off, dynamic_size = p_offset, p_filesz
        if dynamic_off is None:
            return
        # Build vaddr -> file offset map from PT_LOAD segments to resolve DT_STRTAB.
        loads = []
        for i in range(e_phnum):
            off = e_phoff + i * e_phentsize
            p_type, _p_flags, p_offset, p_vaddr, _p_paddr, p_filesz, p_memsz = struct.unpack_from(e + "IIQQQQQ", data, off)
            if p_type == 1:
                loads.append((p_vaddr, p_offset, p_filesz))
        strtab_vaddr = None
        needed_offsets: list[int] = []
        soname_off = rpath_off = runpath_off = None
        off = dynamic_off
        while off + 16 <= dynamic_off + dynamic_size:
            tag, val = struct.unpack_from(e + "QQ", data, off)
            off += 16
            if tag == 0:
                break
            if tag == 1:
                needed_offsets.append(val)
            elif tag == 14:
                soname_off = val
            elif tag == 15:
                rpath_off = val
            elif tag == 29:
                runpath_off = val
            elif tag == 5:
                strtab_vaddr = val

        def vaddr_to_off(vaddr: int) -> int:
            for start, file_off, size in loads:
                if start <= vaddr < start + size:
                    return file_off + (vaddr - start)
            raise ValueError(f"unmapped vaddr {vaddr:#x}")

        if strtab_vaddr is None:
            return
        strtab = vaddr_to_off(strtab_vaddr)

        def get_str(index: int) -> str:
            end = data.index(b"\0", strtab + index)
            return data[strtab + index : end].decode("utf-8", "replace")

        self.needed = [get_str(x) for x in needed_offsets]
        self.soname = get_str(soname_off) if soname_off is not None else None
        self.rpath = get_str(rpath_off) if rpath_off is not None else None
        self.runpath = get_str(runpath_off) if runpath_off is not None else None

    def summary(self) -> str:
        parts = [f"machine={self.machine}", f"type={self.e_type}"]
        if self.interp:
            parts.append(f"interp={self.interp}")
        if self.soname:
            parts.append(f"soname={self.soname}")
        parts.append(f"needed={','.join(self.needed) or '-'}")
        if self.runpath or self.rpath:
            parts.append(f"runpath={self.runpath or self.rpath}")
        return " ".join(parts)


def parse_elf_file(path: Path) -> ElfInfo:
    return ElfInfo(path.read_bytes())


def assert_android_binary(path: Path, arch: str, *, expect_executable: bool, check_glibc_markers: bool = True) -> ElfInfo:
    """arch is 'aarch64' or 'x86_64'. Raises AssertionError on any mismatch."""
    data = path.read_bytes()
    info = ElfInfo(data)
    assert info.machine == arch, f"{path.name}: expected {arch} ELF, got {info.machine}"
    if expect_executable:
        assert info.interp == "/system/bin/linker64", f"{path.name}: unexpected interpreter {info.interp!r}"
    else:
        assert info.interp is None, f"{path.name}: shared library must not have an interpreter"
    assert info.e_type == 3, f"{path.name}: expected ET_DYN (PIE/shared), got {info.e_type}"
    for lib in info.needed:
        assert lib in ALLOWED_BIONIC_NEEDED, f"{path.name}: unexpected NEEDED {lib} (not a bionic system library)"
    assert not info.runpath and not info.rpath, f"{path.name}: unexpected RPATH/RUNPATH"
    if check_glibc_markers:
        for marker in GLIBC_MARKERS:
            assert marker not in data, f"{path.name}: contains glibc marker {marker!r}"
    return info
