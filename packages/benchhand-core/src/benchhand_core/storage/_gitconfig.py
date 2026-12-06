# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A bounded reader of a repository's common `config`, for the main-line check (spec 003, FR-023; lead ruling
2026-12-04, bhn-ji8c r5). It answers one question: whether the config has a known files-backend shape. It
follows no include and opens nothing: the caller reads the bytes, within `storage.max_git_file_bytes`.

The parser takes exactly git's syntax, from git's config.c (v2.50: `git_parse_source`, `get_next_char`,
`get_base_var`, `get_extended_base_var`, `get_value`, `parse_value`), and refuses whatever it can't classify,
so a file git reads differently is never taken as a supported shape:

- CR LF is read as LF (`get_next_char`); any other ASCII control byte but tab and LF, a lone CR included, and a
  byte-order mark, refuse.
- `[section]`, `[section "subsection"]` and the deprecated `[section.subsection]`. Section names fold to lower
  case; a quoted subsection keeps its case and takes `\\` before any character but LF; the dot form folds its
  subsection too, as git folds the whole name. Only spaces and tabs may come before the quote.
- `key = value` and a bare `key`, true; key names fold to lower case and start with an ASCII letter.
- A value drops its spaces and tabs outside quotes at either end, keeps them as they are inside it, takes `"`
  to open and close a quote, the escapes `\\"`, `\\\\`, `\\n`, `\\t` and `\\b`, a backslash-LF continuation, and a `;`
  or `#` comment outside quotes. An unterminated quote or any other escape refuses.
- A key before any section (which git takes), an empty section name, and any other line refuse.

The accepted shape (positive-shape rule), anything else refusing:

- `core.repositoryformatversion` absent or `0` and no `[extensions]` section; or `1`, with each key in
  `[extensions]` one of `partialclone` and `noop` (any value), `objectformat` (only `sha1`), `preciousobjects`
  and `relativeworktrees` (a boolean), and `refstorage` (only `files`). `worktreeconfig` refuses: it would make
  `config.worktree` a second source of settings.
- `[core]` holds only `repositoryformatversion`, `filemode`, `bare` (only false), `logallrefupdates`,
  `ignorecase`, `precomposeunicode`, `symlinks` and `autocrlf`, plus `worktree` in a submodule's folder, where
  git writes it. A `[core]` or `[extensions]` key given twice refuses, whatever its values.
- `[include]` and `[includeIf]` refuse, with or without a subsection; so do `[core "x"]` and `[extensions "x"]`
  (and `[core.x]`): git reads them as other sections, but they are no known shape, and refusing them leaves no
  room for a reader that tells them apart differently.
- Every other section (`remote`, `branch`, `user`, `submodule` and so on) is ignored, but it must parse.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["Config", "Entry", "files_backend", "parse"]

type _Section = tuple[bytes, bytes | None]

_NL = ord("\n")
_SPACE = frozenset(b" \t")
_COMMENT = frozenset(b";#")
_QUOTE = ord('"')
_BACKSLASH = ord("\\")
_OPEN = ord("[")
_CLOSE = ord("]")
_DOT = ord(".")
_EQUALS = ord("=")
# parse_value (config.c): the only escapes git takes in a value; a backslash before LF continues the line.
_ESCAPES = {ord("t"): b"\t", ord("b"): b"\b", ord("n"): b"\n", _BACKSLASH: b"\\", _QUOTE: b'"'}
# After CR LF is read as LF: every ASCII control byte but tab and LF.
_CONTROL = re.compile(rb"[\x00-\x08\x0b-\x1f\x7f]")

_CORE = b"core"
_EXTENSIONS = b"extensions"
_INCLUDES = frozenset({b"include", b"includeif"})
_VERSION = b"repositoryformatversion"
_CORE_KEYS = frozenset(
    {_VERSION, b"filemode", b"bare", b"logallrefupdates", b"ignorecase", b"precomposeunicode", b"symlinks"}
    | {b"autocrlf"}
)
_SUBMODULE_CORE_KEYS = _CORE_KEYS | {b"worktree"}
_TRUE_FALSE = frozenset({b"true", b"yes", b"on", b"false", b"no", b"off", b""})
_FALSE = frozenset({b"false", b"no", b"off", b"0"})
_INTEGER = re.compile(rb"[+-]?[0-9]+")


class _Unclassified(Exception):
    """A byte, line or escape the parser can't classify as git's syntax."""


@dataclass(frozen=True)
class Entry:
    """One `key = value` as git reads it: names folded as git folds them, `value` None for a bare key."""

    section: bytes
    subsection: bytes | None
    key: bytes
    value: bytes | None


@dataclass
class Config:
    """A parsed config: every section header, in order, and every entry."""

    sections: list[_Section] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)


def parse(data: bytes) -> Config | None:
    """The config `data` as git's syntax reads it, or None for anything the parser can't classify."""
    try:
        return _Parser(data).parse()
    except _Unclassified:
        return None


def files_backend(data: bytes, *, submodule: bool = False) -> bool:
    """Whether the config `data` parses as git's syntax and has the known files-backend shape; `submodule` when
    it is a submodule's folder's config, which may hold `core.worktree`."""
    config = parse(data)
    if config is None or any(_refused_section(section) for section in config.sections):
        return False
    core, extensions = _checked(config, _CORE), _checked(config, _EXTENSIONS)
    if core is None or extensions is None or not _core(core, submodule=submodule):
        return False
    version = core.get(_VERSION, b"0")
    if version == b"0":
        return not extensions and (_EXTENSIONS, None) not in config.sections
    return version == b"1" and all(_extension(key, value) for key, value in extensions.items())


