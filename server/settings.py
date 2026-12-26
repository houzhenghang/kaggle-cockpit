"""Persistent settings, watched competitions, CV-LB logs, and snapshot store."""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = Path.home() / ".gemini" / "config" / "plugin-data" / "kaggle-cockpit"
ALLOWED_POLL_INTERVALS = (0, 30, 60, 120, 300)
ALLOWED_LB_SYNC_INTERVALS = (0, 300, 900, 1800, 3600)
ALLOWED_DIRECTIONS = ("auto", "higher", "lower")
ALLOWED_MEDALS = ("gold", "silver", "bronze")

_data_dir_lock = threading.Lock()
_settings_lock = threading.Lock()
_data_dir: Path = DEFAULT_DATA_DIR

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}$")


def set_data_dir(path: str | Path) -> Path:
    global _data_dir
    resolved = Path(path).expanduser().resolve()
    with _data_dir_lock:
        _data_dir = resolved
        _data_dir.mkdir(parents=True, exist_ok=True)
    return resolved


def get_data_dir() -> Path:
    with _data_dir_lock:
        _data_dir.mkdir(parents=True, exist_ok=True)
        return _data_dir


def get_snapshots_dir(slug: str) -> Path:
    safe_slug = sanitize_slug(slug)
    d = get_data_dir() / "snapshots" / safe_slug
    d.mkdir(parents=True, exist_ok=True)
    return d


def sanitize_slug(raw: str) -> str:
    s = (raw or "").strip().lower()
    if "kaggle.com/competitions/" in s:
        s = s.split("kaggle.com/competitions/", 1)[1].split("/", 1)[0].split("?", 1)[0]
    elif "kaggle.com/c/" in s:
        s = s.split("kaggle.com/c/", 1)[1].split("/", 1)[0].split("?", 1)[0]
    s = s.strip("/")
    if not s or not SLUG_RE.match(s):
        raise ValueError(f"无效的比赛 slug：{raw!r}")
    return s


def _default_workspace_dir() -> str:
    env_dir = os.environ.get("KAGGLE_WORKSPACE_DIR", "").strip()
    if env_dir:
        cand = Path(env_dir).expanduser()
        if cand.is_dir():
            return str(cand)
    candidates = [
        Path.home() / "kaggle",
        Path.home() / "kaggle-workspace",
    ]
    for cand in candidates:
        if cand.is_dir():
            return str(cand)
    scratch_root = Path.home() / ".gemini" / "antigravity" / "scratch"
    if scratch_root.is_dir():
        for child in sorted(scratch_root.iterdir()):
            if not child.is_dir():
                continue
            if (child / "lb_live").is_dir() or (child / "lb_snap").is_dir():
                return str(child)
            if any(child.glob("*-publicleaderboard*.csv")):
                return str(child)
    return ""


def default_settings() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "poll_interval_seconds": 60,
        "auto_sync_enabled": True,
        "submissions_sync_interval_seconds": 180,
        "lb_sync_interval_seconds": 900,
        "meta_sync_interval_seconds": 1800,
        "auto_sync_migrated_v2": True,
        "workspace_dir": _default_workspace_dir(),
        "selected_competition": "",
        "watched_competitions": [],
        "watched_kernels": [],
        "cv_logs": [],
        "kernel_status_cache": {},
        "competition_meta_cache": {},
        "submissions_cache": {},
        "auto_imported_workspace": False,
    }


def _settings_path() -> Path:
    return get_data_dir() / "settings.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_settings() -> dict[str, Any]:
    with _settings_lock:
        path = _settings_path()
        base = default_settings()
        if not path.exists():
            return base
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base.update(raw)
                if not raw.get("auto_sync_migrated_v2"):
                    if int(raw.get("poll_interval_seconds") or 0) == 0:
                        base["poll_interval_seconds"] = 60
                    base.setdefault("auto_sync_enabled", True)
                    base.setdefault("submissions_sync_interval_seconds", 180)
                    base.setdefault("lb_sync_interval_seconds", 900)
                    base.setdefault("meta_sync_interval_seconds", 1800)
                    base["schema_version"] = 2
                    base["auto_sync_migrated_v2"] = True
                    _atomic_write_json(path, base)
        except Exception:
            return base
        return base


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    with _settings_lock:
        _atomic_write_json(_settings_path(), data)
        return data


