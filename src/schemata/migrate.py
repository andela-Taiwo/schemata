"""The difference between two schemas, and migration SQL for the changes SQLite makes in place.

Supported so far, each as SQLite does it without rebuilding a table:

- a new table: `CREATE TABLE`, using the new schema's own SQL;
- a dropped table: `DROP TABLE`;
- a new column at the end of a table: `ALTER TABLE ... ADD COLUMN`, when SQLite allows it
  (not part of a primary key or a unique constraint, no foreign key, and a default if it is
  NOT NULL);
- a new or dropped index made by `CREATE INDEX` (a changed one is dropped and created again).

Anything else (a changed or dropped column, a new column anywhere but the end, a changed
primary key, foreign key or constraint) needs a table rebuild, which is not built yet: it is
refused with every such change named, never half-migrated.

Statements run in one transaction: all of them, or none.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from schemata.schema import Column, Schema, Table, quote


class UnsupportedChange(ValueError):
    """The migration needs something not built yet; `changes` names each one."""

    def __init__(self, changes: list[str]) -> None:
        super().__init__("\n".join(changes))
        self.changes = changes


@dataclass(frozen=True)
class Plan:
    statements: tuple[str, ...]
    summary: tuple[str, ...]  # one line per change, for people


def _add_column_sql(table: str, column: Column) -> str:
    sql = f"ALTER TABLE {quote(table)} ADD COLUMN {quote(column.name)}"
    if column.type:
        sql += f" {column.type}"
    if column.not_null:
        sql += " NOT NULL"
    if column.default is not None:
        sql += f" DEFAULT {column.default}"
    return sql


def _column_changes(old: Table, new: Table, problems: list[str]) -> list[Column]:
    """The columns to add at the end; anything that needs a rebuild goes into problems."""
    width = len(old.columns)
    if new.columns[:width] != old.columns:
        old_names = [c.name for c in old.columns]
        new_names = [c.name for c in new.columns]
        for c in old.columns:
            if c.name not in new_names:
                problems.append(f"table {old.name!r}: column {c.name!r} dropped")
            elif new.column(c.name) != c:
                problems.append(f"table {old.name!r}: column {c.name!r} changed")
        if [n for n in new_names if n in old_names] != [n for n in old_names if n in new_names]:
            problems.append(f"table {old.name!r}: columns reordered")
        for c in new.columns[:width]:
            if c.name not in old_names:
                problems.append(f"table {old.name!r}: column {c.name!r} added before the end")
        return []
    added = list(new.columns[width:])
    fk_columns = {c for fk in new.foreign_keys for c in fk.columns}
    for c in added:
        if c.primary_key:
            problems.append(f"table {old.name!r}: new column {c.name!r} is part of the primary key")
        if c.not_null and (c.default is None or c.default.upper() == "NULL"):
            problems.append(
                f"table {old.name!r}: new column {c.name!r} is NOT NULL with no default"
            )
        if c.name in fk_columns:
            problems.append(f"table {old.name!r}: new column {c.name!r} has a foreign key")
    if old.foreign_keys != new.foreign_keys and not any(c.name in fk_columns for c in added):
        problems.append(f"table {old.name!r}: foreign keys changed")
    if (old.without_rowid, old.strict) != (new.without_rowid, new.strict):
        problems.append(f"table {old.name!r}: WITHOUT ROWID or STRICT changed")
    return added


def plan(old: Schema, new: Schema) -> Plan:
    """The statements that turn a database with the old schema into one with the new."""
    problems: list[str] = []
    statements: list[str] = []
    summary: list[str] = []

    dropped_tables = sorted(set(old.tables) - set(new.tables))
    created_tables = sorted(set(new.tables) - set(old.tables))
    kept = sorted(set(old.tables) & set(new.tables))

    # Indexes made by constraints change only with their table, which needs a rebuild.
    for name in sorted(set(old.indexes) | set(new.indexes)):
        a, b = old.indexes.get(name), new.indexes.get(name)
        made_by_constraint = (a is not None and a.origin != "c") or (
            b is not None and b.origin != "c"
        )
        if not made_by_constraint or a == b:
            continue
        either = a if a is not None else b
        assert either is not None
        if either.table in kept:
            problems.append(f"table {either.table!r}: a primary key or unique constraint changed")

    for name in kept:
        added = _column_changes(old.tables[name], new.tables[name], problems)
        for column in added:
            statements.append(_add_column_sql(name, column))
            summary.append(f"add column {name}.{column.name}")

    old_user = {n: i for n, i in old.indexes.items() if i.origin == "c"}
    new_user = {n: i for n, i in new.indexes.items() if i.origin == "c"}
    drop_indexes = [
        n
        for n in sorted(old_user)
        if old_user[n].table not in dropped_tables
        and (n not in new_user or new_user[n] != old_user[n] or new_user[n].sql != old_user[n].sql)
    ]
    create_indexes = [
        n
        for n in sorted(new_user)
        if n not in old_user or new_user[n] != old_user[n] or new_user[n].sql != old_user[n].sql
    ]

    if problems:
        raise UnsupportedChange(problems)

    for name in drop_indexes:
        statements.insert(0, f"DROP INDEX {quote(name)}")
        summary.insert(0, f"drop index {name}")
    for name in dropped_tables:
        statements.append(f"DROP TABLE {quote(name)}")
        summary.append(f"drop table {name}")
    for name in created_tables:
        statements.append(new.tables[name].sql)
        summary.append(f"create table {name}")
    for name in create_indexes:
        sql = new_user[name].sql
        assert sql is not None
        statements.append(sql)
        summary.append(f"create index {name}")
    return Plan(tuple(statements), tuple(summary))


def apply(conn: sqlite3.Connection, migration: Plan) -> None:
    """Run a plan in one transaction: if any statement fails, nothing changes."""
    previous = conn.isolation_level
    conn.isolation_level = None
    try:
        conn.execute("BEGIN")
        try:
            for statement in migration.statements:
                conn.execute(statement)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.isolation_level = previous
