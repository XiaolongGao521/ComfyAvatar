"""Stage 7, measure: metrics/metrics.csv (date, account, followers, paid, revenue) and the five figures
the weekly review reads: followers, paid members, follower-to-paid conversion, revenue per paid
member, and the 30-day change in paid members. revenue is the month's revenue as of that date."""
import csv
from datetime import date, timedelta

from ..core import SetError

COLUMNS = ["date", "account", "followers", "paid", "revenue"]


def path_of(studio):
    return studio.root / "metrics" / "metrics.csv"


def add(studio, account, followers, paid, revenue, day=None):
    studio.load_account(account)
    day = day or studio.now().date().isoformat()
    try:
        date.fromisoformat(day)
    except ValueError:
        raise SetError("the date reads YYYY-MM-DD")
    if followers < 0 or paid < 0 or revenue < 0:
        raise SetError("followers, paid and revenue cannot be negative")
    path = path_of(studio)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLUMNS)
        w.writerow([day, account, followers, paid, f"{revenue:.2f}"])


def rows(studio):
    path = path_of(studio)
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            try:
                out.append({"date": date.fromisoformat(r["date"]), "account": r["account"], "followers": int(r["followers"]),
                            "paid": int(r["paid"]), "revenue": float(r["revenue"])})
            except (KeyError, ValueError):
                continue
    return sorted(out, key=lambda r: r["date"])


def at_or_before(history, day):
    older = [r for r in history if r["date"] <= day]
    return older[-1] if older else None


def summary(studio):
    """{account: {date, followers, paid, conversion, revenue_per_paid, paid_change_30d, paid_change_7d}} from each account's latest row."""
    by = {}
    for r in rows(studio):
        by.setdefault(r["account"], []).append(r)
    out = {}
    for account, history in by.items():
        last = history[-1]
        month, week = at_or_before(history, last["date"] - timedelta(days=30)), at_or_before(history, last["date"] - timedelta(days=7))
        out[account] = {
            "date": last["date"].isoformat(), "followers": last["followers"], "paid": last["paid"],
            "conversion": last["paid"] / last["followers"] if last["followers"] else None,
            "revenue_per_paid": last["revenue"] / last["paid"] if last["paid"] else None,
            "paid_change_30d": last["paid"] - month["paid"] if month else None,
            "paid_change_7d": last["paid"] - week["paid"] if week else None,
        }
    return out
