"""Read and write the .basalt model file (the layout in include/basalt/core/model_format.hpp).

    w = ModelWriter(path)
    w.add_bytes("meta", json_bytes)
    w.add_file("experts", "/path/experts.bin")        # streamed and hashed while copied
    w.add_chunks("dense", chunk_iterator)             # streamed
    w.close()

    m = ModelFile(path)                               # version 2 only; versions=(1,) for the migration's input
    m.names(); m.section("meta") -> (offset, bytes); m.read("meta") -> bytes; m.verify("dense") -> bool

    python tools/model_file.py verify FILE.basalt      # every section, with progress lines (exit 3: a bad one)
    python tools/model_file.py set-profile FILE.basalt PROFILE [--backup PATH]
                                                       # replace the expert profile in place (same size), see set_profile

    append_section(path, "name", "/path/source", new_meta, undo_dir)   # no other section moves or changes
    undo_append(path, undo_dir)
"""
from __future__ import annotations

import hashlib
import os
import struct

MAGIC = b"BASALTMF"
VERSION = 2
MIGRATION = "tools/migrations/basalt_v1_to_v2.py"
SECTION_ALIGN = 2 << 20
HEADER_BYTES = 64 << 10
TENSOR_ALIGN = 4096                            # inside the `gguf` section
HEADER = struct.Struct("<8sIIQ40s")           # 64 bytes
ENTRY = struct.Struct("<64sQQ32s16s")         # 128 bytes
MAX_SECTIONS = (HEADER_BYTES - HEADER.size) // ENTRY.size
COPY_CHUNK = 64 << 20
VERIFY_CHUNK = 16 << 20                        # verify(): one buffer, reused
# general.sampling.* (llama.cpp's recommended-sampling keys in a GGUF header) -> the meta "sampling" block's keys
GGUF_SAMPLING = {"general.sampling.temp": "temperature", "general.sampling.top_p": "top_p",
                 "general.sampling.top_k": "top_k", "general.sampling.min_p": "min_p",
                 "general.sampling.penalty_repeat": "repetition_penalty",
                 "general.sampling.penalty_last_n": "penalty_last_n"}


def gguf_sampling(kv: dict) -> dict:
    """The sampling defaults a GGUF header declares (general.sampling.*), as the meta "sampling" block's keys; a value
    the server would refuse (serve/config.py sampling_defaults_from_config) is left out."""
    out = {}
    for key, name in GGUF_SAMPLING.items():
        v = (kv or {}).get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        if name in ("top_k", "penalty_last_n"):
            if v != int(v) or (name == "top_k" and not 1 <= v <= 64) or (name == "penalty_last_n" and v < 0):
                continue
            out[name] = int(v)
            continue
        if (name == "temperature" and v < 0) or (name == "top_p" and not 0 < v <= 1) or \
                (name == "min_p" and not 0 <= v <= 1) or (name == "repetition_penalty" and v <= 0):
            continue
        out[name] = round(float(v), 6)                 # an f32 in the header: 0.95 reads 0.949999988079071
    return out


def meta_sampling(meta: dict) -> tuple[dict, str]:
    """(a model file's sampling defaults, their source). A file whose meta names its sampling_source has the block
    as written, or without a block the general.sampling.* keys of its gguf_kv. An older file's block was a fixed
    fallback: the source GGUF's own general.sampling.* keys, kept in the meta's copy of that header (gguf_kv), win
    over it."""
    block = dict(meta.get("sampling") or {}) if isinstance(meta.get("sampling"), dict) else {}
    found = gguf_sampling(meta.get("gguf_kv") if isinstance(meta.get("gguf_kv"), dict) else {})
    if meta.get("sampling_source"):
        return block or found, str(meta["sampling_source"])
    return ({**block, **found}, "gguf") if found else (block, "file")


def _align(n: int) -> int:
    return (n + SECTION_ALIGN - 1) // SECTION_ALIGN * SECTION_ALIGN


class Stream:
    """A part of `add_parts` produced on the fly: `size` bytes yielded by the iterable `chunks`."""

    def __init__(self, size: int, chunks):
        self.size, self.chunks = size, chunks


