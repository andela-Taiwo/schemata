# Plan

Schemata is built in sessions, each with a clear success test. Later sessions build on
earlier ones, and no layer starts until the one below passes its gates.

## How correctness is proven

- **SQLite is the referee.** A seeded generator makes pairs of schemas (tables, column types
  and affinities, `NOT NULL`, defaults, primary keys including `WITHOUT ROWID`, unique
  constraints, indexes including partial and expression indexes, foreign keys, triggers and
  views) and fills the old one with generated rows. The migration is applied, and then:
  the database's schema, read through SQLite's `PRAGMA` reports, must equal a fresh database
  built from the new schema; every row must survive with its values in every kept column; and
  `PRAGMA integrity_check` and `PRAGMA foreign_key_check` must pass.
- **Failure leaves nothing behind.** Each migration is also made to fail at every one of its
  steps, and the database must be byte for byte what it was before.
- **Planted bugs.** Deliberately broken diffs and migrations that the checks must catch.

Every claim is stated with its bounds: "correct on N generated schema pairs of this shape,
against SQLite 3.x", never "safe".

## The numbers

- **Migrations:** zero differences from the target schema and zero lost or changed rows on
  10,000 generated schema pairs with data.
- **Atomicity:** the database unchanged after a failure injected at every step of 1,000
  generated migrations.
- **Speed:** a 1 GB table rebuilt within a stated budget, with benchmarks that fail the build
  on regression.
- **Teeth:** at least 12 planted bugs, each caught:
  1. a new `NOT NULL` column added without a default;
  2. a changed column type applied with no rebuild, so the type stays old;
  3. a rebuild that copies columns by position instead of by name;
  4. indexes not recreated after a rebuild;
  5. triggers or views dropped by a rebuild and not restored;
  6. foreign keys not checked after a rebuild;
  7. `WITHOUT ROWID` lost in a rebuild;
  8. a dropped column's index left behind;
  9. a rename treated as a drop and an add, losing the column's data;
  10. the migration not run in one transaction, so a failure leaves half of it;
  11. defaults compared as text, so `0` and `'0'` look the same;
  12. a partial index's condition ignored when comparing schemas.

## Sessions

| # | Session | Success |
|---|---|---|
| 1 | The complete schema model: types and affinity, `WITHOUT ROWID`, unique constraints, partial and expression indexes, collations, triggers and views, and comparing two models with every difference named | Two databases compare equal exactly when SQLite reports the same schema, on 10,000 generated pairs; bugs 11 and 12 caught |
| 2 | Table rebuilds: SQLite's documented procedure, columns copied by name, indexes, triggers and views restored, foreign keys checked | Zero differences and zero lost rows on 10,000 pairs; bugs 1 to 8 caught |
| 3 | Safety: one transaction, failure injected at every step, and the database unchanged afterwards | Unchanged after every injected failure on 1,000 migrations; bug 10 caught |
| 4 | Renames: declared renames of tables and columns kept with their data, and the diff refusing to guess | Every declared rename keeps its data; bug 9 caught |
| 5 | The command line: `diff`, `apply`, `check`, `plan`, a migration history table, and readable output | The same results through the command as through the library |
| 6 | An independent checker that compares a database with a schema from SQLite's reports alone, without importing the migration code | The checker agrees with the tests on every generated pair |
| 7 | Scale: the 1 GB table, profiling and benchmarks | Within budget; benchmarks fail the build on regression |

## Out of scope

Databases other than SQLite, data transformations beyond copying columns, online migrations
with concurrent writers, and an ORM. The hours go to never losing a row.
