"""One shared master catalog that also serves the embedded original tables.

A shipped JSON table always wins, even when it is empty or broken. An embedded
table fills the gap only for the exact master version it was decoded from, so an
older payload fails closed instead of mixing two master versions.
"""
from __future__ import annotations

import base64
import hashlib
import json
import zlib

from .gameplay import _Catalog
from .restored_master_data import MASTER_VERSION, TABLES
from .rpc import RpcCode, RpcFailure


def _fail(reason):
    raise RpcFailure(RpcCode.FAILED_PRECONDITION, reason)


def decode_table(table):
    """Decode one embedded table and verify it against its recorded identity."""
    count, size, digest, encoded = TABLES[table]
    try:
        inflater = zlib.decompressobj()
        raw = inflater.decompress(base64.b85decode(encoded), size + 1)
        if (len(raw) != size or not inflater.eof or inflater.unused_data
                or hashlib.sha256(raw).hexdigest() != digest):
            raise ValueError("Embedded master table differs from its identity")
        rows = json.loads(raw)
    except (ValueError, zlib.error):
        _fail("Damaged embedded master table: " + table)
    if type(rows) is not list or len(rows) != count or any(type(row) is not dict for row in rows):
        _fail("Damaged embedded master table: " + table)
    return rows


class MasterCatalog(_Catalog):
    """Rows are shared between features and must never be modified by a caller.

    ``Gacha`` and ``GachaButton`` embed only the three ticket banners. A payload
    that ships either table supplies every banner, so select rows by identity.
    """

    def __init__(self, directory):
        super().__init__(directory)
        self._indexed = {}

    def _shipped(self, table):
        source = self.directory / (table + ".json")
        return source.exists() or source.is_symlink()

    def available(self, *tables):
        """True when every table can be read; lets a feature stay off on old payloads."""
        if self.directory is None:
            return False
        try:
            current = self.version() == MASTER_VERSION
        except (OSError, UnicodeError):
            return False
        return all(self._shipped(table) or table in TABLES and current for table in tables)

    def rows(self, table, *, required=False):
        if table in TABLES and table not in self.loaded and self.directory is not None and not self._shipped(table):
            if not self.available(table):
                _fail("Missing local master table: " + table)
            self.loaded[table] = decode_table(table)
        return super().rows(table, required=required)

    def ids(self, table, *, required=False):
        rows = self.rows(table, required=required)
        if table not in self._indexed:
            self._indexed[table] = super().ids(table)
        return self._indexed[table] if rows else {}

    def setting(self):
        """Return the single Setting row that holds every limit."""
        rows = self.rows("Setting", required=True)
        if len(rows) != 1:
            _fail("One Setting master row is required")
        return rows[0]