class ModelWriter:
    """Sections are appended in order; the header and table are written by close()."""

    def __init__(self, path: str, *, exclusive: bool = False):
        self.path = path
        self.f = open(path, "xb" if exclusive else "wb")
        try:
            self.f.write(b"\0" * HEADER_BYTES)
        except BaseException:
            self.f.close()
            raise
        self.entries: list[tuple[str, int, int, bytes]] = []

    def _start(self, name: str) -> int:
        if len(name.encode()) >= 64:
            raise ValueError(f"section name too long: {name}")
        if any(e[0] == name for e in self.entries):
            raise ValueError(f"duplicate section: {name}")
        if len(self.entries) >= MAX_SECTIONS:
            raise ValueError("too many sections")
        off = _align(self.f.tell())
        self.f.write(b"\0" * (off - self.f.tell()))
        return off

    def add_bytes(self, name: str, data: bytes) -> None:
        off = self._start(name)
        self.f.write(data)
        self.entries.append((name, off, len(data), hashlib.sha256(data).digest()))

    def add_file(self, name: str, src: str, offset: int = 0, size: int | None = None) -> None:
        """Copy `size` bytes of `src` from `offset` (the whole rest of the file by default)."""
        off = self._start(name)
        h = hashlib.sha256()
        left = (os.path.getsize(src) - offset) if size is None else size
        n = 0
        with open(src, "rb") as s:
            s.seek(offset)
            while left > 0:
                b = s.read(min(COPY_CHUNK, left))
                if not b:
                    raise IOError(f"{src}: short read")
                h.update(b)
                self.f.write(b)
                left -= len(b)
                n += len(b)
        self.entries.append((name, off, n, h.digest()))

    def add_chunks(self, name: str, chunks) -> int:
        """One section from an iterator of byte chunks (streamed, hashed as written).  Returns its size."""
        off = self._start(name)
        h = hashlib.sha256()
        n = 0
        for b in chunks:
            h.update(b)
            self.f.write(b)
            n += len(b)
        self.entries.append((name, off, n, h.digest()))
        return n

    def add_parts(self, name: str, parts, align: int = TENSOR_ALIGN) -> list[int]:
        """One section of several parts, each at a multiple of `align` (zero padded). A part is bytes, a Stream or
        (src_path, offset, size); returns each part's offset. The hash covers the whole section."""
        off = self._start(name)
        h = hashlib.sha256()
        pos, offsets = 0, []

        def put(b: bytes) -> None:
            nonlocal pos
            h.update(b)
            self.f.write(b)
            pos += len(b)

        for part in parts:
            pad = (-pos) % align
            if pad:
                put(b"\0" * pad)
            offsets.append(pos)
            if isinstance(part, (bytes, bytearray)):
                put(bytes(part))
                continue
            if isinstance(part, Stream):
                n0 = pos
                for b in part.chunks:
                    put(b)
                if pos - n0 != part.size:
                    raise IOError(f"stream part: {pos - n0} bytes, expected {part.size}")
                continue
            src, o, size = part
            left = size
            with open(src, "rb") as s:
                s.seek(o)
                while left > 0:
                    b = s.read(min(COPY_CHUNK, left))
                    if not b:
                        raise IOError(f"{src}: short read")
                    put(b)
                    left -= len(b)
        self.entries.append((name, off, pos, h.digest()))
        return offsets

    def close(self) -> None:
        end = self.f.tell()
        self.f.seek(0)
        self.f.write(HEADER.pack(MAGIC, VERSION, len(self.entries), end, b"\0" * 40))
        for name, off, n, digest in self.entries:
            self.f.write(ENTRY.pack(name.encode(), off, n, digest, b"\0" * 16))
        self.f.close()


def _sync(f) -> None:
    f.flush()
    os.fsync(f.fileno())


def _write_zeros(f, n: int) -> None:
    while n > 0:
        k = min(COPY_CHUNK, n)
        f.write(b"\0" * k)
        n -= k


