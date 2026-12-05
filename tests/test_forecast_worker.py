import json
from datetime import date, timedelta

import pytest
from xgboost import XGBRegressor

from stockpilot_local import store
from stockpilot_local.stockout import recommend, stock_target
from stockpilot_local.total_sales import candidates
from stockpilot_local.worker import parse_csv, process_request
from stockpilot_local.window import train_window
from stockpilot_local.xgb import predict_next, train_item


def dataset():
    weeks = [(date(2025, 1, 6) + timedelta(weeks=i)).isoformat() for i in range(8)]
    rows = [f'{week},"../../Black, cardigan",Montréal,{i}' for i, week in enumerate(weeks)]
    return "week,item,store,units_sold\n" + "\n".join([*rows, "2025-01-06,Other,Toronto,10"])


def test_total_sales_aggregates_all_items_and_stores_and_refits_next_week(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    weeks = [(date(2025, 1, 6) + timedelta(weeks=i)).isoformat() for i in range(8)]
    rows = [f"{week},{item},{location},{i + value},false"
            for i, week in enumerate(weeks)
            for item, location, value in [("Hat", "East", 1), ("Hat", "West", 2), ("Coat", "East", 3)]]
    csv = "\n".join(["week,item,store,units_sold,in_stock", *rows])
    project = process_request({"csv": csv, "totalSales": True})
    result = project["result"]
    assert result["scope"] == "total-sales" and len(result["stores"]) == 1
    assert [week["stores"][0]["actual"] for week in result["weeks"]] == [18, 21, 24, 27]
    assert result["scores"][0]["count"] == 4
    assert result["next"]["week"] == "2025-03-03" and result["next"]["stores"][0]["actual"] is None
    assert process_request({"op": "rerun", "projectId": project["projectId"]})["result"] == result
    totals = "\n".join(["week,units_sold", *(f"{week},{3 * i + 6}" for i, week in enumerate(weeks))])
    single = process_request({"csv": totals, "totalSales": True})["result"]
    assert [week["stores"][0]["actual"] for week in single["weeks"]] == [18, 21, 24, 27]
    partial = "\n".join(["week,item,store,units_sold,in_stock", *[row for row in rows if row !=
                         f"{weeks[-1]},Hat,West,9,false"]])
    missing = process_request({"csv": partial, "totalSales": True})["result"]
    assert missing["weeks"][-1]["stores"][0]["actual"] == 18
    assert missing["weeks"][-1]["stores"][0]["available"] is False
    with pytest.raises(ValueError, match="Missing week"):
        process_request({"csv": "\n".join(totals.splitlines()[:2] + totals.splitlines()[3:]), "totalSales": True})


def test_sparse_store_uses_normalized_peer_trend_at_its_own_volume():
    forecasts, sparse = candidates({"East": 120, "West": 60, "New": 10},
                                   {"East": 100, "West": 50}, {"East": 6, "West": 4, "New": 1})
    assert sparse == 1
    assert forecasts == {"last-week": 190, "recent-trend": 220, "store-trend": 228}


def test_stockout_recommendations_reserve_donor_stock_and_ignore_unknown_inventory():
    assert [stock_target(demand) for demand in [0, 0.5, 1.9, 2.0]] == [1, 1, 2, 3]
    stores = [
        {"store": "Birch Crossing", "onHand": 0, "demand": 2.0},
        {"store": "Harbour Point", "onHand": 1, "demand": 2.3},
        {"store": "Old Mill", "onHand": 6, "demand": 2.0},
        {"store": "Parkside", "onHand": None, "demand": 4.0},
    ]
    assert recommend(stores) == [
        {"action": "transfer", "store": "Birch Crossing", "fromStore": "Old Mill", "units": 3},
        {"action": "reorder", "store": "Harbour Point", "units": 2},
    ]
    assert recommend([stores[-1]]) == []


def test_inventory_balance_survives_saved_reruns_and_does_not_use_stale_stock(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    header, *rows = dataset().splitlines()
    csv = "\n".join([header + ",on_hand", *(row + (",0" if i == 7 else ",") for i, row in enumerate(rows))])
    payload = {"csv": csv, "item": "../../Black, cardigan"}
    first = process_request(payload)
    report = first["result"]["stockout"]
    assert report["week"] == "2025-03-03"
    assert report["alerts"][0]["action"] == "reorder"
    target = report["stores"][0]["stockTarget"]
    assert isinstance(target, int) and target == report["alerts"][0]["units"]
    assert f"Weekly stock target: {target}" in report["email"]["body"]
    assert report == process_request({"op": "rerun", "projectId": first["projectId"]})["result"]["stockout"]
    prior, last, _ = rows[-3:]
    stale = csv.replace(prior + ",", prior + ",0").replace(last + ",0", last + ",")
    assert process_request({**payload, "csv": stale})["result"]["stockout"]["stores"][0]["onHand"] is None
    with pytest.raises(ValueError, match="on_hand"):
        parse_csv(csv.replace(last + ",0", last + ",-1"))


def test_selected_history_and_native_model_restore(tmp_path, monkeypatch):
    root = tmp_path / "forecasts"
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(root))
    assert process_request({"op": "read"}) == {"projects": [], "result": None, "projectId": None, "savedAt": None}
    csv = dataset()
    choices = process_request({"csv": csv})
    assert choices["selectionRequired"] and len(choices["items"]) == 2
    assert not root.exists()
    item = "../../Black, cardigan"
    snapshot = process_request({"csv": csv, "item": item})
    project_id = snapshot["projectId"]
    assert store.PROJECT_ID.fullmatch(project_id)
    assert snapshot["projects"] == [{"id": project_id, "item": item, "savedAt": snapshot["savedAt"]}]
    folder = root / project_id
    assert {p.name for p in folder.iterdir()} == {"history.csv", "project.json", "model.ubj", "forecast.json"}
    groups, reported = parse_csv((folder / "history.csv").read_text(encoding="utf-8"))
    assert set(groups) == {item} and not reported
    result = snapshot["result"]
    assert result["source"]["availability"] == "assumed"
    model = XGBRegressor()
    model.load_model(folder / "model.ubj")
    assert result["next"] is None
    first = result["weeks"][0]
    prior = [row for row in groups[item] if row["week"] < first["week"]]
    predicted = predict_next(model, prior)
    assert predicted["week"] == first["week"]
    assert predicted["stores"][0]["forecasts"] == first["stores"][0]["forecasts"]
    assert process_request({"op": "read"})["result"] == result
    assert process_request({"csv": csv, "item": item})["projectId"] == project_id
    updated = process_request({"csv": csv.replace("Montréal,7", "Montréal,18"), "item": item})
    assert updated["projectId"] != project_id and len(updated["projects"]) == 2
    assert process_request({"op": "read"})["projectId"] == updated["projectId"]
    assert process_request({"op": "read", "id": project_id})["result"] == result
    assert process_request({"op": "read"})["projectId"] == project_id


def test_explicit_defaults_reuse_a_project_and_custom_settings_survive_restore(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    upload = {"csv": dataset(), "item": "../../Black, cardigan"}
    original = process_request(upload)
    defaults = {"n_estimators": 40, "max_depth": 2, "learning_rate": 0.05}
    assert process_request({**upload, "parameters": defaults})["projectId"] == original["projectId"]
    changed = process_request({**upload, "parameters": {"max_depth": 1}})
    assert changed["projectId"] != original["projectId"]
    assert len(changed["projects"]) == 2
    restored = process_request({"op": "read", "id": changed["projectId"]})
    assert restored["result"]["training"]["parameters"] == {**original["result"]["training"]["parameters"], "max_depth": 1}
    assert process_request({**upload, "parameters": {}})["projectId"] == original["projectId"]


def test_saved_rerun_does_not_need_an_upload_and_keeps_the_training_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    trained = process_request({"csv": dataset(), "item": "../../Black, cardigan", "parameters": {"max_depth": 4}})
    rerun = {"op": "rerun", "projectId": trained["projectId"]}
    repeated = process_request(rerun)
    assert repeated["result"] == trained["result"] and repeated["projectId"] == trained["projectId"]
    bounds = {"start": "2025-01-06", "end": "2025-02-24", "earliestStart": "2025-02-03",
              "recommendedStart": "2025-02-03", "recommendedEnd": "2025-02-24", "minTrainingWeeks": 4}
    assert repeated["result"]["historyRange"] == bounds
    assert process_request({"op": "read", "id": trained["projectId"]})["result"] == repeated["result"]
    assert process_request({"op": "capabilities"}) == {"peerModels": []}
    with pytest.raises(ValueError, match="Only XGBoost"):
        process_request({**rerun, "peers": ["previous_week"]})
    with pytest.raises(ValueError, match="invalid"):
        process_request({"op": "rerun", "projectId": "../"})
    with pytest.raises(store.UnknownProject):
        process_request({"op": "rerun", "projectId": "9" * 64})


def test_saved_project_can_change_forecast_period_and_restore_both_snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    trained = process_request({"csv": dataset(), "item": "../../Black, cardigan"})
    dated = process_request({"op": "rerun", "projectId": trained["projectId"],
                             "forecastStart": "2025-02-17", "forecastEnd": "2025-02-24"})
    assert dated["projectId"] != trained["projectId"]
    assert dated["result"]["next"] is None
    assert [frame["stores"][0]["actual"] for frame in dated["result"]["weeks"]] == [6, 7]
    assert process_request({"op": "read"})["result"] == dated["result"]
    assert process_request({"op": "rerun", "projectId": dated["projectId"]})["result"] == trained["result"]


def test_invalid_and_interrupted_writes_do_not_publish_a_project(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="ID is invalid"):
        store.restore("../../malicious")
    with pytest.raises(store.UnknownProject):
        store.restore("a" * 64)
    class FailedModel:
        def save_model(self, path):
            path.write_bytes(b"interrupted")
            raise OSError("No space")

    with pytest.raises(OSError):
        store.save([], {"item": "Partial"}, FailedModel(), False)
    assert list(tmp_path.iterdir()) == []


def test_queue_preflight_and_explicit_activation(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    csv = dataset()
    inspect = {"op": "inspect", "action": "train", "csv": csv}
    item = "../../Black, cardigan"
    assert process_request(inspect) == process_request({"csv": csv})
    assert process_request({**inspect, "item": item}) == {"item": item}
    assert not list(tmp_path.iterdir())
    first = process_request({"csv": csv, "item": item})
    background = process_request({"csv": csv.replace("Montréal,7", "Montréal,17"), "item": item, "activate": False})
    background_id = background["projectId"]
    assert process_request({"op": "inspect", "action": "rerun", "projectId": background_id}) == {"item": item}
    passive = process_request({"op": "read", "id": background_id, "activate": False})
    assert passive["projectId"] == background_id and passive["result"] == background["result"]
    assert process_request({"op": "read"})["projectId"] == first["projectId"]
    assert len(process_request({"op": "activate", "id": background_id})["projects"]) == 2
    assert process_request({"op": "read"})["projectId"] == background_id


def test_progress_only_in_opted_in_runs_and_failure_has_no_completed_event(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    upload = {"csv": dataset(), "item": "../../Black, cardigan"}
    baseline = process_request(upload)
    assert not capsys.readouterr().err
    assert process_request({**upload, "progress": True}) == baseline
    events = [json.loads(line.removeprefix("STOCKPILOT_EVENT ")) for line in capsys.readouterr().err.splitlines()]
    assert events == [{"model": "xgboost", "status": status} for status in ["running", "completed"]]
    with pytest.raises(ValueError, match="eight"):
        process_request({**upload, "item": "Other", "progress": True})
    events = [json.loads(line.removeprefix("STOCKPILOT_EVENT ")) for line in capsys.readouterr().err.splitlines()]
    assert [(e["model"], e["status"]) for e in events] == [("xgboost", "running"), ("xgboost", "failed")]
    assert "eight" in events[-1]["error"]


def weekly_rows():
    start = date(2024, 1, 1)
    return [
        {"item": "Sample sweater", "week": (start + timedelta(weeks=i)).isoformat(), "store": store,
         "units_sold": (i * 3 + shift) % 11, "in_stock": i != 7 or store != "Store A"}
        for store, shift in (("Store A", 2), ("Store B", 8)) for i in range(10)
    ]


def test_queue_preflight_rejects_invalid_historical_splits(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    item = "../../Black, cardigan"
    csv = dataset()
    saved = process_request({"csv": csv, "item": item})
    upload = {"op": "inspect", "action": "train", "csv": csv, "item": item}
    rerun = {"op": "inspect", "action": "rerun", "projectId": saved["projectId"]}
    invalid = [
        ({"forecastStart": "2025-02-03"}, "both"),
        ({"forecastEnd": "2025-02-24"}, "both"),
        ({"forecastStart": "2025-02-04", "forecastEnd": "2025-02-10"}, "Mondays"),
        ({"forecastStart": "2025-02-10", "forecastEnd": "2025-02-03"}, "on or after"),
        ({"forecastStart": "2025-01-27", "forecastEnd": "2025-02-24"}, "four earlier weeks"),
        ({"forecastStart": "2025-02-03", "forecastEnd": "2025-03-03"}, "last observed"),
    ]
    for request in [upload, rerun]:
        for period, message in invalid:
            with pytest.raises(ValueError, match=message):
                process_request({**request, **period})
    assert len(store.project_list(tmp_path)) == 1


def test_common_history_window_and_no_holdout_leakage():
    rows = [r for r in weekly_rows() if r["store"] == "Store A" or r["week"] >= "2024-01-15"]
    forecast, _ = train_window(rows, None)
    assert forecast["historyRange"] == {
        "start": "2024-01-01", "end": "2024-03-04", "earliestStart": "2024-02-12",
        "recommendedStart": "2024-02-12", "recommendedEnd": "2024-03-04", "minTrainingWeeks": 4}
    assert forecast["training"]["initialRows"] == 8  # Five trainable weeks in Store A, three in Store B.
    start = forecast["forecastRange"]["start"]
    updated, _ = train_window([{**r, "units_sold": 1000} if r["week"] >= start else r for r in rows], None)
    for before, after in zip(forecast["weeks"], updated["weeks"], strict=True):
        assert all(a["forecasts"] == b["forecasts"] and a["actual"] != b["actual"]
                   for a, b in zip(before["stores"], after["stores"], strict=True))
    with pytest.raises(ValueError, match="four earlier weeks"):
        train_window(rows, (date(2024, 2, 5), date(2024, 2, 19)))
    with pytest.raises(ValueError, match="last observed"):
        train_window(rows, (date(2024, 2, 19), date(2024, 3, 11)))
    with pytest.raises(ValueError, match="in-stock training target"):
        train_window([{**r, "in_stock": False} for r in rows], None)
    late_rows = [{**r, "in_stock": r["week"] >= "2024-02-26"} for r in rows]
    late, _ = train_window(late_rows, None)
    assert late["forecastRange"] == {"start": "2024-03-04", "end": "2024-03-04"}


def test_read_upgrades_legacy_history_bounds_after_restoring_a_comparison(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKPILOT_DATA_DIR", str(tmp_path))
    rows = weekly_rows()
    legacy, model = train_item(rows)
    old_bounds = {"start": "2024-01-01", "end": "2024-03-04", "earliestStart": "2024-01-15"}
    legacy["historyRange"] = old_bounds
    snapshot = store.save(rows, legacy, model, True)
    saved_forecast = tmp_path / snapshot["projectId"] / "forecast.json"
    original = saved_forecast.read_bytes()

    class SavedComparison:
        @staticmethod
        def restore(saved):
            return {**saved, "result": {**saved["result"], "models": [*legacy["models"], {"id": "peer"}],
                                        "historyRange": old_bounds}}

    for comparisons in (None, SavedComparison):
        result = process_request({"op": "read"}, comparisons)["result"]
        assert result["weeks"] == legacy["weeks"] and result["next"] == legacy["next"]
        assert result["historyRange"]["earliestStart"] == "2024-01-29"
        assert result["historyRange"]["recommendedStart"] == "2024-02-12"
        assert len(result["models"]) == (2 if comparisons else 1)
    assert saved_forecast.read_bytes() == original


def test_native_model_roundtrip_with_recent_history(tmp_path):
    rows = weekly_rows()
    result, tree = train_item(rows)
    path = tmp_path / "model.json"
    tree.save_model(path)
    loaded = XGBRegressor()
    loaded.load_model(path)
    # The snapshot carries the training store order and original observation start dates.
    recent = [r for r in rows if r["week"] >= "2024-02-19"][::-1]
    assert predict_next(loaded, recent) == result["next"]
    order = result["training"]["storeOrder"]
    assert predict_next(loaded, rows, order) == result["next"]
    with pytest.raises(ValueError, match="order"):
        predict_next(loaded, rows, order[::-1])
    with pytest.raises(ValueError, match="item"):
        predict_next(loaded, [{**r, "item": "Different item"} for r in rows])
    with pytest.raises(ValueError, match="last week"):
        predict_next(loaded, [r for r in rows if r["week"] < "2024-03-04"])
    extended = [*recent, *[{**r, "week": "2024-03-11"} for r in recent if r["week"] == "2024-03-04"]]
    next_forecast = predict_next(loaded, extended)
    assert next_forecast["week"] == "2024-03-18"
    assert all(c["actual"] is None and c["forecasts"]["xgboost"] >= 0 for c in next_forecast["stores"])
