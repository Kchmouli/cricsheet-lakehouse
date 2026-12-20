"""Build the Silver calendar and event-season dimensions without rewriting matches."""
import argparse
import json
import uuid
from pathlib import Path


def calendar(spark, start, end):
    from pyspark.sql import functions as F

    if not start or not end or end < start:
        raise ValueError("Invalid calendar span")
    return (spark.range(1)
            .select(F.explode(F.sequence(F.lit(start), F.lit(end))).alias("date"))
            .selectExpr("cast(date_format(date,'yyyyMMdd') as int) as date_key", "date",
                        "year(date) as year", "month(date) as month", "dayofmonth(date) as day",
                        "date_format(date,'MMMM') as month_name", "date_format(date,'EEEE') as day_name",
                        "quarter(date) as quarter", "weekofyear(date) as iso_week",
                        "year(date_add(date, 3 - weekday(date))) as iso_year",
                        "weekday(date)+1 as iso_day", "weekday(date)>=5 as is_weekend"))


def keyed_matches(matches):
    """Shared join expression for future Gold models. Keep source season strings."""
    from pyspark.sql import functions as F

    named = F.coalesce(F.length(F.trim("event_name")) > 0, F.lit(False))
    natural = F.to_json(F.array("event_name", "season"))
    key = F.when(named, F.concat(F.lit("event:"), F.sha2(natural, 256))).otherwise(
        F.concat(F.lit("match:"), F.col("match_id")))
    return (matches.withColumn("series_key", key)
            .withColumn("is_unnamed", ~named)
            .withColumn("date_key", F.date_format("start_date", "yyyyMMdd").cast("int"))
            .withColumn("end_date_key", F.date_format("end_date", "yyyyMMdd").cast("int")))


def series(keyed):
    from pyspark.sql import functions as F

    return (keyed.groupBy("series_key", "event_name", "season", "is_unnamed")
            .agg(F.count("*").alias("match_count"), F.min("start_date").alias("first_match_date"),
                 F.max("end_date").alias("last_match_date"),
                 F.sort_array(F.collect_set("match_type")).alias("formats"),
                 F.sort_array(F.collect_set("gender")).alias("genders"))
            .withColumn("season_start_year", F.substring("season", 1, 4).cast("int"))
            .withColumn("season_end_year", F.expr(
                "season_start_year + if(instr(season, '/') > 0, 1, 0)")))


def build(spark, root):
    from pyspark.sql import functions as F

    src = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    dest = root.parent / ("dimensions-" + uuid.uuid4().hex)

    def read(path):
        return spark.read.format("delta").load(path.resolve().as_uri())

    def write(data, name):
        path = dest / name
        data.write.format("delta").save(path.resolve().as_uri())
        return read(path)

    matches = keyed_matches(read(root / "dim_match")).cache()
    try:
        start, end, count = matches.agg(F.min("start_date"), F.max("end_date"), F.count("*")).first()
        if count != src["counts"]["dim_match"] or matches.where(
                "season IS NULL OR NOT (season RLIKE '^[0-9]{4}(/[0-9]{2})?$') "
                "OR end_date < start_date").limit(1).count():
            raise ValueError("Review source count, dates or season syntax")
        dates = write(calendar(spark, start, end), "dim_calendar")
        groups = write(series(matches), "dim_series")
        days = (end - start).days + 1
        if tuple(dates.selectExpr("count(*)", "count(distinct date_key)").first()) != (days, days):
            raise ValueError("Calendar gap or duplicate")
        n, distinct, total, unnamed = groups.selectExpr(
            "count(*)", "count(distinct series_key)", "sum(match_count)", "count_if(is_unnamed)").first()
        if n != distinct or total != count or groups.where(
                "instr(season,'/') > 0 AND int(right(season,2)) != season_end_year % 100").limit(1).count():
            raise ValueError("Invalid event-season grouping or year suffix")
        joined = (matches.join(groups.select("series_key"), "series_key")
                  .join(dates.select("date_key"), "date_key")
                  .join(dates.selectExpr("date_key as end_date_key"), "end_date_key"))
        if joined.select("match_id").distinct().count() != count:
            raise ValueError("Match coverage failed")
        report = dict(silver_run=str(root), start=str(start), end=str(end), matches=count,
                      days=days, series_rows=n, named=n-unnamed, unnamed=unnamed)
        tmp = dest / "pending.json"
        tmp.write_text(json.dumps(report, indent=2), encoding="utf-8")
        tmp.rename(dest / "manifest.json")
        return dest, report
    finally:
        matches.unpersist()


if __name__ == "__main__":
    from .spark import session
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("silver_run", type=Path)
    args = parser.parse_args()
    spark = session()
    try:
        print(*build(spark, args.silver_run))
    finally:
        spark.stop()
