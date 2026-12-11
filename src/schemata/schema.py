"""A schema model read through SQLite's own reports, never through the stored SQL text.

Two databases have equal models when SQLite reports the same tables (columns in order, with
declared type, NOT NULL, default and primary key position), the same indexes (columns,
uniqueness, how they were made, whether partial), and the same foreign keys. SQL written as
text is read by running it in a fresh in-memory database, so what a schema means is SQLite's
answer, not ours.

The stored SQL is kept on each table and index for writing migrations, but takes no part in
comparisons: SQLite keeps whatever text was typed, and edits it in place for ALTER TABLE.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Column:
    name: str
    type: str  # the declared type, as SQLite reports it
    not_null: bool
    default: str | None  # the default as SQL text, or None
    primary_key: int  # 0, or the column's position in the primary key from 1


@dataclass(frozen=True)
class ForeignKey:
    columns: tuple[str, ...]
    table: str
    references: tuple[str | None, ...]  # None where the parent's primary key is meant
    on_update: str
    on_delete: str


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    foreign_keys: tuple[ForeignKey, ...]
    without_rowid: bool
    strict: bool
    sql: str = field(compare=False, default="")

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


@dataclass(frozen=True)
class Index:
    name: str
    table: str
    columns: tuple[str | None, ...]  # None for an expression
    unique: bool
    origin: str  # "c" made by CREATE INDEX, "u" by a UNIQUE constraint, "pk" by a primary key
    partial: bool
    sql: str | None = field(compare=False, default=None)


@dataclass(frozen=True)
class Schema:
    tables: dict[str, Table]
    indexes: dict[str, Index]


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def read(conn: sqlite3.Connection) -> Schema:
    """The schema of an open database."""
    tables: dict[str, Table] = {}
    indexes: dict[str, Index] = {}
    listing = conn.execute(
        "SELECT name, wr, strict FROM pragma_table_list "
        "WHERE schema = 'main' AND type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    for name, without_rowid, strict in listing:
        q = _quote(name)
        columns = tuple(
            Column(cname, ctype, bool(notnull), default, pk)
            for _, cname, ctype, notnull, default, pk, hidden in conn.execute(
                f"PRAGMA table_xinfo({q})"
            )
            if hidden == 0
        )
        keys: dict[int, list[tuple[object, ...]]] = {}
        for row in conn.execute(f"PRAGMA foreign_key_list({q})"):
            keys.setdefault(row[0], []).append(row)
        foreign_keys = tuple(
            ForeignKey(
                columns=tuple(str(r[3]) for r in rows),
                table=str(rows[0][2]),
                references=tuple(None if r[4] is None else str(r[4]) for r in rows),
                on_update=str(rows[0][5]),
                on_delete=str(rows[0][6]),
            )
            for _, rows in sorted(keys.items(), key=lambda item: item[1][0][2:4])
        )
        (sql,) = conn.execute(
            "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
        tables[name] = Table(name, columns, foreign_keys, bool(without_rowid), bool(strict), sql)
        for _, iname, unique, origin, partial in conn.execute(f"PRAGMA index_list({q})"):
            cols = tuple(
                cname
                for _, cid, cname, _desc, _coll, is_key in conn.execute(
                    f"PRAGMA index_xinfo({_quote(iname)})"
                )
                if is_key
            )
            row = conn.execute(
                "SELECT sql FROM sqlite_schema WHERE type = 'index' AND name = ?", (iname,)
            ).fetchone()
            indexes[iname] = Index(
                iname, name, cols, bool(unique), origin, bool(partial), row[0] if row else None
            )
    return Schema(tables, indexes)


def from_sql(text: str) -> Schema:
    """The schema that some SQL creates, as SQLite understands it."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(text)
        return read(conn)
    finally:
        conn.close()
