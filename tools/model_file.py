"""Read and write the .basalt model file (the layout in include/basalt/core/model_format.hpp).

    w = ModelWriter(path)
    w.add_bytes("meta", json_bytes)
    w.add_file("experts", "/path/experts.bin")        # streamed and hashed while copied
    w.add_chunks("dense", chunk_iterator)             # streamed
    w.close()

    m = ModelFile(path)                               # versions 2 and 3; versions=(1,) for the migration's input
    m.names(); m.section("meta") -> (offset, bytes); m.read("meta") -> bytes; m.verify("dense") -> bool
    m.at("dense") -> (file, offset, bytes)            # the file of the part that holds the section

A pack too large for one file comes in parts, NAME-01.basalt, NAME-02.basalt, ...; ModelFile takes part 1 and finds the
others beside it. `offset` is inside the section's own part file. plan_parts / split_in_place / resplit cut a pack into
parts at section boundaries (tools/resplit.py is their command).

    python tools/model_file.py verify FILE.basalt      # every section, with progress lines (exit 3: a bad one)
    python tools/model_file.py set-profile FILE.basalt PROFILE [--backup PATH]
                                                       # replace the expert profile in place (same size), see set_profile

    append_section(path, "name", "/path/source", new_meta, undo_dir)   # no other section moves or changes
    undo_append(path, undo_dir)
"""
from __future__ import annotations

import hashlib
import json
import os
import struct

MAGIC = b"BASALTMF"
VERSION = 3                                    # what a writer writes for a pack in parts
LEGACY_VERSION = 2                             # what a writer writes for a pack of one file
MIGRATION = "tools/migrations/basalt_v1_to_v2.py"
SECTION_ALIGN = 2 << 20
HEADER_BYTES = 64 << 10
TENSOR_ALIGN = 4096                            # inside the `gguf` section
HEADER = struct.Struct("<8sIIQBB6s32s")       # 64 bytes: magic, version, n_sections, file_bytes, part, extra_parts, -, pack_id
ENTRY = struct.Struct("<64sQQ32sB15s")        # 128 bytes: name, offset, bytes, sha256, part, -
PART = struct.Struct("<Q32s")                 # 40 bytes, part 1 only, after the section table: a later part's size and pack_id
MAX_SECTIONS = (HEADER_BYTES - HEADER.size) // ENTRY.size
MAX_PARTS = 99                                 # two digits in the file names
FIRST_SUFFIX = "-01.basalt"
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


def part_path(first: str, index: int) -> str:
    """The file of part `index` (from 0) of the pack whose first part is `first`: its trailing -01 becomes -02, -03, ..."""
    if not first.endswith(FIRST_SUFFIX):
        raise ValueError(f"{os.path.basename(first)}: not named -01")
    return f"{first[:-len(FIRST_SUFFIX)]}-{index + 1:02d}.basalt"


def pack_id_of(table: list[tuple[str, int, int, int, bytes]]) -> bytes:
    """The identity of a pack across its parts: the SHA-256 of its section table (name, part, offset, bytes, sha256)."""
    h = hashlib.sha256()
    for name, part, off, size, digest in table:
        h.update(name.encode() + b"\0" + struct.pack("<BQQ", part, off, size) + digest)
    return h.digest()


def build_header(part: int, extra_parts: int, pack_id: bytes, file_bytes: int,
                 table: list[tuple[str, int, int, int, bytes]], later: list[int] = (), version: int | None = None) -> bytes:
    """The 64 KiB header of one file: `table` is (name, part, offset, bytes, sha256) of the sections it lists (every one
    in part 1, its own in a later part); `later` the sizes of parts 2.. (part 1 only). A pack of one file is version 2,
    byte for byte as before parts existed, so older engines read it; a pack in parts is version 3 in every file."""
    if len(table) > MAX_SECTIONS or HEADER.size + len(table) * ENTRY.size + len(later) * PART.size > HEADER_BYTES:
        raise ValueError("too many sections")
    head = HEADER.pack(MAGIC, (VERSION if extra_parts else LEGACY_VERSION) if version is None else version, len(table), file_bytes, part, extra_parts, b"\0" * 6, pack_id)
    head += b"".join(ENTRY.pack(n.encode(), o, b, d, pt, b"\0" * 15) for n, pt, o, b, d in table)
    head += b"".join(PART.pack(n, pack_id) for n in later)
    return head + b"\0" * (HEADER_BYTES - len(head))


