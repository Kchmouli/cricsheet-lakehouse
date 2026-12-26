"""Local editorial dates in India."""

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def india_today():
    return datetime.now(IST).date()


def eligible(day, today, away=()):
    return day >= today and ((day - today).days <= 1 or day in away)


def away_option(parser):
    parser.add_argument(
        "--away-date",
        action="append",
        type=date.fromisoformat,
        default=[],
        help="Allow advance work for this unavailable date only (repeatable YYYY-MM-DD)",
    )


def window(today, away):
    return max([2, *[(day - today).days + 1 for day in away]])
