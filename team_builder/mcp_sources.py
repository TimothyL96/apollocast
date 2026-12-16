"""Read metadata from an explicitly selected, default-location MCP source."""

import hashlib
import ipaddress
import json
import os
import re
import stat
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit


MAX_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 48
MAX_SERVERS = 256
MAX_TOOLS = 256
MAX_KEY_BYTES = 4096  # Claude keys its local scope by absolute project path.
IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")
IDENTIFIER_BYTES = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
UNAVAILABLE = "This configuration could not be inspected as a supported local file."
NOTICE = "Tool names and status reflect this configuration source. Runtime availability is unverified."


class Source(NamedTuple):
    id: str
    harness: str
    label: str
    scope: str
    format: str


SOURCES = {source.id: source for source in (
    Source("codex-user", "codex", "~/.codex/config.toml", "user", "toml"),
    Source("codex-home", "codex", "$CODEX_HOME/config.toml", "user", "toml"),
    Source("codex-project", "codex", ".codex/config.toml", "project", "toml"),
    Source("claude-user", "claude", "~/.claude.json", "user", "json"),
    Source("claude-local", "claude", "~/.claude.json", "local", "json"),
    Source("claude-project", "claude", ".mcp.json", "project", "json"),
    Source("copilot-user", "copilot", "~/.copilot/mcp-config.json", "user", "json"),
    Source("copilot-project", "copilot", ".mcp.json", "project", "json"),
    Source("copilot-project-github", "copilot", ".github/mcp.json", "project", "json"),
)}


class Unavailable(ValueError):
    pass


def sources(project):
    """List portable source labels without checking existence or reading a file."""
    return [dict(source._asdict()) for source in SOURCES.values() if _offered(project, source)]


def _offered(project, source):
    return ((project is not None or source.scope == "user")
            and (source.id != "codex-home" or "CODEX_HOME" in os.environ))


def _source(project, source_id):
    source = SOURCES.get(source_id) if isinstance(source_id, str) and len(source_id) <= 32 else None
    if source is None or not _offered(project, source):
        raise ValueError("Choose an MCP configuration source from the list")
    return source


def _check_kind(info, kind):
    if not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise Unavailable()


def _windows_open(path):
    # Inspect the path before opening, and verify the kernel's final path before reading.
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    drive_type = kernel.GetDriveTypeW
    drive_type.argtypes = [wintypes.LPCWSTR]
    drive_type.restype = wintypes.UINT
    if drive_type(path.anchor) not in (2, 3, 6):  # Removable, fixed, RAM disk.
        raise Unavailable()
    for parent in reversed(path.parents):
        _check_kind(parent.lstat(), stat.S_ISDIR)
    _check_kind(path.lstat(), stat.S_ISREG)

    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise Unavailable()
    try:
        file_type = kernel.GetFileType
        file_type.argtypes = [wintypes.HANDLE]
        file_type.restype = wintypes.DWORD
        final_path = kernel.GetFinalPathNameByHandleW
        final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        final_path.restype = wintypes.DWORD
        resolved = ctypes.create_unicode_buffer(32768)
        length = final_path(handle, resolved, len(resolved), 0)
        if (file_type(handle) != 1 or not 0 < length < len(resolved)
                or Path(resolved.value) != Path("\\\\?\\" + str(path))):
            raise Unavailable()
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        handle = None  # The file descriptor owns the handle.
        return fd
    finally:
        if handle is not None:
            close = kernel.CloseHandle
            close.argtypes = [wintypes.HANDLE]
            close(handle)


def _open_local(path):
    if not path.is_absolute() or path.anchor.startswith(("//", "\\\\")) or ".." in path.parts:
        raise Unavailable()
    if os.name == "nt":
        if not re.fullmatch(r"[a-zA-Z]:\\", path.anchor) or any(":" in part for part in path.parts[1:]):
            raise Unavailable()
        return _windows_open(path)

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        _check_kind(os.stat(path.name, dir_fd=parent, follow_symlinks=False), stat.S_ISREG)
        return os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)