def append_section(path: str, name: str, src: str, new_meta: bytes, undo_dir: str) -> None:
    """Adds a section to a file without moving or changing any other: the section and `new_meta` go past the file's end,
    then one write replaces the header and table, then the old meta's bytes, now a gap, are zeroed. Until that one write the
    file reads as it did. `undo_dir` (new) keeps what undo_append restores."""
    m = ModelFile(path)
    if name in m.sections or len(name.encode()) >= 64:
        raise ValueError(f"{path}: cannot add a section named {name}")
    if not os.path.isfile(src):
        raise FileNotFoundError(src)
    with open(path, "r+b") as f:
        head = f.read(HEADER_BYTES)
        magic, version, n, file_bytes, reserved = HEADER.unpack_from(head, 0)
        if n + 1 > MAX_SECTIONS:
            raise ValueError(f"{path}: the section table is full")
        if os.path.getsize(path) != file_bytes:
            raise ValueError(f"{path}: {os.path.getsize(path)} bytes, its table says {file_bytes}")
        if not m.verify("meta"):
            raise ValueError(f"{path}: its meta section does not match its hash")
        old_off, old_size = m.section("meta")
        os.makedirs(undo_dir)
        with open(os.path.join(undo_dir, "header.bin"), "wb") as u:
            u.write(head)
            _sync(u)
        with open(os.path.join(undo_dir, "meta.bin"), "wb") as u:
            u.write(m.read("meta"))
            _sync(u)

        committed = False
        header_touched = False
        try:
            off = _align(file_bytes)
            f.seek(file_bytes)
            _write_zeros(f, off - file_bytes)
            h = hashlib.sha256()
            size = 0
            with open(src, "rb") as s:
                while b := s.read(COPY_CHUNK):
                    h.update(b)
                    f.write(b)
                    size += len(b)
            meta_off = _align(off + size)
            _write_zeros(f, meta_off - (off + size))
            f.write(new_meta)
            end = meta_off + len(new_meta)
            _sync(f)

            table = [(k, v[0], v[1], v[2]) for k, v in m.sections.items() if k != "meta"]
            table += [(name, off, size, h.digest()), ("meta", meta_off, len(new_meta), hashlib.sha256(new_meta).digest())]
            new_head = HEADER.pack(magic, version, len(table), end, reserved)
            new_head += b"".join(ENTRY.pack(k.encode(), o, b, d, b"\0" * 16) for k, o, b, d in table)
            header_touched = True
            f.seek(0)
            f.write(new_head + b"\0" * (HEADER_BYTES - len(new_head)))
            _sync(f)
            committed = True
        except BaseException:
            if not committed:
                try:
                    if header_touched:
                        f.seek(0)
                        f.write(head)
                    f.truncate(file_bytes)
                    _sync(f)
                except OSError:
                    pass
            raise

        f.seek(old_off)
        _write_zeros(f, old_size)
        _sync(f)


def undo_append(path: str, undo_dir: str) -> None:
    """Restores the file append_section changed, bit for bit."""
    with open(os.path.join(undo_dir, "header.bin"), "rb") as u:
        head = u.read()
    with open(os.path.join(undo_dir, "meta.bin"), "rb") as u:
        old_meta = u.read()
    if len(head) != HEADER_BYTES:
        raise ValueError(f"{undo_dir}: not what append_section kept")
    magic, version, n, file_bytes, _ = HEADER.unpack_from(head, 0)
    if magic != MAGIC or version != VERSION or n > MAX_SECTIONS:
        raise ValueError(f"{undo_dir}: not what append_section kept")
    old_sections: dict[str, tuple[int, int, bytes]] = {}
    for i in range(n):
        raw_name, off, size, digest, _ = ENTRY.unpack_from(head, HEADER.size + i * ENTRY.size)
        old_sections[raw_name.rstrip(b"\0").decode()] = (off, size, digest)
    if "meta" not in old_sections:
        raise ValueError(f"{undo_dir}: not what append_section kept")
    old_off, old_size, old_digest = old_sections["meta"]
    if old_off + old_size > file_bytes or len(old_meta) != old_size or hashlib.sha256(old_meta).digest() != old_digest:
        raise ValueError(f"{undo_dir}: meta.bin does not match header.bin")
    cur = ModelFile(path)
    for k, v in old_sections.items():
        if k != "meta" and cur.sections.get(k) != v:
            raise ValueError(f"{path}: does not match {undo_dir} (section {k})")
    if cur.sections != old_sections:
        if len(cur.sections) != len(old_sections) + 1 or "meta" not in cur.sections or cur.section("meta")[0] < file_bytes:
            raise ValueError(f"{path}: does not match {undo_dir}")
    if os.path.getsize(path) < file_bytes:
        raise ValueError(f"{path}: shorter than {undo_dir}'s recorded size ({file_bytes})")
    with open(path, "r+b") as f:
        f.seek(old_off)
        f.write(old_meta)
        _sync(f)
        f.seek(0)
        f.write(head)
        _sync(f)
        f.truncate(file_bytes)
        _sync(f)


