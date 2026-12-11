# 0001: SQLite is the referee

## Status

Accepted

## Context

A migration that is wrong usually still runs. A column type that didn't change, an index
that was dropped during a rebuild, a trigger that wasn't put back, or rows copied into the
wrong columns all leave a database that opens and answers queries. Comparing schema text
doesn't help: SQLite stores the text you typed, edits it in place for `ALTER TABLE`, and two
different texts can mean the same schema.

## Decision

- SQLite is the referee. Schemas are compared through what SQLite reports about them
  (`PRAGMA table_xinfo`, `index_list`, `index_xinfo`, `foreign_key_list` and the rest), never
  through the stored SQL text.
- A schema written as SQL is read by running it in a fresh in-memory database and reading
  SQLite's reports, so "what this SQL means" is SQLite's answer, not ours.
- After a migration, the migrated database must report the same schema as a fresh database
  built from the target, and every row must survive.
- Schema pairs and data are generated from a fixed seed, and every difference is shrunk and
  kept as a test.

## Consequences

- Every claim rests on SQLite's own understanding of the schema.
- Results are tied to the SQLite version, recorded with each claim.
- Properties SQLite does not report (such as the exact text of a `CHECK` constraint) are
  compared through the parsed SQL instead, and named where they are.
