"""Unit tests for Kaggle Cockpit analytics, settings, and MCP tool handlers."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from analytics import (
    analyze_cv_lb,
    classify_medal,
    compute_daily_quota,
    compute_medal_cutoffs,
    detect_direction,
    diff_snapshots,
    parse_leaderboard_csv,
    scan_workspace_artifacts,
)
from settings import (
    add_cv_log,
    append_snapshot_record,
    delete_cv_log,
    load_settings,
    load_snapshot_history,
    remove_watched_competition,
    sanitize_slug,
    set_data_dir,
    upsert_watched_competition,
)


def test_medal_cutoffs_official_tiers():
    assert compute_medal_cutoffs(50) == {"gold": 5, "silver": 10, "bronze": 20}
    assert compute_medal_cutoffs(200) == {"gold": 10, "silver": 40, "bronze": 80}
    assert compute_medal_cutoffs(500) == {"gold": 11, "silver": 50, "bronze": 100}
    assert compute_medal_cutoffs(2000) == {"gold": 14, "silver": 100, "bronze": 200}
    assert compute_medal_cutoffs(7474) == {"gold": 24, "silver": 373, "bronze": 747}
    assert classify_medal(20, {"gold": 24, "silver": 373, "bronze": 747}) == "gold"
    assert classify_medal(100, {"gold": 24, "silver": 373, "bronze": 747}) == "silver"
    assert classify_medal(500, {"gold": 24, "silver": 373, "bronze": 747}) == "bronze"
    assert classify_medal(1000, {"gold": 24, "silver": 373, "bronze": 747}) == "none"


def test_direction_detection():
    assert detect_direction([120300, 121100, 122000]) == "lower"
    assert detect_direction([0.985, 0.970, 0.910]) == "higher"
    assert detect_direction([120300, 121100], hint="higher") == "higher"


def test_parse_leaderboard_and_diff(tmp_path: Path):
    csv1 = tmp_path / "santa-2026-publicleaderboard-2026-12-13T17:00:00.csv"
    csv1.write_text(
        "\ufeffRank,TeamId,TeamName,LastSubmissionDate,Score,SubmissionCount,TeamMemberUserNames\n"
        "1,1,Leader,2026-12-13 10:00:00,120500,20,alice\n"
        "2,2,Second,2026-12-13 11:00:00,121000,15,bob\n"
        "3,3,Third,2026-12-13 12:00:00,121500,12,carol\n"
        "4,4,MeTeam,2026-12-13 13:00:00,124800,10,myuser\n"
        "5,5,Fifth,2026-12-13 14:00:00,125000,8,dave\n",
        encoding="utf-8",
    )
    csv2 = tmp_path / "santa-2026-publicleaderboard-2026-12-14T00:30:00.csv"
    csv2.write_text(
        "\ufeffRank,TeamId,TeamName,LastSubmissionDate,Score,SubmissionCount,TeamMemberUserNames\n"
        "1,1,Leader,2026-12-14 00:00:00,120300,23,alice\n"
        "2,4,MeTeam,2026-12-14 00:20:00,124479,14,myuser\n"
        "3,2,Second,2026-12-13 11:00:00,124600,15,bob\n"
        "4,3,Third,2026-12-13 12:00:00,124900,12,carol\n"
        "5,5,Fifth,2026-12-13 14:00:00,125000,8,dave\n",
        encoding="utf-8",
    )
    s1 = parse_leaderboard_csv(csv1, username="myuser")
    s2 = parse_leaderboard_csv(csv2, username="myuser")

    assert s1["direction"] == "lower"
    assert s1["user"]["rank"] == 4
    assert s2["user"]["rank"] == 2
    assert s2["user"]["gap_to_top1"] == 4179.0

    d = diff_snapshots(s1, s2)
    assert d is not None
    assert d["rank_delta"] == 2  # improved from #4 to #2
    assert d["score_delta"] == -321.0
    assert d["score_improved"] is True
    assert d["gold_score_delta"] == -200.0
    assert d["gold_harder"] is True


def test_daily_quota_utc():
    now = datetime(2026, 12, 25, 18, 30, 0, tzinfo=timezone.utc)
    subs = [
        {"date": "2026-12-25T15:00:00+00:00", "status": "COMPLETE"},
        {"date": "2026-12-25T10:00:00+00:00", "status": "PENDING"},
        {"date": "2026-12-25T05:00:00+00:00", "status": "ERROR"},
        {"date": "2026-12-24T23:55:00+00:00", "status": "COMPLETE"},
    ]
    q = compute_daily_quota(subs, daily_limit=5, now_utc=now)
    assert q["used_today_utc"] == 2
    assert q["error_today_utc"] == 1
    assert q["remaining_today"] == 3
    assert q["pending_count"] == 1
    assert q["reset_in_label"] == "5h 30m"


def test_cv_lb_overfit_detection():
    # Ordered newest-first (as stored in settings)
    logs = [
        {"cv_score": 0.910, "lb_score": 0.870},
        {"cv_score": 0.890, "lb_score": 0.885},
        {"cv_score": 0.860, "lb_score": 0.855},
    ]
    res = analyze_cv_lb(logs, direction="higher")
    assert res["paired_entries"] == 3
    assert res["overfit_alert"] is not None
    assert "CV 变好" in res["overfit_alert"]


def test_settings_and_workspace_scan(tmp_path: Path):
    set_data_dir(tmp_path / "data")
    assert sanitize_slug("https://www.kaggle.com/competitions/santa-2026/leaderboard") == "santa-2026"
    upsert_watched_competition("santa-2026", label="Santa 2026", daily_limit=5)
    assert len(load_settings()["watched_competitions"]) == 1

    entry = add_cv_log(
        competition="santa-2026",
        experiment="v2_annealing",
        cv_score=124450,
        lb_score=124479,
        compute_source="colab-a100",
    )
    assert len(load_settings()["cv_logs"]) == 1
    assert delete_cv_log(entry["id"]) is True
    assert len(load_settings()["cv_logs"]) == 0

    append_snapshot_record("santa-2026", {"captured_at": "2026-12-14T00:00:00Z", "source_fingerprint": "aaa"})
    append_snapshot_record("santa-2026", {"captured_at": "2026-12-14T00:00:00Z", "source_fingerprint": "aaa"})
    assert len(load_snapshot_history("santa-2026")) == 1

    assert remove_watched_competition("santa-2026") is True

    # Workspace scan test
    ws = tmp_path / "ws"
    (ws / "lb_live").mkdir(parents=True)
    (ws / "lb_live" / "name-that-llm-publicleaderboard-2026-12-14T00:05:42.csv").write_text(
        "Rank,TeamId,TeamName,LastSubmissionDate,Score,SubmissionCount,TeamMemberUserNames\n"
        "1,1,Top,2026-12-14,0.95,10,topuser\n",
        encoding="utf-8",
    )
    scan = scan_workspace_artifacts(str(ws))
    assert scan["exists"] is True
    assert "name-that-llm" in scan["discovered_competitions"]
    assert len(scan["leaderboard_csvs"]) == 1


def test_unwrap_items_sdk_wrappers():
    from kaggle_client import _unwrap_items

    class FakeResp:
        def __init__(self, items):
            self.competitions = items

    assert _unwrap_items(None, "competitions") == []
    assert _unwrap_items(["a", "b"], "competitions") == ["a", "b"]
    assert _unwrap_items(FakeResp(["x", "y"]), "competitions") == ["x", "y"]
    assert _unwrap_items(FakeResp(None), "competitions") == []


def test_daily_limit_high_cap_and_v2_migration(tmp_path: Path):
    import json

    set_data_dir(tmp_path / "data_mig")
    upsert_watched_competition("santa-2026", label="Santa 2026", daily_limit=100)
    assert load_settings()["watched_competitions"][0]["daily_limit"] == 100
    upsert_watched_competition("santa-2026", label="Santa 2026", daily_limit=999)
    assert load_settings()["watched_competitions"][0]["daily_limit"] == 200

    s_path = tmp_path / "data_mig" / "settings.json"
    old_data = json.loads(s_path.read_text(encoding="utf-8"))
    old_data["poll_interval_seconds"] = 0
    old_data.pop("auto_sync_migrated_v2", None)
    s_path.write_text(json.dumps(old_data), encoding="utf-8")

    migrated = load_settings()
    assert migrated["auto_sync_migrated_v2"] is True
    assert migrated["poll_interval_seconds"] == 60
    assert migrated["auto_sync_enabled"] is True
    assert migrated["lb_sync_interval_seconds"] == 900


def test_needs_leaderboard_refresh_triggers():
    from server import _needs_leaderboard_refresh

    now = datetime(2026, 12, 26, 8, 30, 0, tzinfo=timezone.utc)
    # Missing snapshot -> refresh
    need, reason = _needs_leaderboard_refresh(None, None, 900, now_utc=now)
    assert need is True and reason == "missing"

    # Fresh snapshot, matching score -> skip
    fresh = {"captured_at": "2026-12-26T08:25:00+00:00", "user": {"score": 0.775}}
    need, reason = _needs_leaderboard_refresh(fresh, 0.775, 900, now_utc=now)
    assert need is False and reason == ""

    # Fresh snapshot, new score landed -> instant refresh
    need, reason = _needs_leaderboard_refresh(fresh, 0.781, 900, now_utc=now)
    assert need is True and reason == "score_changed"

    # Stale snapshot -> refresh
    stale = {"captured_at": "2026-12-26T08:00:00+00:00", "user": {"score": 0.775}}
    need, reason = _needs_leaderboard_refresh(stale, 0.775, 900, now_utc=now)
    assert need is True and reason == "stale"

    # Manual mode (interval 0), matching score -> skip
    need, reason = _needs_leaderboard_refresh(stale, 0.775, 0, now_utc=now)
    assert need is False and reason == ""
