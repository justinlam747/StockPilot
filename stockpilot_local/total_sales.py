"""Forecast weekly totals while retaining the original store reporting coverage."""

from collections import Counter, defaultdict, deque
from datetime import date
from statistics import fmean, median

from .history import WEEK, group_rows, historical_period, history_range


TOTAL_SCOPE = "total-sales"
MODEL_ID = "weekly"
METHODS = {"last-week": "Last week’s sales", "recent-trend": "Recent trend",
           "store-trend": "Normalized store trend"}
MIN_COMPARISONS = 2
SELECTION_WINDOW = 8
STORE_TREND_WEEKS = 4


def store_weeks(rows):
    totals = Counter()
    for row in rows:
        totals[row["week"], row["store"]] += row["units_sold"]
    return [dict(week=week, item="Total sales", store=store, units_sold=units, in_stock=True)
            for (week, store), units in sorted(totals.items())]


def weekly_totals(rows):
    return [{**row, "store": "All stores"} for row in
            store_weeks({**row, "store": "All stores"} for row in rows)]


def change_rate(current, previous):
    # Stabilize rate estimates for very small sales counts and bound exceptional jumps.
    return max(-0.5, min(0.5, (current - previous) / max(previous, 1)))


def candidates(last, previous, observed):
    matched = last.keys() & previous.keys()
    rates = {store: change_rate(last[store], previous[store]) for store in sorted(matched)}
    shared = median(rates.values()) if rates else 0
    normalized = 0
    sparse = 0
    for store, units in last.items():
        weight = min(1, (observed[store] - 1) / (STORE_TREND_WEEKS - 1)) if store in rates else 0
        sparse += int(weight < 1)
        rate = weight * rates.get(store, shared) + (1 - weight) * shared
        normalized += units * (1 + rate)
    total = sum(last.values())
    delta = sum(last[store] - previous[store] for store in matched)
    forecasts = {"last-week": total, "recent-trend": max(0, total + delta),
                 "store-trend": round(normalized, 6)}
    return forecasts, sparse


def one_week_forecasts(stores_by_week, record):
    errors = {method: deque(maxlen=SELECTION_WINDOW) for method in METHODS}
    observed = Counter()
    prev, last = {}, {}
    for week, current in stores_by_week.items():
        if last:
            predictions, sparse = candidates(last, prev, observed)
            selected = min(METHODS, key=lambda method: fmean(errors[method])) if (
                len(errors["last-week"]) >= MIN_COMPARISONS) else "last-week"
            # Score consistent coverage only. A blank store-week supplies no evidence of a zero.
            comparable = current is not None and current.keys() == last.keys()
            actual = sum(current.values()) if current is not None else None
            record(week, predictions, selected, actual, comparable, sparse, len(last))
            if comparable:
                for method, value in predictions.items():
                    errors[method].append(abs(value - actual))
        if current is not None:
            observed.update(current.keys())
            prev, last = last, current


def train_totals(rows, period):
    bounds = history_range(group_rows(weekly_totals(rows)))
    start, end = historical_period(bounds, period, 1)
    stores_by_week = defaultdict(dict)
    for row in rows:
        stores_by_week[date.fromisoformat(row["week"])][row["store"]] = row["units_sold"]
    stores_by_week = dict(sorted(stores_by_week.items()))
    next_week = max(stores_by_week) + WEEK
    stores_by_week[next_week] = None
    weeks, errors, future = [], defaultdict(list), {}

    def record(week, predictions, selected, actual, comparable, sparse, store_count):
        if not (start <= week <= end or week == next_week):
            return
        value = predictions[selected]
        frame = {"week": week.isoformat(), "method": selected, "stores": [
            {"id": "All stores", "actual": actual, "available": comparable, "forecasts": {MODEL_ID: value}}]}
        if week == next_week:
            future.update(frame=frame, sparse=sparse, store_count=store_count)
            return
        weeks.append(frame)
        if comparable:
            for method, prediction in {**predictions, MODEL_ID: value}.items():
                errors[method].append(abs(prediction - actual))

    one_week_forecasts(stores_by_week, record)
    mae = {method: round(fmean(errors[method]), 6) if errors[method] else None for method in [MODEL_ID, *METHODS]}
    count = len(errors[MODEL_ID])
    return {
        "scope": TOTAL_SCOPE, "item": "Total sales", "source": {"kind": "upload", "name": "Uploaded weekly sales"},
        "stores": [{"id": "All stores", "name": "All stores"}], "models": [{"id": MODEL_ID, "name": "Weekly forecast"}],
        "weeks": weeks, "next": future["frame"], "historyRange": bounds,
        "forecastRange": {"start": start.isoformat(), "end": end.isoformat()},
        "scores": [{"store": None, "count": count, "excluded": len(weeks) - count, "mae": {MODEL_ID: mae[MODEL_ID]}}],
        "training": {"method": METHODS[future["frame"]["method"]], "selectionWeeks": SELECTION_WINDOW,
                     "methods": [{"name": name, "mae": mae[key]} for key, name in METHODS.items()],
                     "sparseStores": future["sparse"], "reportingStores": future["store_count"]},
    }
