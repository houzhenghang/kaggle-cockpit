"""Pure analytics helpers: Kaggle medals, leaderboard CSV parsing, diffs, quota, CV-LB."""

from __future__ import annotations

import csv
import hashlib
import math
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

TS_IN_FILENAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}[:_-]\d{2}[:_-]\d{2})")


def compute_medal_cutoffs(total_teams: int) -> dict[str, int]:
    """Official Kaggle progression system medal thresholds (1-indexed inclusive ranks)."""
    n = max(0, int(total_teams))
    if n == 0:
        return {"gold": 0, "silver": 0, "bronze": 0}
    if n < 100:
        gold = max(1, math.floor(n * 0.10))
        silver = max(gold, math.floor(n * 0.20))
        bronze = max(silver, math.floor(n * 0.40))
    elif n < 250:
        gold = min(n, 10)
        silver = max(gold, math.floor(n * 0.20))
        bronze = max(silver, math.floor(n * 0.40))
    elif n < 1000:
        gold = min(n, 10 + math.floor(n * 0.002))
        silver = min(n, 50)
        bronze = min(n, 100)
    else:
        gold = min(n, 10 + math.floor(n * 0.002))
        silver = min(n, math.floor(n * 0.05))
        bronze = min(n, math.floor(n * 0.10))
    return {"gold": gold, "silver": silver, "bronze": bronze}


def classify_medal(rank: Optional[int], cutoffs: dict[str, int]) -> str:
    if not rank or rank <= 0:
        return "none"
    if cutoffs.get("gold") and rank <= cutoffs["gold"]:
        return "gold"
    if cutoffs.get("silver") and rank <= cutoffs["silver"]:
        return "silver"
    if cutoffs.get("bronze") and rank <= cutoffs["bronze"]:
        return "bronze"
    return "none"