def _checked(config: Config, section: bytes) -> dict[bytes, bytes | None] | None:
    """The keys of `[section]`, with no subsection, and their values; None when a key is given twice, whatever
    its values."""
    keys: dict[bytes, bytes | None] = {}
    for entry in config.entries:
        if entry.section != section or entry.subsection is not None:
            continue
        if entry.key in keys:
            return None
        keys[entry.key] = entry.value
    return keys


def _core(core: dict[bytes, bytes | None], *, submodule: bool) -> bool:
    """Whether every `[core]` key is a known one, and `core.bare`, when given, is false."""
    known = _SUBMODULE_CORE_KEYS if submodule else _CORE_KEYS
    return core.keys() <= known and (b"bare" not in core or _false(core[b"bare"]))


def _refused_section(section: _Section) -> bool:
    name, subsection = section
    return name in _INCLUDES or (name in (_CORE, _EXTENSIONS) and subsection is not None)


def _extension(key: bytes, value: bytes | None) -> bool:
    """Whether `extensions.<key> = value` is one of a known files-backend shape."""
    if key in (b"partialclone", b"noop"):
        return True
    if key in (b"preciousobjects", b"relativeworktrees"):
        return _boolean(value)
    if key == b"objectformat":
        return value == b"sha1"
    if key == b"refstorage":
        return value == b"files"
    return False


def _boolean(value: bytes | None) -> bool:
    """Whether git reads `value` as a boolean (`git_parse_maybe_bool`): a bare key, a word, or an integer."""
    return value is None or value.lower() in _TRUE_FALSE or _INTEGER.fullmatch(value) is not None


def _false(value: bytes | None) -> bool:
    return value is not None and value.lower() in _FALSE


def _lower(c: int) -> int:
    return c + 32 if 0x41 <= c <= 0x5A else c


def _is_alpha(c: int) -> bool:
    return 0x61 <= _lower(c) <= 0x7A


def _is_key_char(c: int) -> bool:
    """git's `iskeychar` (config.c): an ASCII letter or digit, or `-`."""
    return _is_alpha(c) or 0x30 <= c <= 0x39 or c == ord("-")


class _Parser:
    """git's config syntax over the bytes of one file, one byte at a time; the end of the file reads as LF, as
    `get_next_char` gives it."""

    def __init__(self, data: bytes) -> None:
        data = data.replace(b"\r\n", b"\n")
        if _CONTROL.search(data):
            raise _Unclassified
        self._data = data
        self._at = 0
        self._section: _Section | None = None
        self._config = Config()

    def _end(self) -> bool:
        return self._at >= len(self._data)

    def _next(self) -> int:
        if self._end():
            return _NL
        c = self._data[self._at]
        self._at += 1
        return c

    def _skip_line(self) -> None:
        while self._next() != _NL:
            pass

    def parse(self) -> Config:
        """`git_parse_source`: spaces and empty lines, a comment line, a section header, or a key."""
        while not self._end():
            c = self._next()
            if c in _SPACE or c == _NL:
                continue
            if c in _COMMENT:
                self._skip_line()
            elif c == _OPEN:
                self._section = self._header()
                self._config.sections.append(self._section)
            elif _is_alpha(c):
                self._entry(c)
            else:
                raise _Unclassified
        return self._config

    def _header(self) -> _Section:
        """`get_base_var`: a section name of key characters and dots, folded to lower case."""
        name = bytearray()
        while (c := self._next()) != _CLOSE:
            if c in _SPACE:
                return self._extended(bytes(name))
            if not (_is_key_char(c) or c == _DOT):
                raise _Unclassified
            name.append(_lower(c))
        section, dot, subsection = bytes(name).partition(b".")
        if not section:
            raise _Unclassified
        return (section, subsection if dot else None)

    def _extended(self, name: bytes) -> _Section:
        """`get_extended_base_var`: `"subsection"` after spaces, case kept, `\\` taking the next character."""
        c = self._next()
        while c in _SPACE:
            c = self._next()
        if not name or b"." in name or c != _QUOTE:
            raise _Unclassified
        subsection = bytearray()
        while (c := self._next()) != _QUOTE:
            if c == _BACKSLASH:
                c = self._next()
            if c == _NL:
                raise _Unclassified
            subsection.append(c)
        if self._next() != _CLOSE:
            raise _Unclassified
        return (name, bytes(subsection))

    def _entry(self, first: int) -> None:
        """`get_value`: a key name, folded to lower case, then the end of the line or `=` and a value."""
        if self._section is None:
            raise _Unclassified
        section, subsection = self._section
        key = bytearray([_lower(first)])
        while _is_key_char(c := self._next()):
            key.append(_lower(c))
        while c in _SPACE:
            c = self._next()
        if c == _NL:
            value = None
        elif c == _EQUALS:
            value = self._value()
        else:
            raise _Unclassified
        self._config.entries.append(Entry(section, subsection, bytes(key), value))

    def _value(self) -> bytes:
        """`parse_value`: spaces and tabs outside quotes dropped at either end of the value and kept as they are
        inside it."""
        value = bytearray()
        quote = False
        trim = 0
        while (c := self._next()) != _NL:
            if not quote and c in _COMMENT:
                self._skip_line()
                break
            if not quote and c in _SPACE:
                trim = trim or len(value)
                if value:
                    value.append(c)
                continue
            trim = 0
            if c == _QUOTE:
                quote = not quote
            elif c == _BACKSLASH:
                value += self._escape()
            else:
                value.append(c)
        if quote:
            raise _Unclassified
        return bytes(value[:trim] if trim else value)

    def _escape(self) -> bytes:
        """The character after a backslash in a value: LF continues the line, else one of git's five escapes."""
        c = self._next()
        if c == _NL:
            return b""
        escaped = _ESCAPES.get(c)
        if escaped is None:
            raise _Unclassified
        return escaped
