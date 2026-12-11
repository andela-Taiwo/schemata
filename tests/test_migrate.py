"""Migrations, checked by SQLite: the migrated database must report the target schema, and
every row must survive.
"""

import sqlite3
from dataclasses import dataclass, field

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from schemata.migrate import UnsupportedChange, apply, plan
from schemata.schema import from_sql, quote, read

SETTINGS = settings(max_examples=300, deadline=None, derandomize=True)


def _migrate(old_sql: str, new_sql: str) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(old_sql)
    apply(conn, plan(read(conn), from_sql(new_sql)))
    return conn


def test_a_new_column_keeps_every_row_and_gets_its_default() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (1), (2);")
    new = "CREATE TABLE t (a INTEGER, b TEXT NOT NULL DEFAULT 'x');"
    migration = plan(read(conn), from_sql(new))
    assert migration.summary == ("add column t.b",)
    apply(conn, migration)
    assert read(conn) == from_sql(new)
    assert conn.execute("SELECT a, b FROM t ORDER BY rowid").fetchall() == [(1, "x"), (2, "x")]


def test_tables_and_indexes_come_and_go() -> None:
    old = "CREATE TABLE a (x INTEGER); CREATE INDEX a_x ON a(x); CREATE TABLE gone (y TEXT);"
    new = "CREATE TABLE a (x INTEGER); CREATE INDEX a_x2 ON a(x); CREATE TABLE fresh (z REAL);"
    assert read(_migrate(old, new)) == from_sql(new)


def test_a_changed_index_is_dropped_and_made_again() -> None:
    old = "CREATE TABLE a (x INTEGER, y INTEGER); CREATE INDEX i ON a(x);"
    new = "CREATE TABLE a (x INTEGER, y INTEGER); CREATE INDEX i ON a(x, y);"
    assert read(_migrate(old, new)) == from_sql(new)


@pytest.mark.parametrize(
    ("new", "problem"),
    [
        ("CREATE TABLE t (a TEXT, b INTEGER);", "table 't': column 'a' changed"),
        ("CREATE TABLE t (a INTEGER);", "table 't': column 'b' dropped"),
        ("CREATE TABLE t (c INTEGER, a INTEGER, b INTEGER);", "column 'c' added before the end"),
        ("CREATE TABLE t (a INTEGER, b INTEGER, c INTEGER NOT NULL);", "NOT NULL with no default"),
        (
            "CREATE TABLE t (a INTEGER, b INTEGER, c INTEGER NOT NULL DEFAULT NULL);",
            "NOT NULL with no default",
        ),
        ("CREATE TABLE t (a INTEGER, b INTEGER UNIQUE);", "unique constraint changed"),
        ("CREATE TABLE t (a INTEGER PRIMARY KEY, b INTEGER);", "column 'a' changed"),
        ("CREATE TABLE t (a INTEGER, b INTEGER) STRICT;", "WITHOUT ROWID or STRICT changed"),
    ],
)
def test_changes_that_need_a_rebuild_are_refused_by_name(new: str, problem: str) -> None:
    old = from_sql("CREATE TABLE t (a INTEGER, b INTEGER);")
    with pytest.raises(UnsupportedChange) as caught:
        plan(old, from_sql(new))
    assert any(problem in line for line in caught.value.changes), caught.value.changes


def test_a_failing_migration_changes_nothing() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (1);")
    before = read(conn)
    migration = plan(before, from_sql("CREATE TABLE t (a INTEGER, b TEXT); CREATE TABLE u (z);"))
    broken = type(migration)((*migration.statements, "THIS IS NOT SQL"), migration.summary)
    with pytest.raises(sqlite3.Error):
        apply(conn, broken)
    assert read(conn) == before
    assert conn.execute("SELECT * FROM t").fetchall() == [(1,)]


# Generated schemas, data, and supported changes.
TYPES = ["INTEGER", "TEXT", "REAL", ""]
DEFAULTS = [None, "0", "'x'", "1.5", "NULL"]


@dataclass
class Col:
    name: str
    type: str
    not_null: bool
    default: str | None

    def sql(self) -> str:
        out = quote(self.name)
        out += f" {self.type}" if self.type else ""
        out += " NOT NULL" if self.not_null else ""
        out += f" DEFAULT {self.default}" if self.default is not None else ""
        return out


@dataclass
class Design:
    tables: dict[str, list[Col]] = field(default_factory=dict)
    indexes: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)

    def sql(self) -> str:
        parts = [
            f"CREATE TABLE {quote(t)} ({', '.join(c.sql() for c in cols)});"
            for t, cols in self.tables.items()
        ]
        parts += [
            f"CREATE INDEX {quote(i)} ON {quote(t)} ({', '.join(quote(c) for c in cols)});"
            for i, (t, cols) in self.indexes.items()
        ]
        return "\n".join(parts)

    def copy(self) -> "Design":
        return Design(
            {t: [Col(**vars(c)) for c in cols] for t, cols in self.tables.items()},
            dict(self.indexes),
        )


