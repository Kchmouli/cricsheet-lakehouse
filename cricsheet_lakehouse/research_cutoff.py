"""Restrict research reads to games that had finished before the posting day."""


def restrict(catalog, store, before):
    """Mask all match-linked tables on these two read-only connections.

    The underlying revisions remain those of the supplied archive. A start
    date alone cannot establish completion of a multi-day match.
    """
    catalog.execute(
        """CREATE TEMP TABLE matches AS SELECT m.* FROM main.matches m
        JOIN main.match_dates d USING(match_id)
        WHERE d.end_date>=m.date AND d.end_date<?""",
        (before,),
    )
    catalog.execute("CREATE UNIQUE INDEX temp.replay_id ON matches(match_id)")
    catalog.execute("CREATE INDEX temp.replay_date ON matches(date)")
    catalog.execute("CREATE INDEX temp.replay_event ON matches(competition,season)")
    tables = list(
        catalog.execute("""SELECT name FROM main.sqlite_master
        WHERE type='table' AND name NOT IN ('matches','checkpoint')""")
    )
    for (name,) in tables:
        quoted = '"' + name.replace('"', '""') + '"'
        if any(
            r[1] == "match_id"
            for r in catalog.execute(f"PRAGMA main.table_info({quoted})")
        ):
            catalog.execute(f"""CREATE TEMP VIEW {quoted} AS
                SELECT src.* FROM main.{quoted} AS src WHERE EXISTS
                (SELECT 1 FROM temp.matches AS allowed WHERE allowed.match_id=src.match_id)""")
    store.execute("CREATE TEMP TABLE replay_sources(id TEXT PRIMARY KEY)")
    store.executemany(
        "INSERT INTO replay_sources VALUES(?)",
        catalog.execute("SELECT match_id FROM matches"),
    )
    # Unary + disqualifies the kind-only prefix of the history index. With it
    # SQLite scans heads once and looks up revisions by their primary key.
    store.execute("""CREATE TEMP VIEW latest AS SELECT r.* FROM main.latest r
        JOIN temp.replay_sources s ON s.id=r.subject WHERE +r.kind='match'""")
