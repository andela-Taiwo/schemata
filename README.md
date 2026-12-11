# Schemata

Schema migrations for SQLite, worked out from two schemas. Keep your schema as SQL, change
it, and Schemata writes the migration that turns a database with the old schema into one
with the new, keeping every row, and applies it safely:

```bash
schemata diff schema_v1.sql schema_v2.sql > 002_add_orders.sql
schemata apply app.db 002_add_orders.sql   # all or nothing
schemata check app.db schema_v2.sql        # does the database match?
```

> **Status: foundation only.** The project layout, tooling, reading a database's schema into
> a model (tables, columns, keys, defaults, indexes, foreign keys), and migrations for the
> simple changes SQLite can make in place (new and dropped tables, new columns at the end, new
> and dropped indexes) exist and are tested against SQLite itself. Table rebuilds, renames,
> foreign keys and triggers during a rebuild, and the command line are not built yet. See
> [the plan](docs/PLAN.md).

## What it will do

- **Diff two schemas** into a list of changes, and say which ones lose data.
- **Write the migration:** in-place `ALTER TABLE` where SQLite allows it, and SQLite's own
  documented table-rebuild procedure where it doesn't, with foreign keys, indexes, triggers
  and views put back.
- **Apply it safely:** in one transaction, with the foreign key check, and nothing changed
  if any step fails.
- **Detect renames** only when told, never by guessing.
- **Check** that a database matches a schema, and say exactly how it differs.

## How it is proven

- **SQLite is the referee.** After a migration, the old database's schema must equal a fresh
  database built from the new schema, compared through SQLite's own `PRAGMA` reports, and
  every row in every kept column must be unchanged. Checked over generated schema pairs and
  generated data.
- **Failure is tested too:** a migration made to fail at every step leaves the database
  exactly as it was.
- **Planted bugs.** Deliberately broken diffs and migrations that the checks must catch.

## What exists today

| Module | What it does |
|---|---|
| `schemata.schema` | A schema model read through SQLite's `PRAGMA` reports, from a database file or from SQL text run in a fresh in-memory database, so two schemas can be compared exactly |
| `schemata.migrate` | The difference between two schemas, and the migration SQL for the changes SQLite makes in place; any other change is refused, naming it |

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 (its built-in `sqlite3`).

```bash
make setup   # install locked dependencies
make check   # lint, format check, type check and tests
make help    # list every target
```

## Layout

```
src/schemata/  # the tool
tests/         # unit tests, and migrations checked against SQLite
docs/PLAN.md   # what is being built, in order, and the numbers it is held to
docs/adr/      # architecture decision records
```

## Licence

MIT. See [LICENSE](LICENSE).