def upsert_watched_competition(
    slug: str,
    *,
    label: str = "",
    direction: str = "auto",
    daily_limit: int = 5,
    target_medal: str = "gold",
    notes: str = "",
) -> dict[str, Any]:
    clean_slug = sanitize_slug(slug)
    clean_dir = direction if direction in ALLOWED_DIRECTIONS else "auto"
    clean_medal = target_medal if target_medal in ALLOWED_MEDALS else "gold"
    clean_limit = max(1, min(200, int(daily_limit or 5)))

    with _settings_lock:
        path = _settings_path()
        data = default_settings()
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data.update(raw)
            except Exception:
                pass
        watched: list[dict[str, Any]] = list(data.get("watched_competitions") or [])
        existing = next((c for c in watched if c.get("slug") == clean_slug), None)
        if existing is not None:
            if label:
                existing["label"] = label.strip()
            if direction in ALLOWED_DIRECTIONS:
                existing["direction"] = clean_dir
            if daily_limit:
                existing["daily_limit"] = clean_limit
            if target_medal in ALLOWED_MEDALS:
                existing["target_medal"] = clean_medal
            if notes is not None:
                existing["notes"] = notes.strip()
            existing["updated_at"] = datetime.now(timezone.utc).isoformat()
            item = existing
        else:
            item = {
                "slug": clean_slug,
                "label": label.strip() or clean_slug,
                "direction": clean_dir,
                "daily_limit": clean_limit,
                "target_medal": clean_medal,
                "notes": (notes or "").strip(),
                "added_at": datetime.now(timezone.utc).isoformat(),
            }
            watched.append(item)
        data["watched_competitions"] = watched
        if not data.get("selected_competition"):
            data["selected_competition"] = clean_slug
        _atomic_write_json(path, data)
        return item


def remove_watched_competition(slug: str) -> bool:
    clean_slug = sanitize_slug(slug)
    with _settings_lock:
        path = _settings_path()
        data = default_settings()
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data.update(raw)
            except Exception:
                pass
        watched = list(data.get("watched_competitions") or [])
        new_watched = [c for c in watched if c.get("slug") != clean_slug]
        removed = len(new_watched) != len(watched)
        if removed:
            data["watched_competitions"] = new_watched
            if data.get("selected_competition") == clean_slug:
                data["selected_competition"] = (
                    new_watched[0]["slug"] if new_watched else ""
                )
            _atomic_write_json(path, data)
        return removed


def add_cv_log(
    *,
    competition: str,
    experiment: str,
    cv_score: float,
    lb_score: Optional[float] = None,
    submission_ref: str = "",
    compute_source: str = "",
    notes: str = "",
    tags: Optional[list[str]] = None,
) -> dict[str, Any]:
    clean_slug = sanitize_slug(competition)
    exp_name = (experiment or "").strip()
    if not exp_name:
        raise ValueError("实验名称不能为空")
    entry = {
        "id": uuid.uuid4().hex[:10],
        "competition": clean_slug,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "experiment": exp_name,
        "cv_score": float(cv_score),
        "lb_score": float(lb_score) if lb_score is not None else None,
        "submission_ref": str(submission_ref or "").strip(),
        "compute_source": (compute_source or "").strip(),
        "notes": (notes or "").strip(),
        "tags": [t.strip() for t in (tags or []) if t and t.strip()][:8],
    }
    with _settings_lock:
        path = _settings_path()
        data = default_settings()
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data.update(raw)
            except Exception:
                pass
        logs = list(data.get("cv_logs") or [])
        logs.insert(0, entry)
        data["cv_logs"] = logs[:500]
        _atomic_write_json(path, data)
    return entry


def delete_cv_log(entry_id: str) -> bool:
    target = (entry_id or "").strip()
    if not target:
        return False
    with _settings_lock:
        path = _settings_path()
        data = default_settings()
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data.update(raw)
            except Exception:
                pass
        logs = list(data.get("cv_logs") or [])
        new_logs = [x for x in logs if x.get("id") != target]
        removed = len(new_logs) != len(logs)
        if removed:
            data["cv_logs"] = new_logs
            _atomic_write_json(path, data)
        return removed


def load_snapshot_history(slug: str) -> list[dict[str, Any]]:
    hist_path = get_snapshots_dir(slug) / "history.json"
    if not hist_path.exists():
        return []
    try:
        raw = json.loads(hist_path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return raw
    except Exception:
        pass
    return []


def append_snapshot_record(slug: str, record: dict[str, Any]) -> list[dict[str, Any]]:
    hist_path = get_snapshots_dir(slug) / "history.json"
    with _settings_lock:
        history = load_snapshot_history(slug)
        dedup_key = record.get("source_fingerprint") or record.get("captured_at")
        history = [
            h
            for h in history
            if (h.get("source_fingerprint") or h.get("captured_at")) != dedup_key
        ]
        history.append(record)
        history.sort(key=lambda x: str(x.get("captured_at") or ""))
        history = history[-60:]
        tmp = hist_path.with_suffix(f".tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
        tmp.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, hist_path)
        return history