class Scanner:
    """Scan a byte stream, copying only bounded metadata tokens selected by the caller."""

    def __init__(self, stream):
        self.stream = stream
        self.chunk = b""
        self.position = 0
        self.total = 0

    def peek(self):
        if self.position == len(self.chunk):
            self.chunk = self.stream.read(min(8192, MAX_BYTES - self.total + 1))
            self.total += len(self.chunk)
            self.position = 0
            if self.total > MAX_BYTES:
                raise Unavailable()
        return self.chunk[self.position] if self.chunk else -1

    def take(self):
        byte = self.peek()
        if byte < 0:
            raise Unavailable()
        self.position += 1
        return byte

    def eat(self, byte):
        if self.peek() == byte:
            self.position += 1
            return True
        return False

    def expect(self, byte):
        if not self.eat(byte):
            raise Unavailable()

    def utf8(self, byte, append):
        if byte < 128:
            append(byte)
            return
        if not 194 <= byte <= 244:
            raise Unavailable()
        length = 1 if byte < 224 else 2 if byte < 240 else 3
        append(byte)
        for index in range(length):
            tail = self.take()
            low = {224: 160, 240: 144}.get(byte, 128) if index == 0 else 128
            high = {237: 159, 244: 143}.get(byte, 191) if index == 0 else 191
            if not low <= tail <= high:
                raise Unavailable()
            append(tail)

    def hex_digits(self, count, append):
        for _ in range(count):
            byte = self.take()
            if byte not in b"0123456789abcdefABCDEF":
                raise Unavailable()
            append(byte)


class Token:
    """Capture a selected bit of metadata, or compare raw bytes to a known candidate."""

    def __init__(self, limit=0, expected=None):
        self.raw = bytearray() if limit else None
        self.limit = limit
        self.expected = expected
        self.size = 0

    def append(self, byte):
        if self.expected is not None and (self.size >= len(self.expected) or self.expected[self.size] != byte):
            self.expected = None
        self.size += 1
        if self.raw is not None:
            if self.size > self.limit:
                self.raw = None
            else:
                self.raw.append(byte)

    def matches(self):
        return self.expected is not None and self.size == len(self.expected)


