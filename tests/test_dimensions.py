import os
import unittest
from collections import Counter
from datetime import timedelta
from pathlib import Path

from cricsheet_lakehouse.dimensions import keyed_matches


@unittest.skipUnless(os.getenv("DIMENSIONS_RUN"), "Requires calendar and series snapshot")
class DimensionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cricsheet_lakehouse.spark import session

        spark = session()
        cls.addClassCleanup(spark.stop)
        root = Path(os.environ["DIMENSIONS_RUN"])
        read = lambda path: spark.read.format("delta").load(path.resolve().as_uri())
        cls.calendar = read(root / "dim_calendar")
        cls.series = read(root / "dim_series")
        cls.matches = read(Path(os.environ["SILVER_RUN"]) / "dim_match")

    def test_all_calendar_dates(self):
        first, last = self.matches.selectExpr("min(start_date)", "max(end_date)").first()
        rows = self.calendar.orderBy("date").collect()
        self.assertEqual(len(rows), (last-first).days + 1)
        for offset, r in enumerate(rows):
            day = first + timedelta(days=offset)
            self.assertEqual((r.date, r.date_key), (day, int(day.strftime("%Y%m%d"))))
            self.assertEqual((r.iso_year, r.iso_week, r.iso_day), tuple(day.isocalendar()))
            self.assertEqual(r.is_weekend, day.weekday() >= 5)
            self.assertEqual(r.quarter, (day.month-1)//3+1)

    def test_all_series(self):
        expected = Counter()
        for r in self.matches.select("event_name", "season", "match_id").collect():
            expected[r.event_name, r.season, r.match_id if not r.event_name else None] += 1
        rows = self.series.collect()
        self.assertEqual(len({r.series_key for r in rows}), len(rows))
        for r in rows:
            fallback = r.series_key.removeprefix("match:") if r.is_unnamed else None
            self.assertEqual(expected.pop((r.event_name, r.season, fallback)), r.match_count)
            self.assertEqual(r.season_start_year, int(r.season[:4]))
            self.assertEqual(r.season_end_year, int(r.season[:4]) + int("/" in r.season))
        self.assertFalse(expected)

    def test_ipl_seasons(self):
        matches = keyed_matches(self.matches).where("event_name = 'Indian Premier League'")
        rows = matches.join(self.series.select("series_key", "season_start_year",
                                               "season_end_year"), "series_key")
        self.assertEqual(rows.select("series_key").distinct().count(), 19)
        opener = rows.where("match_id='335982'").first()
        self.assertEqual((opener.date_key, opener.season, opener.season_start_year,
                          opener.season_end_year), (20080418, "2007/08", 2007, 2008))