def detect_direction(scores: list[float], hint: str = "auto") -> str:
    if hint in ("higher", "lower"):
        return hint
    if len(scores) < 2:
        return "higher"
    # Compare rank #1 score against a lower-ranked score (e.g. rank ~20 or last).
    top = scores[0]
    tail_idx = min(len(scores) - 1, max(1, min(50, len(scores) // 2)))
    tail = scores[tail_idx]
    if top == tail:
        tail = scores[-1]
    return "lower" if top < tail else "higher"


def _parse_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "")
    if not s:
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _parse_int(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "")
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def extract_timestamp_from_filename(path: Path) -> str:
    m = TS_IN_FILENAME_RE.search(path.name)
    if m:
        ts = m.group(1).replace("_", ":")
        # Normalize YYYY-MM-DDTHH-MM-SS if hyphens were used in time
        parts = ts.split("T")
        if len(parts) == 2:
            return f"{parts[0]}T{parts[1].replace('-', ':')}Z"
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return mtime.isoformat()


def _matches_user(row: dict[str, Any], username: str) -> bool:
    u = (username or "").strip().lower()
    if not u:
        return False
    members = [
        m.strip().lower()
        for m in str(row.get("members") or "").split(",")
        if m.strip()
    ]
    if u in members:
        return True
    team = str(row.get("team_name") or "").strip().lower()
    return team == u


def _score_gap(user_score: Optional[float], target_score: Optional[float], direction: str) -> Optional[float]:
    """Positive means how much improvement is STILL needed to reach target; <= 0 means already at/past target."""
    if user_score is None or target_score is None:
        return None
    if direction == "lower":
        return round(user_score - target_score, 6)
    return round(target_score - user_score, 6)


def parse_leaderboard_csv(
    csv_path: str | Path,
    *,
    username: str = "",
    direction_hint: str = "auto",
    captured_at: str = "",
    source: str = "live",
) -> dict[str, Any]:
    path = Path(csv_path)
    raw_bytes = path.read_bytes()
    fingerprint = hashlib.sha256(raw_bytes).hexdigest()[:16]
    text = raw_bytes.decode("utf-8-sig", errors="replace")

    reader = csv.DictReader(text.splitlines())
    rows: list[dict[str, Any]] = []
    seen_team_ids: set[str] = set()

    for idx, rec in enumerate(reader, start=1):
        # Support Kaggle official LB CSV column variants
        team_id = str(rec.get("TeamId") or rec.get("teamId") or "").strip()
        team_name = str(rec.get("TeamName") or rec.get("teamName") or "").strip()
        score = _parse_float(rec.get("Score") or rec.get("score"))
        if score is None:
            continue
        if team_id and team_id in seen_team_ids:
            continue
        if team_id:
            seen_team_ids.add(team_id)
        rank = _parse_int(rec.get("Rank") or rec.get("rank")) or idx
        sub_count = _parse_int(rec.get("SubmissionCount") or rec.get("submissionCount")) or 0
        last_sub = str(
            rec.get("LastSubmissionDate") or rec.get("SubmissionDate") or ""
        ).strip()
        members = str(rec.get("TeamMemberUserNames") or "").strip()
        rows.append(
            {
                "rank": rank,
                "team_id": team_id,
                "team_name": team_name or team_id or f"Team #{rank}",
                "score": score,
                "submission_count": sub_count,
                "last_submission_date": last_sub,
                "members": members,
            }
        )

    rows.sort(key=lambda r: r["rank"])
    # Ensure dense 1-based positional lookup while preserving Kaggle's reported rank
    total_teams = len(rows)
    scores = [r["score"] for r in rows]
    direction = detect_direction(scores, direction_hint)
    cutoffs = compute_medal_cutoffs(total_teams)

    def _row_at_rank(target_rank: int) -> Optional[dict[str, Any]]:
        if not rows or target_rank <= 0:
            return None
        pos = min(len(rows) - 1, target_rank - 1)
        return rows[pos]

    top1_row = rows[0] if rows else None
    gold_row = _row_at_rank(cutoffs["gold"])
    silver_row = _row_at_rank(cutoffs["silver"])
    bronze_row = _row_at_rank(cutoffs["bronze"])

    user_row = next((r for r in rows if _matches_user(r, username)), None)
    user_rank = user_row["rank"] if user_row else None
    user_score = user_row["score"] if user_row else None
    user_pct = (
        round((user_rank / total_teams) * 100.0, 2)
        if user_rank and total_teams > 0
        else None
    )
    user_medal = classify_medal(user_rank, cutoffs)

    # Extract slices for compact UI display (keeps MCP structuredContent well under 1 MiB)
    top_rows = rows[:10]
    around_user: list[dict[str, Any]] = []
    if user_row:
        u_idx = rows.index(user_row)
        lo = max(0, u_idx - 5)
        hi = min(len(rows), u_idx + 6)
        around_user = rows[lo:hi]

    gold_zone_rows: list[dict[str, Any]] = []
    if gold_row:
        g_idx = rows.index(gold_row)
        lo = max(0, g_idx - 3)
        hi = min(len(rows), g_idx + 3)
        gold_zone_rows = rows[lo:hi]

    ts = captured_at or extract_timestamp_from_filename(path)
    return {
        "captured_at": ts,
        "source": source,
        "source_file": str(path),
        "source_fingerprint": fingerprint,
        "total_teams": total_teams,
        "direction": direction,
        "cutoffs": {
            "top1_score": top1_row["score"] if top1_row else None,
            "gold_rank": cutoffs["gold"],
            "gold_score": gold_row["score"] if gold_row else None,
            "silver_rank": cutoffs["silver"],
            "silver_score": silver_row["score"] if silver_row else None,
            "bronze_rank": cutoffs["bronze"],
            "bronze_score": bronze_row["score"] if bronze_row else None,
        },
        "user": {
            "found": user_row is not None,
            "username": username,
            "team_name": user_row["team_name"] if user_row else None,
            "rank": user_rank,
            "score": user_score,
            "percentile": user_pct,
            "medal": user_medal,
            "submission_count": user_row["submission_count"] if user_row else None,
            "last_submission_date": user_row["last_submission_date"] if user_row else None,
            "gap_to_top1": _score_gap(user_score, top1_row["score"] if top1_row else None, direction),
            "gap_to_gold": _score_gap(user_score, gold_row["score"] if gold_row else None, direction),
            "gap_to_silver": _score_gap(user_score, silver_row["score"] if silver_row else None, direction),
            "gap_to_bronze": _score_gap(user_score, bronze_row["score"] if bronze_row else None, direction),
            "ranks_to_gold": (user_rank - cutoffs["gold"]) if (user_rank and cutoffs["gold"]) else None,
            "ranks_to_silver": (user_rank - cutoffs["silver"]) if (user_rank and cutoffs["silver"]) else None,
            "ranks_to_bronze": (user_rank - cutoffs["bronze"]) if (user_rank and cutoffs["bronze"]) else None,
        },
        "top_rows": top_rows,
        "gold_zone_rows": gold_zone_rows,
        "around_user": around_user,
    }


def diff_snapshots(
    prev: Optional[dict[str, Any]], curr: Optional[dict[str, Any]]
) -> Optional[dict[str, Any]]:
    if not prev or not curr:
        return None
    direction = curr.get("direction") or prev.get("direction") or "higher"
    p_user = prev.get("user") or {}
    c_user = curr.get("user") or {}
    p_cut = prev.get("cutoffs") or {}
    c_cut = curr.get("cutoffs") or {}

    rank_delta = None
    if p_user.get("rank") is not None and c_user.get("rank") is not None:
        # Positive rank_delta means improved (moved UP the leaderboard, e.g. 50 -> 35 = +15)
        rank_delta = int(p_user["rank"]) - int(c_user["rank"])

    score_delta = None
    score_improved = None
    if p_user.get("score") is not None and c_user.get("score") is not None:
        score_delta = round(float(c_user["score"]) - float(p_user["score"]), 6)
        score_improved = (score_delta < 0) if direction == "lower" else (score_delta > 0)

    gold_score_delta = None
    gold_harder = None
    if p_cut.get("gold_score") is not None and c_cut.get("gold_score") is not None:
        gold_score_delta = round(float(c_cut["gold_score"]) - float(p_cut["gold_score"]), 6)
        gold_harder = (gold_score_delta < 0) if direction == "lower" else (gold_score_delta > 0)

    top1_delta = None
    if p_cut.get("top1_score") is not None and c_cut.get("top1_score") is not None:
        top1_delta = round(float(c_cut["top1_score"]) - float(p_cut["top1_score"]), 6)

    teams_delta = int(curr.get("total_teams") or 0) - int(prev.get("total_teams") or 0)

    # Identify newcomers/movers inside current around_user compared to prev around_user
    prev_ranks = {
        r["team_name"]: r["rank"]
        for r in (prev.get("around_user") or []) + (prev.get("top_rows") or [])
    }
    movers = []
    for r in curr.get("around_user") or []:
        old_r = prev_ranks.get(r["team_name"])
        if old_r is not None and old_r != r["rank"]:
            movers.append(
                {
                    "team_name": r["team_name"],
                    "rank": r["rank"],
                    "prev_rank": old_r,
                    "rank_delta": old_r - r["rank"],
                    "score": r["score"],
                }
            )
    movers.sort(key=lambda m: -abs(m["rank_delta"]))

    return {
        "prev_captured_at": prev.get("captured_at"),
        "curr_captured_at": curr.get("captured_at"),
        "direction": direction,
        "rank_delta": rank_delta,
        "score_delta": score_delta,
        "score_improved": score_improved,
        "gold_score_delta": gold_score_delta,
        "gold_harder": gold_harder,
        "top1_delta": top1_delta,
        "teams_delta": teams_delta,
        "nearby_movers": movers[:6],
    }


def compute_daily_quota(
    submissions: list[dict[str, Any]],
    daily_limit: int = 5,
    now_utc: Optional[datetime] = None,
) -> dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    next_reset = today_start + timedelta(days=1)
    used_today = 0
    pending_count = 0
    error_today = 0

    for sub in submissions:
        status = str(sub.get("status") or "").upper()
        if "PENDING" in status or "RUNNING" in status:
            pending_count += 1
        dt_str = str(sub.get("date") or "")
        if not dt_str:
            continue
        try:
            dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt >= today_start:
                if "ERROR" in status:
                    error_today += 1
                else:
                    used_today += 1
        except ValueError:
            continue

    limit = max(1, int(daily_limit or 5))
    remaining = max(0, limit - used_today)
    reset_seconds = max(0, int((next_reset - now).total_seconds()))
    hours = reset_seconds // 3600
    minutes = (reset_seconds % 3600) // 60
    return {
        "daily_limit": limit,
        "used_today_utc": used_today,
        "error_today_utc": error_today,
        "remaining_today": remaining,
        "pending_count": pending_count,
        "next_reset_utc": next_reset.isoformat(),
        "reset_in_seconds": reset_seconds,
        "reset_in_label": f"{hours}h {minutes:02d}m",
    }


def analyze_cv_lb(
    logs: list[dict[str, Any]], direction: str = "higher"
) -> dict[str, Any]:
    paired = [
        x
        for x in logs
        if x.get("cv_score") is not None and x.get("lb_score") is not None
    ]
    n = len(paired)
    if n == 0:
        return {
            "total_entries": len(logs),
            "paired_entries": 0,
            "pearson_r": None,
            "mean_gap": None,
            "latest_gap": None,
            "overfit_alert": None,
        }

    cvs = [float(x["cv_score"]) for x in paired]
    lbs = [float(x["lb_score"]) for x in paired]
    gaps = [round(lb - cv, 6) for cv, lb in zip(cvs, lbs)]
    mean_gap = round(sum(gaps) / n, 6)
    latest_gap = gaps[0]

    pearson_r: Optional[float] = None
    if n >= 3:
        mx = sum(cvs) / n
        my = sum(lbs) / n
        num = sum((x - mx) * (y - my) for x, y in zip(cvs, lbs))
        dx = math.sqrt(sum((x - mx) ** 2 for x in cvs))
        dy = math.sqrt(sum((y - my) ** 2 for y in lbs))
        if dx > 1e-12 and dy > 1e-12:
            pearson_r = round(num / (dx * dy), 4)

    # Check if latest experiment improved CV while worsening LB compared to previous paired entry
    overfit_alert: Optional[str] = None
    if n >= 2:
        cv_new, lb_new = cvs[0], lbs[0]
        cv_prev, lb_prev = cvs[1], lbs[1]
        if direction == "lower":
            cv_better = cv_new < cv_prev
            lb_worse = lb_new > lb_prev
        else:
            cv_better = cv_new > cv_prev
            lb_worse = lb_new < lb_prev
        if cv_better and lb_worse:
            overfit_alert = (
                f"最新实验 CV 变好 ({cv_prev} → {cv_new}) 但 LB 变差 ({lb_prev} → {lb_new})，注意 CV 过拟合或数据泄漏"
            )
    if overfit_alert is None and pearson_r is not None and pearson_r < 0.3:
        overfit_alert = f"当前 CV 与 LB 相关性偏低 (r = {pearson_r})，建议复核验证集划分"

    return {
        "total_entries": len(logs),
        "paired_entries": n,
        "pearson_r": pearson_r,
        "mean_gap": mean_gap,
        "latest_gap": latest_gap,
        "overfit_alert": overfit_alert,
    }


def infer_slug_from_lb_filename(filename: str) -> Optional[str]:
    low = filename.lower()
    marker = "-publicleaderboard"
    if marker in low:
        return low.split(marker, 1)[0]
    return None


def scan_workspace_artifacts(workspace_dir: str) -> dict[str, Any]:
    """Discover local leaderboard CSVs and kernel-metadata.json files in a Kaggle workspace."""
    result: dict[str, Any] = {
        "workspace_dir": workspace_dir,
        "exists": False,
        "leaderboard_csvs": [],
        "discovered_competitions": [],
        "local_kernels": [],
    }
    if not workspace_dir:
        return result
    root = Path(workspace_dir).expanduser().resolve()
    if not root.is_dir():
        return result
    result["exists"] = True

    slugs: set[str] = set()
    csvs: list[dict[str, Any]] = []
    # Scan top 3 levels for *-publicleaderboard*.csv and kernel-metadata.json
    for dirpath_str, dirnames, filenames in os.walk(root):
        dirpath = Path(dirpath_str)
        rel_depth = len(dirpath.relative_to(root).parts)
        # Skip heavy/hidden dirs
        dirnames[:] = [
            d
            for d in dirnames
            if not d.startswith(".")
            and d not in ("__pycache__", "node_modules", ".venv", "venv")
        ]
        if rel_depth > 3:
            dirnames[:] = []
            continue
        for fname in filenames:
            low = fname.lower()
            fpath = dirpath / fname
            if low.endswith(".csv") and "publicleaderboard" in low:
                slug = infer_slug_from_lb_filename(fname) or dirpath.name.lower()
                slugs.add(slug)
                csvs.append(
                    {
                        "slug": slug,
                        "path": str(fpath),
                        "rel_path": str(fpath.relative_to(root)),
                        "captured_at": extract_timestamp_from_filename(fpath),
                        "folder": dirpath.name,
                    }
                )
            elif fname == "kernel-metadata.json":
                try:
                    import json

                    meta = json.loads(fpath.read_text(encoding="utf-8"))
                    result["local_kernels"].append(
                        {
                            "id": meta.get("id", ""),
                            "title": meta.get("title", ""),
                            "code_file": meta.get("code_file", ""),
                            "enable_gpu": bool(meta.get("enable_gpu", False)),
                            "enable_internet": bool(meta.get("enable_internet", False)),
                            "competitions": meta.get("competition_sources") or [],
                            "path": str(dirpath),
                            "rel_path": str(dirpath.relative_to(root)),
                        }
                    )
                    for comp in meta.get("competition_sources") or []:
                        if isinstance(comp, str) and comp.strip():
                            slugs.add(comp.strip().lower())
                except Exception:
                    pass

    csvs.sort(key=lambda c: (c["slug"], c["captured_at"]))
    result["leaderboard_csvs"] = csvs
    result["discovered_competitions"] = sorted(slugs)
    return result
