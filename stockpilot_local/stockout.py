"""Turn a one-week demand estimate and closing stock into stockout alerts."""

from datetime import date
from math import floor

from .history import WEEK, group_rows
from .parameters import XGB_OPTIONS
from .xgb import fit_week, training_examples


def stock_target(demand):
    return floor(demand) + 1


def stockout_report(rows, parameters=None):
    groups = group_rows(rows)
    stock_week = max(next(iter(groups.values())))
    store_ids = sorted(groups)
    frame, _, _ = fit_week(training_examples(groups, store_ids), stock_week + WEEK, len(store_ids),
                           {**XGB_OPTIONS, **(parameters or {})})
    snapshot = stock_week.isoformat()
    latest = {row["store"]: row.get("on_hand") for row in rows if row["week"] == snapshot}
    stores = []
    for cell in frame["stores"]:
        name, demand = cell["id"], cell["forecasts"]["xgboost"]
        stores.append(dict(store=name, onHand=latest[name], demand=demand, stockTarget=stock_target(demand)))
    report = {
        "item": rows[0]["item"], "week": frame["week"], "stockWeek": snapshot,
        "stores": stores, "alerts": recommend(stores),
    }
    report["email"] = email_summary(report)
    return report


def recommend(stores):
    # Keep each donor strictly above its point forecast. Reserve a donor's
    # stock as soon as it is allocated so later alerts use only its remaining surplus.
    balance = {row["store"]: row["onHand"] - stock_target(row["demand"])
               for row in stores if row["onHand"] is not None}
    remaining = {name: units for name, units in balance.items() if units > 0}
    alerts = []
    for store in sorted(balance, key=lambda name: (balance[name], name)):
        units = -balance[store]
        if units <= 0:
            break
        donor = max(remaining, key=remaining.get, default=None)
        if donor is not None and remaining[donor] >= units:
            remaining[donor] -= units
            alerts.append(dict(action="transfer", store=store, units=units, fromStore=donor))
        else:
            alerts.append(dict(action="reorder", store=store, units=units))
    return alerts


def email_summary(report):
    week = date.fromisoformat(report["week"])
    item = " ".join(report["item"].splitlines())
    subject = f"Stockout alert — {item} — {week:%Y-%m-%d}"
    lines = [f"{report['item']} · Week of {week:%B %d, %Y}", ""]
    stores = {row["store"]: row for row in report["stores"]}
    for alert in report["alerts"]:
        store = stores[alert["store"]]
        action = f"Transfer {alert['units']} from {alert['fromStore']}" if alert["action"] == "transfer" else f"Reorder {alert['units']}"
        lines.append(f"{alert['store']} — {action}. On hand: {store['onHand']}. "
                     f"Weekly stock target: {stock_target(store['demand'])}.")
    missing = sum(row["onHand"] is None for row in stores.values())
    if missing:
        lines.extend(["", f"{missing} store(s) had no closing stock and could not be assessed."])
    lines.extend(["", "Confirm stock, incoming deliveries, and arrival timing before acting."])
    return {"subject": subject, "body": "\n".join(lines)}
