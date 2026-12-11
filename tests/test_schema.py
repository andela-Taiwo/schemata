"""The schema model: SQLite's reports decide what is equal, not the SQL text."""

import sqlite3
from pathlib import Path

from schemata.schema import Column, ForeignKey, from_sql, read


def test_columns_keys_and_indexes_are_read() -> None:
    schema = from_sql(
        """
        CREATE TABLE author (id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT 'anon');
        CREATE TABLE book (
            id INTEGER PRIMARY KEY,
            author_id INTEGER REFERENCES author(id) ON DELETE CASCADE,
            title TEXT UNIQUE
        );
        CREATE INDEX book_by_author ON book(author_id) WHERE author_id IS NOT NULL;
        """
    )
    author = schema.tables["author"]
    assert author.columns == (
        Column("id", "INTEGER", False, None, 1),
        Column("name", "TEXT", True, "'anon'", 0),
    )
    book = schema.tables["book"]
    assert book.foreign_keys == (
        ForeignKey(("author_id",), "author", ("id",), "NO ACTION", "CASCADE"),
    )
    partial = schema.indexes["book_by_author"]
    assert (partial.columns, partial.unique, partial.origin, partial.partial) == (
        ("author_id",),
        False,
        "c",
        True,
    )
    auto = schema.indexes["sqlite_autoindex_book_1"]
    assert (auto.columns, auto.unique, auto.origin) == (("title",), True, "u")


def test_different_text_with_the_same_meaning_is_equal() -> None:
    a = from_sql("CREATE TABLE t (a INTEGER, b TEXT);")
    b = from_sql('create   table "t"(a INTEGER,\n b TEXT)  ;')
    assert a == b
    assert a.tables["t"].sql != b.tables["t"].sql


def test_a_different_type_order_or_default_is_not_equal() -> None:
    base = from_sql("CREATE TABLE t (a INTEGER, b TEXT DEFAULT 0);")
    assert base != from_sql("CREATE TABLE t (a REAL, b TEXT DEFAULT 0);")
    assert base != from_sql("CREATE TABLE t (b TEXT DEFAULT 0, a INTEGER);")
    assert base != from_sql("CREATE TABLE t (a INTEGER, b TEXT DEFAULT '0');")


def test_without_rowid_and_strict_are_part_of_the_schema() -> None:
    plain = from_sql("CREATE TABLE t (a INTEGER PRIMARY KEY, b TEXT);")
    assert plain != from_sql("CREATE TABLE t (a INTEGER PRIMARY KEY, b TEXT) WITHOUT ROWID;")
    assert plain != from_sql("CREATE TABLE t (a INTEGER PRIMARY KEY, b TEXT) STRICT;")


def test_an_altered_table_compares_by_meaning(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    conn.executescript("CREATE TABLE t (a INTEGER); ALTER TABLE t ADD COLUMN b TEXT DEFAULT 'x';")
    assert read(conn) == from_sql("CREATE TABLE t (a INTEGER, b TEXT DEFAULT 'x');")
    conn.close()