def _column(draw: st.DrawFn, name: str) -> Col:
    return Col(
        name, draw(st.sampled_from(TYPES)), draw(st.booleans()), draw(st.sampled_from(DEFAULTS))
    )


@st.composite
def designs(draw: st.DrawFn) -> Design:
    design = Design()
    for t in range(draw(st.integers(1, 3))):
        design.tables[f"t{t}"] = [_column(draw, f"c{c}") for c in range(draw(st.integers(1, 4)))]
    for i in range(draw(st.integers(0, 3))):
        table = draw(st.sampled_from(sorted(design.tables)))
        names = [c.name for c in design.tables[table]]
        cols = draw(st.lists(st.sampled_from(names), min_size=1, max_size=2, unique=True))
        design.indexes[f"i{i}"] = (table, tuple(cols))
    return design


@st.composite
def supported_pairs(draw: st.DrawFn) -> tuple[Design, Design]:
    old = draw(designs())
    new = old.copy()
    for step in range(draw(st.integers(1, 4))):
        kind = draw(
            st.sampled_from(["add-table", "drop-table", "add-column", "add-index", "drop-index"])
        )
        if kind == "add-table":
            new.tables[f"n{step}"] = [
                _column(draw, f"c{c}") for c in range(draw(st.integers(1, 3)))
            ]
        elif kind == "drop-table" and len(new.tables) > 1:
            gone = draw(st.sampled_from(sorted(new.tables)))
            del new.tables[gone]
            new.indexes = {i: v for i, v in new.indexes.items() if v[0] != gone}
        elif kind == "add-column":
            table = draw(st.sampled_from(sorted(new.tables)))
            col = _column(draw, f"a{step}")
            if col.not_null and col.default in (None, "NULL"):
                col.default = "0"
            new.tables[table].append(col)
        elif kind == "add-index":
            table = draw(st.sampled_from(sorted(new.tables)))
            names = [c.name for c in new.tables[table]]
            cols = draw(st.lists(st.sampled_from(names), min_size=1, max_size=2, unique=True))
            new.indexes[f"x{step}"] = (table, tuple(cols))
        elif kind == "drop-index" and new.indexes:
            del new.indexes[draw(st.sampled_from(sorted(new.indexes)))]
    return old, new


def _fill(conn: sqlite3.Connection, design: Design, rows: int) -> None:
    for table, cols in design.tables.items():
        for r in range(rows):
            values = [r if c.type in ("INTEGER", "REAL", "") else f"v{r}" for c in cols]
            marks = ", ".join("?" for _ in cols)
            conn.execute(f"INSERT INTO {quote(table)} VALUES ({marks})", values)


@SETTINGS
@given(supported_pairs(), st.integers(0, 4))
def test_supported_migrations_reach_the_target_and_keep_every_row(
    pair: tuple[Design, Design], rows: int
) -> None:
    old, new = pair
    conn = sqlite3.connect(":memory:")
    conn.executescript(old.sql())
    _fill(conn, old, rows)
    kept = {t: [c.name for c in cols] for t, cols in old.tables.items() if t in new.tables}
    before = {
        t: conn.execute(
            f"SELECT {', '.join(quote(c) for c in cols)} FROM {quote(t)} ORDER BY rowid"
        ).fetchall()
        for t, cols in kept.items()
    }
    apply(conn, plan(read(conn), from_sql(new.sql())))
    assert read(conn) == from_sql(new.sql()), new.sql()
    for t, cols in kept.items():
        after = conn.execute(
            f"SELECT {', '.join(quote(c) for c in cols)} FROM {quote(t)} ORDER BY rowid"
        ).fetchall()
        assert after == before[t], t
        for col in new.tables[t][len(cols) :]:
            # SQLite works out the stored default, with the column's affinity applied.
            probe = sqlite3.connect(":memory:")
            probe.execute(f"CREATE TABLE p (x INTEGER, {col.sql().replace(' NOT NULL', '')})")
            probe.execute("INSERT INTO p (x) VALUES (1)")
            expected = probe.execute(f"SELECT {quote(col.name)} FROM p").fetchone()[0]
            values = {v for (v,) in conn.execute(f"SELECT {quote(col.name)} FROM {quote(t)}")}
            assert values <= {expected}, (t, col)


@SETTINGS
@given(designs(), st.data())
def test_changed_or_dropped_columns_are_always_refused(old: Design, data: st.DataObject) -> None:
    new = old.copy()
    table = data.draw(st.sampled_from(sorted(new.tables)))
    cols = new.tables[table]
    if data.draw(st.booleans()) and len(cols) > 1:
        gone = cols.pop(data.draw(st.integers(0, len(cols) - 1)))
        new.indexes = {
            i: v for i, v in new.indexes.items() if not (v[0] == table and gone.name in v[1])
        }
    else:
        col = cols[data.draw(st.integers(0, len(cols) - 1))]
        col.type = "BLOB" if col.type != "BLOB" else "TEXT"
    with pytest.raises(UnsupportedChange):
        plan(from_sql(old.sql()), from_sql(new.sql()))