class ModelFile:
    def __init__(self, path: str, versions: tuple[int, ...] = (VERSION,)):
        self.path = path
        with open(path, "rb") as f:
            head = f.read(HEADER_BYTES)
        magic, version, n, file_bytes, _ = HEADER.unpack_from(head, 0)
        if magic != MAGIC:
            raise ValueError(f"{path}: not a .basalt model file")
        if version not in versions:
            hint = f"; upgrade it with {MIGRATION}" if version < VERSION else ""
            raise ValueError(f"{path}: .basalt version {version}, this build reads version {VERSION}{hint}")
        self.version = version
        if os.path.getsize(path) < file_bytes:
            raise ValueError(f"{path}: truncated ({os.path.getsize(path)} of {file_bytes} bytes)")
        self.sections: dict[str, tuple[int, int, bytes]] = {}
        for i in range(n):
            name, off, size, digest, _ = ENTRY.unpack_from(head, HEADER.size + i * ENTRY.size)
            self.sections[name.rstrip(b"\0").decode()] = (off, size, digest)

    def names(self) -> list[str]:
        return list(self.sections)

    def section(self, name: str) -> tuple[int, int]:
        off, size, _ = self.sections[name]
        return off, size

    def read(self, name: str) -> bytes:
        off, size = self.section(name)
        with open(self.path, "rb") as f:
            f.seek(off)
            return f.read(size)

    def verify(self, name: str, progress=None, buffer: bytearray | None = None) -> bool:
        """The section's SHA-256 against the table, read through one reused 16 MiB buffer (a new 64 MiB bytes object
        per read could fail with MemoryError on a machine short of commit, and churned the allocator). `progress(n)`
        is called with the bytes of each read; `buffer` lets several sections share one buffer."""
        off, size, digest = self.sections[name]
        h = hashlib.sha256()
        view = memoryview(buffer if buffer is not None else bytearray(VERIFY_CHUNK))
        with open(self.path, "rb", buffering=0) as f:
            f.seek(off)
            left = size
            while left > 0:
                n = f.readinto(view[:min(len(view), left)])
                if not n:
                    return False
                h.update(view[:n])
                left -= n
                if progress is not None:
                    progress(n)
        return h.digest() == digest


PROFILE_HEADER = struct.Struct("<5I")         # version, n_layer, n_expert, slots, n_pairs (tools/convert/model_sections.py)
STRATA_PROFILE_MAGIC = b"STRP"                 # Strata's data/expert-profile.bin: the same layout after these 4 bytes


def check_profile(blob: bytes, n_layer: int | None = None, n_expert: int | None = None) -> bytes:
    """An expert profile as the `profile` section stores it, checked: ValueError says what is wrong. A Strata profile
    (STRP + the same layout) is accepted and returned without its magic. Every pair is in range and ranked once, and
    the rank table agrees with the ranked list."""
    if blob[:4] == STRATA_PROFILE_MAGIC:
        blob = blob[4:]
    if len(blob) < PROFILE_HEADER.size:
        raise ValueError("profile: too short to hold a header")
    _, nl, ne, slots, n = PROFILE_HEADER.unpack_from(blob, 0)
    if (n_layer is not None and nl != n_layer) or (n_expert is not None and ne != n_expert):
        raise ValueError(f"profile: {nl}x{ne}, but the model is {n_layer}x{n_expert}")
    if n > slots:
        raise ValueError("profile: more ranked pairs than slots")
    want = PROFILE_HEADER.size + 4 * n + 4 * nl * ne
    if len(blob) != want:
        raise ValueError(f"profile: {len(blob)} bytes, expected {want} for {n} pairs of {nl}x{ne}")
    pairs = struct.unpack_from(f"<{2 * n}H", blob, PROFILE_HEADER.size)
    table = struct.unpack_from(f"<{nl * ne}i", blob, PROFILE_HEADER.size + 4 * n)
    seen = set()
    for r in range(n):
        layer, e = pairs[2 * r], pairs[2 * r + 1]
        if layer >= nl or e >= ne:
            raise ValueError(f"profile: pair {r} is (layer {layer}, expert {e}), out of range")
        if (layer, e) in seen:
            raise ValueError(f"profile: (layer {layer}, expert {e}) is ranked twice")
        seen.add((layer, e))
        if table[layer * ne + e] != r:
            raise ValueError(f"profile: the rank table says {table[layer * ne + e]} for pair {r}")
    if sum(1 for x in table if x != -1) != n:
        raise ValueError("profile: the rank table ranks pairs the list does not")
    return blob