class ModelWriter:
    """Sections are appended in order; the header and table are written by close().
    `section_limit` (bytes, class attribute) refuses a section larger than one part may hold, naming it."""

    section_limit: int | None = None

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
        self._check(name, len(data))
        self.entries.append((name, off, len(data), hashlib.sha256(data).digest()))

    def _check(self, name: str, size: int) -> None:
        if self.section_limit is not None and _align(HEADER_BYTES) + size > self.section_limit:
            raise ValueError(f"section {name}: {size} bytes, more than a part may hold")

    def add_file(self, name: str, src: str, offset: int = 0, size: int | None = None) -> None:
        """Copy `size` bytes of `src` from `offset` (the whole rest of the file by default)."""
        off = self._start(name)
        h = hashlib.sha256()
        left = (os.path.getsize(src) - offset) if size is None else size
        self._check(name, left)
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
        self._check(name, n)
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
        self._check(name, pos)
        self.entries.append((name, off, pos, h.digest()))
        return offsets

    def close(self) -> None:
        end = self.f.tell()
        self.f.seek(0)
        self.f.write(build_header(0, 0, b"\0" * 32, end, [(n, 0, o, b, d) for n, o, b, d in self.entries]))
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
    if len(m.parts) > 1:
        raise ValueError(f"{path}: a pack of several parts takes no new section; join it first (tools/resplit.py)")
    if name in m.sections or len(name.encode()) >= 64:
        raise ValueError(f"{path}: cannot add a section named {name}")
    if not os.path.isfile(src):
        raise FileNotFoundError(src)
    with open(path, "r+b") as f:
        head = f.read(HEADER_BYTES)
        magic, version, n, file_bytes, _part, _extra, _, _pid = HEADER.unpack_from(head, 0)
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

            table = [(k, 0, v[0], v[1], v[2]) for k, v in m.sections.items() if k != "meta"]
            table += [(name, 0, off, size, h.digest()),
                      ("meta", 0, meta_off, len(new_meta), hashlib.sha256(new_meta).digest())]
            new_head = build_header(0, 0, b"\0" * 32, end, table, version=version)
            header_touched = True
            f.seek(0)
            f.write(new_head)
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
    magic, version, n, file_bytes, *_rest = HEADER.unpack_from(head, 0)
    if magic != MAGIC or version not in (LEGACY_VERSION, VERSION) or n > MAX_SECTIONS:
        raise ValueError(f"{undo_dir}: not what append_section kept")
    old_sections: dict[str, tuple[int, int, bytes]] = {}
    for i in range(n):
        raw_name, off, size, digest, *_rest = ENTRY.unpack_from(head, HEADER.size + i * ENTRY.size)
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