class JsonScanner(Scanner):
    def __init__(self, stream, *, jsonc=False):
        super().__init__(stream)
        self.jsonc = jsonc

    def spaces(self):
        while True:
            if self.peek() in (9, 10, 13, 32):
                self.take()
            elif self.jsonc and self.eat(47):
                if self.eat(47):
                    while self.peek() not in (-1, 10, 13):
                        self.take()
                elif self.eat(42):
                    while True:
                        if self.take() == 42 and self.eat(47):
                            break
                else:
                    raise Unavailable()
            else:
                return

    def string(self, limit=0, expected=None):
        self.expect(34)
        token = Token(limit, expected)
        while not self.eat(34):
            byte = self.take()
            if byte < 32:
                raise Unavailable()
            if byte == 92:
                token.append(byte)
                escape = self.take()
                if escape not in b'"\\/bfnrtu':
                    raise Unavailable()
                token.append(escape)
                if escape == 117:
                    self.hex_digits(4, token.append)
            else:
                self.utf8(byte, token.append)
        if expected is not None:
            return token.matches()
        if token.raw is not None:
            return json.loads(b'"' + token.raw + b'"')

    def array(self, item, depth=0):
        if depth >= MAX_DEPTH:
            raise Unavailable()
        self.expect(91)
        self.spaces()
        if not self.eat(93):
            while True:
                item()
                self.spaces()
                if self.eat(93):
                    return
                self.expect(44)
                self.spaces()
                if self.jsonc and self.eat(93):
                    return

    def object(self, member=None, depth=0, *, selected=None, strict_keys=False):
        if depth >= MAX_DEPTH:
            raise Unavailable()
        self.expect(123)
        self.spaces()
        keys = set()
        if not self.eat(125):
            while True:
                key = self.string(limit=MAX_KEY_BYTES if member else 0)
                if key is None and strict_keys:
                    raise Unavailable()
                self.spaces()
                self.expect(58)
                self.spaces()
                if member is not None and key is not None and (selected is None or key in selected):
                    if key in keys or len(keys) >= 4096:
                        raise Unavailable()
                    keys.add(key)
                    member(key)
                else:
                    self.skip(depth + 1)
                self.spaces()
                if self.eat(125):
                    return
                self.expect(44)
                self.spaces()
                if self.jsonc and self.eat(125):
                    return

    def literal(self, value):
        for byte in value:
            self.expect(byte)

    def digits(self, *, required=True):
        if required and not 48 <= self.peek() <= 57:
            raise Unavailable()
        while 48 <= self.peek() <= 57:
            self.take()

    def number(self):
        self.eat(45)
        if not self.eat(48):
            self.digits()
        if self.eat(46):
            self.digits()
        if self.eat(101) or self.eat(69):
            if not self.eat(43):
                self.eat(45)
            self.digits()

    def skip(self, depth=0):
        byte = self.peek()
        if byte == 34:
            self.string()
        elif byte == 123:
            self.object(depth=depth)
        elif byte == 91:
            self.array(lambda: self.skip(depth + 1), depth)
        elif byte in (102, 110, 116):
            self.literal({102: b"false", 110: b"null", 116: b"true"}[byte])
        else:
            self.number()

    def boolean(self):
        byte = self.peek()
        if byte in (102, 116):
            self.literal(b"true" if byte == 116 else b"false")
            return byte == 116
        self.skip()

    def command_or_url(self, expected):
        if self.peek() != 34:
            self.skip()
            return False, False
        return True, self.string(expected=expected)

    def read_type(self):
        if self.peek() == 34:
            return self.string(limit=32)
        self.skip()

    def identifier(self):
        self.expect(34)
        token = Token(128)
        while not self.eat(34):
            byte = self.take()
            if byte < 32:
                raise Unavailable()
            if byte == 92:
                escape = self.take()
                if escape not in b'"\\/bfnrtu':
                    raise Unavailable()
                if escape == 117:
                    digits = bytearray()
                    self.hex_digits(4, digits.append)
                    byte = int(digits, 16)
                else:
                    byte = -1
            elif byte >= 128:
                self.utf8(byte, lambda _byte: None)
            if 0 <= byte < 128 and byte in IDENTIFIER_BYTES:
                token.append(byte)
            else:
                token.raw = None
        if token.raw:
            return token.raw.decode("ascii")

    def names(self, *, identifiers_only=False):
        if self.peek() != 91:
            self.skip()
            return None
        names = Names()

        def item():
            if self.peek() == 34:
                if identifiers_only:
                    name = self.identifier()
                    if name is not None:
                        names.add(name)
                else:
                    names.add(self.string(limit=768))
            else:
                self.skip()
                names.add(None)

        self.array(item)
        return names.result()


class Names:
    def __init__(self):
        self.values = []
        self.valid = True

    def add(self, name):
        if self.valid and len(self.values) < MAX_TOOLS and isinstance(name, str):
            if name == "*" or IDENTIFIER.fullmatch(name):
                self.values.append(name)
                return
        self.valid = False

    def result(self):
        return list(dict.fromkeys(self.values)) if self.valid else None


TOML_ROOT = ("mcp_servers",)
TOML_FIELDS = ("command", "url", "enabled", "enabled_tools", "disabled_tools", "environment_id")
TOML_BARE_KEY = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
TOML_SHORT_ESCAPES = {34: 34, 92: 92, 98: 8, 102: 12, 110: 10, 114: 13, 116: 9}
MAX_TOML_KEYS = 32768


class TomlTable:
    def __init__(self, selected, *, explicit=False, array=False):
        self.selected = selected
        self.explicit = explicit
        self.array = array
        self.children = {}