def set_profile(path: str, profile: bytes, backup: str | None = None) -> dict:
    """Replace the `profile` section of a .basalt in place: the new profile (checked against the old one's geometry)
    must have the old one's size, so nothing else moves and the meta's description of it stays true. The old bytes go
    to `backup` first (default: PATH.profile-<old sha256 prefix>.bin, a profile this command takes back). The section
    is written, then its SHA-256 in the table; both are read back and checked."""
    m = ModelFile(path)
    if "profile" not in m.sections:
        raise ValueError(f"{path}: no profile section (convert again with --profile)")
    off, size, old_digest = m.sections["profile"]
    old = m.read("profile")
    if hashlib.sha256(old).digest() != old_digest:
        raise ValueError(f"{path}: the profile section does not match its SHA-256 now; restore it first")
    _, nl, ne, _, _ = PROFILE_HEADER.unpack_from(old, 0)
    new = check_profile(profile, nl, ne)
    if len(new) != size:
        raise ValueError(f"profile: {len(new)} bytes, the section holds {size}: convert again with --profile")
    digest = hashlib.sha256(new).digest()
    if digest == old_digest:
        return {"changed": False, "backup": None, "sha256": digest.hex()}
    backup = backup or f"{path}.profile-{old_digest.hex()[:16]}.bin"
    if not os.path.exists(backup):
        with open(backup, "wb") as f:
            f.write(old)
    with open(backup, "rb") as f:
        kept = f.read()
    if kept != old:
        raise ValueError(f"{backup} exists and is not this file's profile")
    index = list(m.sections).index("profile")
    entry_at = HEADER.size + index * ENTRY.size
    with open(path, "r+b") as f:
        f.seek(entry_at)
        name, e_off, e_size, e_digest, _ = ENTRY.unpack(f.read(ENTRY.size))
        if name.rstrip(b"\0") != b"profile" or (e_off, e_size, e_digest) != (off, size, old_digest):
            raise ValueError(f"{path}: the section table changed while it was read")
        f.seek(off)
        f.write(new)
        f.flush()
        os.fsync(f.fileno())
        f.seek(entry_at + 64 + 8 + 8)                  # name, offset, bytes, then the digest
        f.write(digest)
        f.flush()
        os.fsync(f.fileno())
    after = ModelFile(path)
    if after.read("profile") != new or not after.verify("profile"):
        raise ValueError(f"{path}: the profile did not read back; the old one is in {backup}")
    return {"changed": True, "backup": backup, "sha256": digest.hex(), "old_sha256": old_digest.hex()}


def main(argv=None) -> int:
    """python tools/model_file.py verify FILE: every section's SHA-256 against the table, through one reused 16 MiB
    buffer. Prints `progress DONE TOTAL` about every GiB, one line per section and a last JSON line; exit 0 when all
    match, 3 when a section does not, 2 when the file cannot be read.

    python tools/model_file.py set-profile FILE PROFILE [--backup PATH]: replace the expert profile in place
    (set_profile; a Strata data/expert-profile.bin is accepted); one JSON line, exit 2 when refused."""
    import argparse
    import json
    import sys
    ap = argparse.ArgumentParser(prog="python tools/model_file.py")
    ap.add_argument("cmd", choices=["verify", "set-profile"])
    ap.add_argument("file")
    ap.add_argument("profile", nargs="?", help="set-profile: the expert profile file")
    ap.add_argument("--backup", help="set-profile: where the old profile goes (default: FILE.profile-<sha>.bin)")
    a = ap.parse_args(argv)
    if a.cmd == "set-profile":
        if not a.profile:
            ap.error("set-profile needs the profile file")
        try:
            with open(a.profile, "rb") as f:
                out = set_profile(a.file, f.read(), a.backup)
        except (OSError, ValueError) as e:
            print(json.dumps({"ok": False, "error": str(e)}), flush=True)
            return 2
        print(json.dumps({"ok": True, **out}), flush=True)
        return 0
    try:
        m = ModelFile(a.file)
    except (OSError, ValueError) as e:
        print(f"error: {e}", flush=True)
        print(json.dumps({"ok": False, "error": str(e)}), flush=True)
        return 2
    total = sum(size for _, size, _ in m.sections.values())
    done, shown = 0, 0
    buf = bytearray(VERIFY_CHUNK)

    def tick(n):
        nonlocal done, shown
        done += n
        if done - shown >= 1 << 30 or done == total:
            shown = done
            print(f"progress {done} {total}", flush=True)

    bad = []
    for name in m.names():
        try:
            ok = m.verify(name, tick, buf)
        except OSError as e:
            print(f"error: {name}: {e}", flush=True)
            ok = False
        print(f"{'ok ' if ok else 'BAD'} {name}", flush=True)
        if not ok:
            bad.append(name)
    print(f"progress {total} {total}", flush=True)
    print(json.dumps({"ok": not bad, "bad": bad, "sections": len(m.sections), "bytes": total}), flush=True)
    return 0 if not bad else 3


if __name__ == "__main__":
    raise SystemExit(main())