def _read_head(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read(HEADER_BYTES)


class ModelFile:
    """A pack: `path` is its file, or its part 1 (NAME-01.basalt) when it comes in parts. `sections` maps each name to
    (offset inside its part's file, bytes, sha256); `parts` lists the files, `part_of` the index of each section's."""

    def __init__(self, path: str, versions: tuple[int, ...] = (LEGACY_VERSION, VERSION), one_file: bool = False):
        """`one_file`: for a caller that reads `section()` offsets of `path` itself; a pack of parts is refused."""
        self.path = path
        label = os.path.basename(path)
        head = _read_head(path)
        magic, version, n, file_bytes, part, extra, _, pack_id = HEADER.unpack_from(head, 0)
        if magic != MAGIC:
            raise ValueError(f"{path}: not a .basalt model file")
        if version not in versions:
            hint = f"; upgrade it with {MIGRATION}" if version < LEGACY_VERSION else ""
            raise ValueError(f"{path}: .basalt version {version}, this build reads versions {LEGACY_VERSION} and {VERSION}{hint}")
        if part != 0:
            raise ValueError(f"{label}: not part 1")
        if version == LEGACY_VERSION and extra:
            raise ValueError(f"{path}: version {version} has no parts")
        self.version = version
        if one_file and extra:
            raise ValueError(f"{label}: this tool reads one file, not parts; join it first (tools/resplit.py)")
        if os.path.getsize(path) < file_bytes:
            raise ValueError(f"{path}: truncated ({os.path.getsize(path)} of {file_bytes} bytes)")
        self.parts = [path]
        self.part_bytes = [file_bytes]
        for i in range(1, extra + 1):
            size, pid = PART.unpack_from(head, HEADER.size + n * ENTRY.size + (i - 1) * PART.size)
            where = part_path(path, i)
            name = os.path.basename(where)
            if not os.path.exists(where):
                raise ValueError(f"{name}: missing")
            if os.path.getsize(where) < HEADER_BYTES:
                raise ValueError(f"{name}: not this pack")
            h = HEADER.unpack_from(_read_head(where), 0)
            if h[0] != MAGIC or h[1] != VERSION or h[4] != i or h[5] != extra or h[7] != pack_id or pid != pack_id \
                    or h[3] != size:
                raise ValueError(f"{name}: not this pack")
            if os.path.getsize(where) < size:
                raise ValueError(f"{name}: truncated")
            self.parts.append(where)
            self.part_bytes.append(size)
        self.pack_id = pack_id
        self.sections: dict[str, tuple[int, int, bytes]] = {}
        self.part_of: dict[str, int] = {}
        for i in range(n):
            name, off, size, digest, pt, _ = ENTRY.unpack_from(head, HEADER.size + i * ENTRY.size)
            name = name.rstrip(b"\0").decode()
            if pt > extra:
                raise ValueError(f"{path}: section {name} names a part the pack does not have")
            self.sections[name] = (off, size, digest)
            self.part_of[name] = pt

    @property
    def total_bytes(self) -> int:
        """The size of every part together."""
        return sum(self.part_bytes)

    def names(self) -> list[str]:
        return list(self.sections)

    def section(self, name: str) -> tuple[int, int]:
        off, size, _ = self.sections[name]
        return off, size

    def at(self, name: str) -> tuple[str, int, int]:
        """(the part file that holds the section, its offset in that file, its bytes)."""
        off, size, _ = self.sections[name]
        return self.parts[self.part_of[name]], off, size

    def read(self, name: str) -> bytes:
        path, off, size = self.at(name)
        with open(path, "rb") as f:
            f.seek(off)
            return f.read(size)

    def verify(self, name: str, progress=None, buffer: bytearray | None = None) -> bool:
        """The section's SHA-256 against the table, read through one reused 16 MiB buffer (a new 64 MiB bytes object
        per read could fail with MemoryError on a machine short of commit, and churned the allocator). `progress(n)`
        is called with the bytes of each read; `buffer` lets several sections share one buffer."""
        path, off, size = self.at(name)
        digest = self.sections[name][2]
        h = hashlib.sha256()
        view = memoryview(buffer if buffer is not None else bytearray(VERIFY_CHUNK))
        with open(path, "rb", buffering=0) as f:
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


# ---------------------------------------------------------------------------------------------------------------- parts

def stem_of(path: str) -> str:
    """The pack's name without its part number and extension: DeepSeek-V4.1-Flash-1214-01.basalt -> DeepSeek-V4.1-Flash-1214."""
    name = os.path.basename(path)
    if name.endswith(FIRST_SUFFIX):
        return name[:-len(FIRST_SUFFIX)]
    if name.endswith(".basalt"):
        return name[:-len(".basalt")]
    return name


def glue_names(meta: bytes, names) -> set[str]:
    """The sections that must share a part: `gguf` and every section a tensor of meta.tensors lives in (the engine reads
    them through one GGUF view of one file)."""
    tensors = json.loads(meta).get("tensors") or {}
    group = {"gguf"} | {t["section"] for t in tensors.values() if isinstance(t, dict) and isinstance(t.get("section"), str)}
    group &= set(names)
    return group if len(group) > 1 else set()


def _end_after(pos: int, sizes) -> int:
    for size in sizes:
        pos = _align(pos) + size
    return pos


def plan_parts(sections: list[tuple[str, int]], limit: int, glue=frozenset()) -> list[list[str]]:
    """Packs `sections` ((name, bytes) in file order) greedily into parts of at most `limit` bytes each (a part is its
    header and its sections at 2 MiB multiples). The sections of `glue` count as one. One that cannot fit a part alone
    is an error naming it. Returns the section names of each part."""
    atoms: list[list[tuple[str, int]]] = []
    glued = None
    for name, size in sections:
        if name in glue:
            if glued is not None:
                atoms[glued].append((name, size))
                continue
            glued = len(atoms)
        atoms.append([(name, size)])
    parts: list[list[str]] = []
    cur: list[str] = []
    pos = HEADER_BYTES
    for atom in atoms:
        sizes = [s for _, s in atom]
        label = " + ".join(n for n, _ in atom)
        if _end_after(HEADER_BYTES, sizes) > limit:
            raise ValueError(f"section {label}: {sum(sizes)} bytes, more than a part of {limit} bytes may hold")
        if cur and _end_after(pos, sizes) > limit:
            parts.append(cur)
            cur, pos = [], HEADER_BYTES
        cur += [n for n, _ in atom]
        pos = _end_after(pos, sizes)
    parts.append(cur)
    if len(parts) > MAX_PARTS:
        raise ValueError(f"{len(parts)} parts, at most {MAX_PARTS}: raise the part size")
    return parts


class PartPlan:
    """Where each section goes when a pack with sections `info` ({name: (bytes, sha256)}, in table order) is cut as
    `plan` says: `where[name]` = (part, offset), `sizes` = each part's file size, and the headers."""

    def __init__(self, info: dict[str, tuple[int, bytes]], plan: list[list[str]]):
        self.plan = plan
        self.where: dict[str, tuple[int, int]] = {}
        self.sizes: list[int] = []
        for k, names in enumerate(plan):
            pos = HEADER_BYTES
            for n in names:
                off = _align(pos)
                self.where[n] = (k, off)
                pos = off + info[n][0]
            self.sizes.append(pos)
        self.table = [(n, self.where[n][0], self.where[n][1], info[n][0], info[n][1]) for n in info]
        self.pack_id = pack_id_of(self.table) if len(plan) > 1 else b"\0" * 32

    def header(self, k: int) -> bytes:
        own = [e for e in self.table if e[1] == k]
        own.sort(key=lambda e: e[2])
        if k == 0:
            return build_header(0, len(self.plan) - 1, self.pack_id, self.sizes[0], self.table, self.sizes[1:])
        return build_header(k, len(self.plan) - 1, self.pack_id, self.sizes[k], own)

    def paths(self, folder: str, stem: str) -> list[str]:
        if len(self.plan) == 1:
            return [os.path.join(folder, stem + ".basalt")]
        first = os.path.join(folder, stem + FIRST_SUFFIX)
        return [first] + [part_path(first, k) for k in range(1, len(self.plan))]


def _info_of(m: "ModelFile") -> dict[str, tuple[int, bytes]]:
    return {n: (v[1], v[2]) for n, v in m.sections.items()}


def resplit(src: str, out_dir: str, limit: int) -> list[str]:
    """Writes the pack at `src` (one file or part 1) as a pack of parts of at most `limit` bytes in `out_dir`, a plain
    NAME.basalt when it fits one file. Every section arrives byte for byte and is checked against its hash on the way.
    Nothing existing is overwritten; what a failure wrote is removed. Returns the files."""
    m = ModelFile(src)
    plan = PartPlan(_info_of(m), plan_parts([(n, v[1]) for n, v in m.sections.items()], limit,
                                            glue_names(m.read("meta"), m.sections) if "meta" in m.sections else frozenset()))
    paths = plan.paths(out_dir, stem_of(src))
    for p in paths:
        if os.path.exists(p):
            raise FileExistsError(p)
    made: list[str] = []
    try:
        for k, p in enumerate(paths):
            with open(p, "xb") as f:
                made.append(p)
                f.write(b"\0" * HEADER_BYTES)
                for n in plan.plan[k]:
                    path, off, size = m.at(n)
                    f.seek(plan.where[n][1])
                    h = hashlib.sha256()
                    with open(path, "rb") as s:
                        s.seek(off)
                        left = size
                        while left > 0:
                            b = s.read(min(COPY_CHUNK, left))
                            if not b:
                                raise IOError(f"{path}: short read in {n}")
                            h.update(b)
                            f.write(b)
                            left -= len(b)
                    if h.digest() != m.sections[n][2]:
                        raise ValueError(f"{os.path.basename(src)}: section {n} does not match its hash")
                f.truncate(plan.sizes[k])
                f.seek(0)
                f.write(plan.header(k))
                _sync(f)
    except BaseException:
        for p in made:
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    return paths


def _read_at(f, off: int, n: int) -> bytes:
    """`n` bytes at `off` of the unbuffered binary file `f` (it is used by one thread)."""
    f.seek(off)
    out = bytearray()
    while len(out) < n:
        b = f.read(n - len(out))
        if not b:
            break
        out += b
    return bytes(out)


def _chunk_read_back(path: str, off: int, n: int, buf) -> bytes:
    """`n` bytes at `off` (a multiple of 4096) of `path`, which the caller has already fsynced, read through a fresh
    handle. The guarantee that they come from the disk and not the page cache depends on the platform. Where the OS has
    O_DIRECT (Linux) the read bypasses the cache and `buf` (page-aligned, a multiple of 4096 bytes) receives it.
    Elsewhere (Windows, macOS) Python has no uncached open: the fsync (FlushFileBuffers, F_FULLFSYNC) has made the
    data durable, and the read is served by the OS cache, which holds what the write put there and so catches a
    wrong write but not a disk that returns other bytes than it stored."""
    flag = getattr(os, "O_DIRECT", 0)
    if not flag:
        with open(path, "rb", buffering=0) as f:
            return _read_at(f, off, n)
    fd = os.open(path, os.O_RDONLY | flag)
    with os.fdopen(fd, "rb", buffering=0) as f:
        f.seek(off)
        want = (n + 4095) // 4096 * 4096
        got = f.readinto(memoryview(buf)[:want])
        return bytes(memoryview(buf)[:min(got or 0, n)])


def _sync_dir(folder: str) -> None:
    """Makes a rename in `folder` durable. Windows has no directory handle to fsync; NTFS journals the rename."""
    if os.name == "nt":
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def split_in_place(path: str, limit: int, chunk: int = 256 << 20) -> list[str]:
    """Cuts the one-file pack at `path` into parts of at most `limit` bytes without a second copy of it: the sections
    of the later parts move out of the file's tail into their new files, chunk by chunk, and each chunk is read back
    from the disk and compared before the file is shortened past it. The head of the file stays where it is as part 1.
    A crash loses nothing: the journal NAME.split keeps what resumes the work (run it again), and a chunk is in the old
    file or in a verified new one. Returns the files. Sections in part 1 must stay at their original offsets."""
    folder = os.path.dirname(os.path.abspath(path))
    stem = stem_of(path)
    first = os.path.join(folder, stem + FIRST_SUFFIX)
    journal = os.path.join(folder, stem + ".split")
    head = _read_head(path)
    magic, version, n, file_bytes, part, extra, _, _pid = HEADER.unpack_from(head, 0)
    if magic != MAGIC or version not in (LEGACY_VERSION, VERSION) or part != 0:
        raise ValueError(f"{path}: not part 1 of a version {VERSION} pack")
    entries = []
    for i in range(n):
        raw, off, size, digest, pt, _ = ENTRY.unpack_from(head, HEADER.size + i * ENTRY.size)
        entries.append((raw.rstrip(b"\0").decode(), off, size, digest, pt))
    info = {e[0]: (e[2], e[3]) for e in entries}
    src_off = {e[0]: e[1] for e in entries}
    if extra > 0:                                # the new header is in: only the rename and the journal are left
        if not os.path.exists(journal):
            raise ValueError(f"{path}: already in parts")
        if path != first:
            os.rename(path, first)
        os.remove(journal)
        return [first] + [part_path(first, k) for k in range(1, extra + 1)]
    if os.path.exists(journal):
        with open(journal) as j:
            state = json.load(j)
        if state["limit"] != limit or state["header"] != head.hex():
            raise ValueError(f"{journal}: belongs to another split of this file")
        glue = set(state["glue"])
    else:
        if os.path.getsize(path) != file_bytes:
            raise ValueError(f"{path}: {os.path.getsize(path)} bytes, its table says {file_bytes}")
        glue = glue_names(ModelFile(path).read("meta"), info) if "meta" in info else set()
    plan = PartPlan(info, plan_parts([(e[0], e[2]) for e in entries], limit, glue))
    if len(plan.plan) == 1:
        if file_bytes > limit:
            raise ValueError(f"{path}: pack is {file_bytes} bytes, above the {limit}-byte limit. Use tools/resplit.py --out")
        return [path]
    paths = plan.paths(folder, stem)
    head_end = max((src_off[n_] + info[n_][0] for n_ in plan.plan[0]), default=HEADER_BYTES)
    moved = [n_ for names in plan.plan[1:] for n_ in names]
    if any(src_off[n_] < head_end for n_ in moved):
        raise ValueError(f"{path}: part 1's sections are not all before the others in the file; use tools/resplit.py --out")
    for name in plan.plan[0]:
        if plan.where[name][1] != src_off[name]:
            raise ValueError(f"{path}: part 1 would move section {name}. Use tools/resplit.py --out")
    if not os.path.exists(journal):
        for p in paths[1:] + ([first] if first != path else []):
            if os.path.exists(p):
                raise FileExistsError(p)
        with open(journal + ".tmp", "w") as j:
            json.dump({"limit": limit, "header": head.hex(), "glue": sorted(glue)}, j)
            _sync(j)
        os.replace(journal + ".tmp", journal)
    for k in range(1, len(paths)):
        if not os.path.exists(paths[k]):
            with open(paths[k], "xb") as f:
                f.write(plan.header(k))
                _sync(f)
        elif _read_head(paths[k]) != plan.header(k):
            raise ValueError(f"{paths[k]}: not what this split wrote")
    import mmap
    buf = mmap.mmap(-1, chunk + 4096)
    src = open(path, "r+b", buffering=0)
    dsts = {}
    try:
        for k in range(1, len(paths)):
            dsts[k] = open(paths[k], "r+b", buffering=0)
        src.seek(0, os.SEEK_END)
        cut = src.tell()
        for name in sorted(moved, key=lambda x: -src_off[x]):
            size = info[name][0]
            k, dst = plan.where[name]
            end = min(size, max(0, cut - src_off[name]))
            while end > 0:
                a = (end - 1) // chunk * chunk
                data = _read_at(src, src_off[name] + a, end - a)
                if len(data) != end - a:
                    raise IOError(f"{path}: short read in {name}")
                dsts[k].seek(dst + a)
                dsts[k].write(data)
                _sync(dsts[k])
                if _chunk_read_back(paths[k], dst + a, len(data), buf) != data:
                    raise IOError(f"{paths[k]}: {name} was not written as read; {path} is not shortened")
                cut = src_off[name] + a
                src.truncate(cut)
                _sync(src)
                end = a
        for k in range(1, len(paths)):
            dsts[k].truncate(plan.sizes[k])
            _sync(dsts[k])
        src.truncate(plan.sizes[0])
        _sync(src)
        src.seek(0)
        src.write(plan.header(0))
        _sync(src)
    finally:
        buf.close()
        src.close()
        for f in dsts.values():
            f.close()
    if path != first:
        os.rename(path, first)
    _sync_dir(folder)
    os.remove(journal)
    return paths


def verify_all(path: str, workers: int = 4) -> list[str]:
    """Reads every section of the pack back against its hash; the names of those that differ."""
    from concurrent.futures import ThreadPoolExecutor
    m = ModelFile(path)
    names = m.names()
    with ThreadPoolExecutor(workers) as ex:
        return [n for n, ok in zip(names, ex.map(m.verify, names)) if not ok]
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
        name, e_off, e_size, e_digest, *_rest = ENTRY.unpack(f.read(ENTRY.size))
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