class TomlScanner(Scanner):
    """Select Codex's base MCP tables while skipping other configuration values."""

    def __init__(self, stream, target, endpoint):
        super().__init__(stream)
        self.target = target
        self.endpoint = endpoint
        self.definitions = {}
        self.key_seed = os.urandom(16)
        root_key = self.fingerprint()
        root_key.update(b"mcp_servers")
        self.root_key = root_key.digest()
        self.field_keys = {}
        for field in TOML_FIELDS:
            digest = self.fingerprint()
            digest.update(field.encode("ascii"))
            self.field_keys[digest.digest()] = field
        self.keys = 0

    def fingerprint(self):
        return hashlib.blake2b(key=self.key_seed, digest_size=16)

    def spaces(self, *, lines=False):
        while True:
            if self.peek() in (9, 32):
                self.take()
            elif lines and self.peek() == 35:
                self.comment()
            elif lines and self.peek() in (10, 13):
                self.newline()
            else:
                return

    def comment(self):
        self.expect(35)
        while self.peek() not in (-1, 10, 13):
            byte = self.take()
            if byte < 32 and byte != 9 or byte == 127:
                raise Unavailable()
            self.utf8(byte, lambda _byte: None)

    def newline(self):
        self.eat(13)
        self.expect(10)

    def string(self, limit=0, expected=None):
        quote = self.take()
        multiline = False
        if self.eat(quote):
            if not self.eat(quote):
                return False if expected is not None else "" if limit else None
            multiline = True
        token = Token(limit if not multiline else 0, expected if not multiline else None)
        while True:
            byte = self.take()
            if byte == quote:
                if not multiline:
                    break
                if self.eat(quote):
                    if self.eat(quote):
                        if self.eat(quote):
                            self.eat(quote)
                        break
                continue
            if byte == 92 and quote == 34:
                self.escape(token, multiline)
            elif byte == 13 and multiline:
                self.expect(10)
            elif byte < 32 and byte not in ((9, 10, 13) if multiline else (9,)) or byte == 127:
                raise Unavailable()
            elif byte == 9 and quote == 34 and token.raw is not None:
                token.append(92)
                token.append(116)
            else:
                self.utf8(byte, token.append)
        if expected is not None:
            return token.matches()
        if token.raw is not None:
            raw = bytes(token.raw)
            return json.loads(b'"' + raw + b'"') if quote == 34 else raw.decode("utf-8")

    def escape(self, token, multiline):
        escape = self.take()
        token.expected = None  # Binding only accepts an unescaped, single-line URL.
        if multiline and escape in (9, 10, 13, 32):
            if escape in (9, 13, 32):
                self.spaces()
                self.newline()
            while self.peek() in (9, 10, 13, 32):
                if self.peek() in (10, 13):
                    self.newline()
                else:
                    self.take()
        elif escape in b'uU':
            codepoint = self.unicode_escape(escape)
            if token.raw is not None:
                # Keep the selected basic string JSON-decodable.
                encoded = json.dumps(chr(codepoint))[1:-1].encode("ascii")
                for byte in encoded:
                    token.append(byte)
        elif escape in TOML_SHORT_ESCAPES:
            token.append(92)
            token.append(escape)
        else:
            raise Unavailable()

    def unicode_escape(self, escape):
        digits = bytearray()
        self.hex_digits(4 if escape == 117 else 8, digits.append)
        codepoint = int(digits, 16)
        if codepoint > 0x10ffff or 0xd800 <= codepoint <= 0xdfff:
            raise Unavailable()
        return codepoint

    def key(self, parent, *, catalog=False, connector_tool=False):
        # Opaque keys only contribute a keyed fingerprint. Quoted and bare spellings
        # of the same key map to the same fingerprint, including Unicode escapes.
        digest = self.fingerprint()
        server = Token(128) if parent == TOML_ROOT else None

        def append(byte):
            digest.update(bytes((byte,)))
            if server is not None:
                if byte in IDENTIFIER_BYTES or catalog and byte in b"@+:" or connector_tool and byte == 47:
                    server.append(byte)
                else:
                    server.raw = None

        if self.peek() in (34, 39):
            quote = self.take()
            while not self.eat(quote):
                byte = self.take()
                if byte == 92 and quote == 34:
                    escape = self.take()
                    if escape in (117, 85):
                        for character in chr(self.unicode_escape(escape)).encode("utf-8"):
                            append(character)
                    elif escape in TOML_SHORT_ESCAPES:
                        append(TOML_SHORT_ESCAPES[escape])
                    else:
                        raise Unavailable()
                elif byte < 32 and byte != 9 or byte == 127:
                    raise Unavailable()
                else:
                    self.utf8(byte, append)
        else:
            if self.peek() < 0 or self.peek() not in TOML_BARE_KEY:
                raise Unavailable()
            while self.peek() >= 0 and self.peek() in TOML_BARE_KEY:
                append(self.take())
        key = digest.digest()
        if parent == () and key == self.root_key:
            return key, TOML_ROOT
        if server is not None:
            if not server.raw:
                if catalog:
                    return key, None
                raise Unavailable()
            return key, TOML_ROOT + (server.raw.decode("ascii"),)
        if parent is not None and len(parent) == 2 and key in self.field_keys:
            return key, parent + (self.field_keys[key],)
        return key, None

    def key_path(self, selected):
        parts = []
        while True:
            self.spaces()
            key, selected = self.key(selected)
            self.keys += 1
            if self.keys > MAX_TOML_KEYS or len(parts) >= MAX_DEPTH:
                raise Unavailable()
            parts.append((key, selected))
            self.spaces()
            if not self.eat(46):
                return parts

    def mark_table(self, selected, *, array=False):
        if selected is None:
            return
        if array and len(selected) < 3:
            raise Unavailable()
        if len(selected) == 2:
            self.definition(selected[1])
        elif len(selected) == 3:
            name, field = selected[1:]
            self.definition(name)[field] = (False, False) if field in ("command", "url") else None

    def definition(self, name):
        if not IDENTIFIER.fullmatch(name):
            raise Unavailable()
        if name not in self.definitions:
            if len(self.definitions) >= MAX_SERVERS:
                raise Unavailable()
            self.definitions[name] = {}
        return self.definitions[name]

    def descend(self, table, parts, *, pending=None, dotted=False):
        for key, selected in parts:
            if key not in table.children:
                self.mark_table(selected)
                table.children[key] = TomlTable(selected)
            table = table.children[key]
            if table is None or dotted and (table.array or table.explicit):
                raise Unavailable()
            if pending is not None:
                pending.add(table)
        return table

    def table(self, root):
        array = self.eat(91)
        parts = self.key_path(())
        self.expect(93)
        if array:
            self.expect(93)
        parent = self.descend(root, parts[:-1])
        key, selected = parts[-1]
        if key in parent.children:
            existing = parent.children[key]
            if existing is None or (array and not existing.array) or (not array and existing.explicit):
                raise Unavailable()
            if not array:
                existing.explicit = True
                return existing
        self.mark_table(selected, array=array)
        table = TomlTable(selected, explicit=True, array=array)
        parent.children[key] = table
        return table

    def array(self, depth, item):
        self.expect(91)
        self.spaces(lines=True)
        while not self.eat(93):
            item(depth + 1)
            self.spaces(lines=True)
            if self.eat(93):
                return
            self.expect(44)
            self.spaces(lines=True)

    def inline_table(self, selected, depth):
        self.mark_table(selected)
        table = TomlTable(selected)
        self.expect(123)
        self.spaces()
        if not self.eat(125):
            while True:
                self.assignment(table, depth + 1)
                self.spaces()
                if self.eat(125):
                    break
                self.expect(44)
                self.spaces()

    def literal(self, token):
        for byte in token:
            self.expect(byte)

    def digits(self, alphabet=b"0123456789", *, underscore=True, leading=0):
        if self.peek() < 0 or self.peek() not in alphabet:
            raise Unavailable()
        count = 0
        prefix = 0
        separated = False
        while self.peek() >= 0 and self.peek() in alphabet:
            byte = self.take()
            count += 1
            if count <= leading:
                prefix = prefix * 10 + byte - 48
            if underscore and self.eat(95):
                separated = True
                if self.peek() < 0 or self.peek() not in alphabet:
                    raise Unavailable()
        return count, prefix, separated

    def fixed_digits(self, width, minimum, maximum):
        count, number, _ = self.digits(underscore=False, leading=width)
        if count != width or not minimum <= number <= maximum:
            raise Unavailable()
        return number

    def time(self, hour, *, zone):
        if hour > 23:
            raise Unavailable()
        self.fixed_digits(2, 0, 59)
        self.expect(58)
        self.fixed_digits(2, 0, 59)
        if self.eat(46):
            self.digits(underscore=False)
        if zone and not (self.eat(90) or self.eat(122)) and (self.eat(43) or self.eat(45)):
            self.fixed_digits(2, 0, 23)
            self.expect(58)
            self.fixed_digits(2, 0, 59)

    def date(self, year):
        if year < 1:
            raise Unavailable()
        month = self.fixed_digits(2, 1, 12)
        self.expect(45)
        leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
        days = (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
        self.fixed_digits(2, 1, days[month - 1])
        separator = self.eat(84) or self.eat(116) or self.eat(32) and 48 <= self.peek() <= 57
        if separator:
            hour = self.fixed_digits(2, 0, 23)
            self.expect(58)
            self.time(hour, zone=True)

    def bare(self):
        if self.peek() in (102, 116):
            enabled = self.peek() == 116
            self.literal(b"true" if enabled else b"false")
            return enabled
        signed = self.eat(43) or self.eat(45)
        if self.peek() in (105, 110):
            self.literal(b"inf" if self.peek() == 105 else b"nan")
            return None
        zero = self.peek() == 48
        count, prefix, separated = self.digits(leading=4)
        radix = {98: b"01", 111: b"01234567", 120: b"0123456789abcdefABCDEF"}
        if not signed and zero and count == 1 and self.peek() in radix:
            self.digits(radix[self.take()])
            return None
        if not signed and not separated:
            if count == 4 and self.eat(45):
                self.date(prefix)
                return None
            if count == 2 and self.eat(58):
                self.time(prefix, zone=False)
                return None
        if zero and count > 1:
            raise Unavailable()
        if self.eat(46):
            self.digits()
        if self.eat(101) or self.eat(69):
            if not self.eat(43):
                self.eat(45)
            self.digits()

    def value(self, path, depth):
        if depth >= MAX_DEPTH:
            raise Unavailable()
        byte = self.peek()
        if byte == 123:
            self.inline_table(path, depth)
        elif byte == 91:
            self.array(depth, lambda level: self.value(None, level))
        elif byte in (34, 39):
            self.string()
        else:
            self.bare()

    def field(self, name, field, depth):
        byte = self.peek()
        if field in ("command", "url") and byte in (34, 39):
            expected = self.endpoint if field == "url" and name == self.target else None
            return True, self.string(expected=expected)
        if field == "environment_id" and byte in (34, 39):
            return self.string(expected=b"local")
        if field == "enabled" and byte in (102, 116):
            return self.bare()
        if field in ("enabled_tools", "disabled_tools") and byte == 91:
            names = Names()

            def item(level):
                if self.peek() in (34, 39):
                    names.add(self.string(limit=768))
                else:
                    self.value(None, level)
                    names.add(None)

            self.array(depth, item)
            return names.result()
        self.value(None, depth)
        return (False, False) if field in ("command", "url") else None

    def assignment(self, table, depth=0, pending=None):
        parts = self.key_path(table.selected)
        parent = self.descend(table, parts[:-1], pending=pending, dotted=True)
        key, selected = parts[-1]
        if key in parent.children:
            raise Unavailable()
        parent.children[key] = None  # Scalar, list, and inline table values cannot be extended.
        self.expect(61)
        self.spaces()
        if selected is not None:
            if len(selected) < 3 and self.peek() != 123:
                raise Unavailable()
            if len(selected) == 3 and self.peek() != 123:
                name, field = selected[1:]
                self.definition(name)[field] = self.field(name, field, depth)
                return
        self.value(selected, depth)

    def parse(self):
        root = TomlTable(())
        table = root
        pending = set()
        self.spaces(lines=True)
        while self.peek() >= 0:
            if self.eat(91):
                for namespace in pending:
                    namespace.explicit = True
                pending.clear()
                table = self.table(root)
            else:
                self.assignment(table, pending=pending)
            self.spaces()
            if self.peek() == 35:
                self.comment()
            if self.peek() >= 0:
                self.newline()
            self.spaces(lines=True)
        return self.definitions


JSON_FIELDS = ("command", "url", "type", "tools", "enabled", "disabled")


def _read_json(stream, source, project, target, endpoint):
    scanner = JsonScanner(stream)
    definitions = {}
    workspace_definitions = {}
    wrapped = False
    disabled = None
    unsupported_bare = False
    other_wrapper = False

    def definition(name, output, *, bare=False):
        if not IDENTIFIER.fullmatch(name) or scanner.peek() != 123:
            if bare:
                scanner.skip()
                return False
            raise Unavailable()
        values = {}

        def field(key):
            if key == "type":
                values[key] = scanner.read_type()
            elif key == "tools":
                values[key] = scanner.names()
            elif key in ("enabled", "disabled"):
                values[key] = scanner.boolean()
            else:
                expected = endpoint if key == "url" and name == target else None
                values[key] = scanner.command_or_url(expected)

        fields = JSON_FIELDS if source.harness == "copilot" else tuple(key for key in JSON_FIELDS if key != "tools")
        scanner.object(field, selected=fields)
        if bare and not any(key in values for key in ("command", "url", "type")):
            return False
        if name in output or len(output) >= MAX_SERVERS:
            raise Unavailable()
        output[name] = values
        return True

    def scope_member(key):
        nonlocal wrapped, disabled, unsupported_bare, other_wrapper
        if key == "mcpServers":
            wrapped = True
            scanner.object(lambda name: definition(name, definitions), strict_keys=True)
        elif key == "disabledMcpServers" and (
                source.id == "claude-local" or source.harness == "copilot"):
            disabled = scanner.names(identifiers_only=source.id == "claude-local")
            if disabled is None:
                raise Unavailable()
        elif source.harness == "copilot" and source.scope == "project":
            if key == "$schema":
                scanner.skip()
            elif not definition(key, workspace_definitions, bare=True):
                unsupported_bare = True
        elif key == "servers" and source.scope == "project":
            other_wrapper = True
            scanner.skip()
        else:
            scanner.skip()

    # Only traverse the chosen project scope, matching both native and slash paths.
    if source.id == "claude-local":
        project_paths = {str(project), project.as_posix()}
        found = False

        def project_member(_key):
            nonlocal found
            if found:
                raise Unavailable()
            found = True
            scanner.object(scope_member, selected=("mcpServers", "disabledMcpServers"))

        def root_member(_key):
            scanner.object(project_member, selected=project_paths)

        member = root_member
        selected = ("projects",)
    else:
        member = scope_member
        selected = None if source.harness == "copilot" and source.scope == "project" else (
            ("mcpServers", "disabledMcpServers") if source.harness == "copilot" else ("mcpServers", "servers"))
    if scanner.eat(239):
        scanner.literal(b"\xbb\xbf")
    scanner.spaces()
    scanner.object(member, selected=selected)
    scanner.spaces()
    if scanner.peek() >= 0:
        raise Unavailable()
    if not wrapped and (unsupported_bare or other_wrapper):
        raise Unavailable()
    if source.harness == "copilot" and source.scope == "project" and not wrapped:
        definitions = workspace_definitions
    return definitions, disabled or []


def _transport(values, harness):
    command, _ = values.get("command", (False, False))
    url, _ = values.get("url", (False, False))
    if command and url:
        return "unknown"
    if "type" in values:
        kind = values["type"]
        if kind in ("http", "streamable-http", "sse") and url:
            return "sse" if kind == "sse" else "http"
        if (kind == "stdio" or kind == "local" and harness == "copilot") and command:
            return "stdio"
        return "unknown"
    if command:
        return "stdio"
    return "http" if url and harness != "claude" else "unknown"


def _enabled(name, values, harness, disabled, transport):
    if name in disabled or values.get("enabled") is False or values.get("disabled") is True:
        return False
    if (harness == "claude" or transport == "unknown"
            or values.get("enabled", True) is None or values.get("disabled", False) is None):
        return None
    return True


def _declared_tools(values, harness):
    if harness == "copilot":
        names = values.get("tools")
        return names if names is not None and "*" not in names else None
    if harness == "codex":
        names = values.get("enabled_tools")
        denied = values.get("disabled_tools", [])
        if names is not None and denied is not None and "*" not in names:
            return [name for name in names if name not in denied]


def _tool_filters(values, harness):
    if harness == "codex":
        allow, deny = values.get("enabled_tools"), values.get("disabled_tools")
    elif harness == "copilot":
        allow, deny = values.get("tools"), None
    else:
        return None
    if allow is not None or deny is not None:
        return dict(allow=allow, deny=deny)


def _local_execution(values, harness):
    return harness != "codex" or values.get("environment_id", True) is True


def _source_path(project, source):
    label = source.label
    project = Path(project) if project is not None else None
    if source.id == "codex-home":
        return Path(os.environ.get("CODEX_HOME", "")) / "config.toml"
    return Path.home() / label[2:] if label.startswith("~/") else project / label


def _revision(path, info):
    # Hash only filesystem identity/metadata, never configuration bytes or secrets.
    fields = [str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode("ascii")).hexdigest()


def _file_revision(path, info):
    _check_kind(info, stat.S_ISREG)
    if info.st_size > MAX_BYTES or info.st_nlink != 1:
        raise Unavailable()
    return _revision(path, info)


def _locator(path):
    return hashlib.sha256(os.fsencode(str(path))).hexdigest()


def source_revision(project, source_id, locator):
    """Metadata-only check for a previously consented source; no content read.

    Like executable stamps this detects ordinary drift, not hostile same-user
    modification. The same safe local-file opener rejects redirected paths.
    """
    try:
        path = _source_path(project, _source(project, source_id))
        if _locator(path) != locator:
            return None
        fd = _open_local(path)
        try:
            return _file_revision(path, os.fstat(fd))
        finally:
            os.close(fd)
    except (OSError, ValueError, RuntimeError):
        return None


def _read(project, source, target=None, endpoint=None, *, with_revision=False):
    path = _source_path(project, source)
    with os.fdopen(_open_local(path), "rb", buffering=0) as stream:
        revision = _file_revision(path, os.fstat(stream.fileno()))
        if source.format == "toml":
            definitions, disabled = TomlScanner(stream, target, endpoint).parse(), []
        else:
            definitions, disabled = _read_json(stream, source, project, target, endpoint)
        if revision != _file_revision(path, os.fstat(stream.fileno())):
            raise Unavailable()
    if with_revision:
        locator = _locator(path)
        if source_revision(project, source.id, locator) != revision:
            raise Unavailable()
        return definitions, disabled, revision, locator
    return definitions, disabled


def inspect_source(project, source_id):
    """Inspect one portable file and scope after the caller obtains consent."""
    source = _source(project, source_id)
    try:
        definitions, disabled, revision, locator = _read(project, source, with_revision=True)
    except FileNotFoundError:
        return dict(state="missing", servers=[])
    except (OSError, ValueError, RuntimeError):
        return dict(state="unavailable", servers=[], note=UNAVAILABLE)
    result = []
    for name, values in sorted(definitions.items()):
        transport = _transport(values, source.harness)
        entry = dict(name=name, transport=transport,
                     declared_tools=_declared_tools(values, source.harness),
                     enabled=_enabled(name, values, source.harness, disabled, transport))
        filters = _tool_filters(values, source.harness)
        if filters is not None:
            entry["tool_filters"] = filters
        if not _local_execution(values, source.harness):
            entry["checkable"] = False
        result.append(entry)
    return dict(state="inspected", servers=result, note=NOTICE, source_revision=revision, source_locator=locator)


def _candidate(endpoint):
    if (not isinstance(endpoint, str) or not 0 < len(endpoint) <= 2048
            or any(not 33 <= ord(char) <= 126 or char in "\\$?#" for char in endpoint)):
        return None
    try:
        url = urlsplit(endpoint)
        if (url.scheme not in ("http", "https") or not url.hostname
                or url.username is not None or url.password is not None
                or url.netloc.endswith(":") or "%" in url.hostname or url.port == 0):
            return None
        if url.scheme == "http" and not ipaddress.ip_address(url.hostname).is_loopback:
            return None
    except ValueError:
        return None
    return endpoint.encode("ascii")


def endpoint_matches(project, source_id, server_name, endpoint):
    """Check the literal URL in the consented source without retaining configured URLs."""
    candidate = _candidate(endpoint)
    if candidate is None or not isinstance(server_name, str) or not IDENTIFIER.fullmatch(server_name):
        return False
    try:
        source = _source(project, source_id)
        definitions, disabled = _read(project, source, server_name, candidate)
    except (OSError, ValueError, RuntimeError):
        return False
    values = definitions.get(server_name)
    if (values is None or values.get("url") != (True, True) or "command" in values
            or not _local_execution(values, source.harness)):
        return False
    if source.harness == "codex" and any(key in values and values[key] is None
                                        for key in ("enabled_tools", "disabled_tools")):
        return False
    transport = _transport(values, source.harness)
    return (transport == "http" and _enabled(server_name, values, source.harness, disabled, transport) is not False
            and values.get("enabled", True) is not None and values.get("disabled", False) is not None)
