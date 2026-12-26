"""Kaggle Cockpit MCP Server — live leaderboards, medal cutoffs, quota, CV-LB, and kernels."""

from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from mcp import types
from mcp.server.mcpserver import MCPServer

SERVER_DIR = Path(__file__).resolve().parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from analytics import (  # noqa: E402
    analyze_cv_lb,
    compute_daily_quota,
    diff_snapshots,
    parse_leaderboard_csv,
    scan_workspace_artifacts,
)
from kaggle_client import KaggleClient  # noqa: E402
from settings import (  # noqa: E402
    ALLOWED_LB_SYNC_INTERVALS,
    ALLOWED_POLL_INTERVALS,
    PLUGIN_ROOT,
    add_cv_log,
    append_snapshot_record,
    delete_cv_log,
    get_data_dir,
    get_snapshots_dir,
    load_settings,
    load_snapshot_history,
    remove_watched_competition,
    sanitize_slug,
    save_settings,
    set_data_dir,
    upsert_watched_competition,
)

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [kaggle-cockpit] %(levelname)s %(message)s",
)
logger = logging.getLogger("kaggle-cockpit")

DEFAULT_HTML_PATH = PLUGIN_ROOT / "ui" / "dist" / "dashboard.html"
APP_URI = "ui://kaggle-cockpit/dashboard.html"

PANE_META = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Kaggle Cockpit"},
            {"type": "global", "title": "Kaggle Cockpit"},
        ]
    },
}
MODEL_AND_APP_META = {"ui": {"visibility": ["model", "app"]}}
APP_ONLY_META = {"ui": {"visibility": ["app"]}}

mcp = MCPServer("kaggle-cockpit")
client = KaggleClient()

_sync_lock = threading.Lock()
_auto_sync_thread: Optional[threading.Thread] = None
_auto_sync_started = False
_auto_sync_state: dict[str, Any] = {
    "running": False,
    "in_progress": False,
    "last_sync_at": None,
    "last_lb_sync_at": None,
    "last_sync_mono": 0.0,
    "rate_limit_until_mono": 0.0,
    "rate_limited_until": None,
    "last_error": None,
}
_RATE_LIMIT_COOLDOWN_S = 90.0


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc)
    return "429" in msg or "Too Many Requests" in msg


def _set_rate_limit_cooldown(seconds: float = _RATE_LIMIT_COOLDOWN_S) -> None:
    until_mono = time.monotonic() + seconds
    until_iso = datetime.fromtimestamp(
        time.time() + seconds, tz=timezone.utc
    ).isoformat()
    _auto_sync_state["rate_limit_until_mono"] = until_mono
    _auto_sync_state["rate_limited_until"] = until_iso


def _is_rate_limited() -> bool:
    return time.monotonic() < float(_auto_sync_state.get("rate_limit_until_mono") or 0.0)


def _parse_iso_utc(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        s = str(raw).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _best_sub_score_for_direction(
    subs: list[dict[str, Any]], direction: str
) -> Optional[float]:
    best: Optional[float] = None
    for s in subs:
        if s.get("status") == "COMPLETE" and s.get("public_score") not in (None, ""):
            try:
                val = float(str(s["public_score"]).replace(",", ""))
                if best is None:
                    best = val
                elif direction == "lower" and val < best:
                    best = val
                elif direction == "higher" and val > best:
                    best = val
            except ValueError:
                pass
    return best


def _needs_leaderboard_refresh(
    latest_snap: Optional[dict[str, Any]],
    best_sub_score: Optional[float],
    lb_interval_s: int,
    now_utc: Optional[datetime] = None,
) -> tuple[bool, str]:
    """Return (should_refresh, reason) for a watched competition leaderboard."""
    now = now_utc or datetime.now(timezone.utc)
    if latest_snap is None:
        return True, "missing"

    snap_score = (latest_snap.get("user") or {}).get("score")
    if best_sub_score is not None and snap_score is not None:
        try:
            if abs(float(best_sub_score) - float(snap_score)) > 1e-9:
                return True, "score_changed"
        except (TypeError, ValueError):
            pass

    if lb_interval_s > 0:
        cap_dt = _parse_iso_utc(latest_snap.get("captured_at"))
        if cap_dt is None:
            return True, "stale"
        if (now - cap_dt).total_seconds() >= lb_interval_s:
            return True, "stale"

    return False, ""


def _auto_sync_status_payload(settings: dict[str, Any]) -> dict[str, Any]:
    rl_active = _is_rate_limited()
    return {
        "enabled": bool(settings.get("auto_sync_enabled", True)),
        "running": bool(_auto_sync_state.get("running")),
        "in_progress": bool(_auto_sync_state.get("in_progress")),
        "last_sync_at": _auto_sync_state.get("last_sync_at"),
        "last_lb_sync_at": _auto_sync_state.get("last_lb_sync_at"),
        "rate_limited_until": _auto_sync_state.get("rate_limited_until") if rl_active else None,
        "last_error": _auto_sync_state.get("last_error"),
        "submissions_sync_interval_seconds": int(
            settings.get("submissions_sync_interval_seconds") or 180
        ),
        "lb_sync_interval_seconds": int(
            settings.get("lb_sync_interval_seconds")
            if settings.get("lb_sync_interval_seconds") is not None
            else 900
        ),
    }


def _pretty_label(slug: str) -> str:
    known = {
        "santa-2026": "Santa 2026",
        "name-that-llm": "Name That LLM",
        "generalist-gaming-agent": "GGA (Gaming Agent)",
        "google-verifiable-quantum-circuit-compilation": "VQCC (Quantum Circuit)",
    }
    if slug in known:
        return known[slug]
    return " ".join(p.capitalize() for p in slug.split("-") if p)[:36]


def _import_workspace_snapshots_sync(
    workspace_dir: str = "", username: str = ""
) -> dict[str, Any]:
    settings = load_settings()
    target_dir = (workspace_dir or settings.get("workspace_dir") or "").strip()
    scan = scan_workspace_artifacts(target_dir)
    if not scan["exists"]:
        return {
            "imported_count": 0,
            "competitions_added": [],
            "scan": scan,
        }

    if target_dir and target_dir != settings.get("workspace_dir"):
        settings["workspace_dir"] = target_dir

    existing_slugs = {c["slug"] for c in settings.get("watched_competitions") or []}
    comps_added: list[str] = []
    imported = 0

    for slug in scan["discovered_competitions"]:
        try:
            clean = sanitize_slug(slug)
        except ValueError:
            continue
        if clean not in existing_slugs:
            upsert_watched_competition(clean, label=_pretty_label(clean))
            existing_slugs.add(clean)
            comps_added.append(clean)

    # Map configured direction hints
    settings = load_settings()
    dir_map = {
        c["slug"]: c.get("direction", "auto")
        for c in settings.get("watched_competitions") or []
    }

    for item in scan["leaderboard_csvs"]:
        try:
            clean = sanitize_slug(item["slug"])
            parsed = parse_leaderboard_csv(
                item["path"],
                username=username,
                direction_hint=dir_map.get(clean, "auto"),
                captured_at=item["captured_at"],
                source=f"workspace:{item['folder']}",
            )
            append_snapshot_record(clean, parsed)
            imported += 1
        except Exception as exc:
            logger.warning("Skipped workspace CSV %s: %s", item.get("path"), exc)

    settings = load_settings()
    settings["auto_imported_workspace"] = True
    if target_dir:
        settings["workspace_dir"] = target_dir
    save_settings(settings)

    return {
        "imported_count": imported,
        "competitions_added": comps_added,
        "scan": scan,
    }


def _compact_trend(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for h in history[-30:]:
        u = h.get("user") or {}
        c = h.get("cutoffs") or {}
        out.append(
            {
                "captured_at": h.get("captured_at"),
                "source": h.get("source"),
                "total_teams": h.get("total_teams"),
                "rank": u.get("rank"),
                "score": u.get("score"),
                "medal": u.get("medal"),
                "gold_score": c.get("gold_score"),
                "gold_rank": c.get("gold_rank"),
                "silver_score": c.get("silver_score"),
                "bronze_score": c.get("bronze_score"),
                "top1_score": c.get("top1_score"),
            }
        )
    return out


def _fetch_comp_live_bundle(
    comp_cfg: dict[str, Any],
    refresh_live: bool,
    settings: dict[str, Any],
    *,
    force_meta: bool = False,
) -> dict[str, Any]:
    slug = comp_cfg["slug"]
    meta_cache = (settings.get("competition_meta_cache") or {}).get(slug)
    subs_cache = (settings.get("submissions_cache") or {}).get(slug) or []
    meta_ttl_s = int(settings.get("meta_sync_interval_seconds") or 1800)
    errors: list[str] = []
    rate_limited = False

    meta = meta_cache
    subs = subs_cache

    if refresh_live and not _is_rate_limited():
        meta_fresh = False
        if not force_meta and isinstance(meta_cache, dict):
            fetched_dt = _parse_iso_utc(meta_cache.get("fetched_at"))
            if fetched_dt is not None:
                meta_fresh = (
                    datetime.now(timezone.utc) - fetched_dt
                ).total_seconds() < meta_ttl_s

        if not meta_fresh:
            try:
                live_meta = client.get_competition_meta(slug)
                if live_meta:
                    meta = live_meta
            except Exception as exc:
                if _is_rate_limit_error(exc):
                    _set_rate_limit_cooldown()
                    rate_limited = True
                errors.append(f"赛事元信息刷新失败: {exc}")

        if not rate_limited and not _is_rate_limited():
            try:
                subs = client.list_submissions(slug, limit=20)
            except Exception as exc:
                if _is_rate_limit_error(exc):
                    _set_rate_limit_cooldown()
                    rate_limited = True
                errors.append(f"提交列表刷新失败: {exc}")

    return {
        "slug": slug,
        "meta": meta,
        "submissions": subs,
        "errors": errors,
        "rate_limited": rate_limited,
    }


def _collect_overview(
    *,
    refresh_live: bool = True,
    refresh_slugs: Optional[set[str]] = None,
    selected_competition: str = "",
    notice: str = "",
    include_kernels: bool = True,
) -> dict[str, Any]:
    auth = client.check_auth()
    username = auth.get("username") or ""
    settings = load_settings()

    # One-time auto-import from local workspace if user has no watched competitions yet
    if (
        not settings.get("watched_competitions")
        and not settings.get("auto_imported_workspace")
        and settings.get("workspace_dir")
    ):
        res = _import_workspace_snapshots_sync(
            settings.get("workspace_dir", ""), username=username
        )
        if res["imported_count"] > 0 and not notice:
            notice = (
                f"已自动从本地工作区导入 {len(res['competitions_added'])} 个比赛、"
                f"{res['imported_count']} 份历史榜单快照"
            )
        settings = load_settings()

    watched: list[dict[str, Any]] = list(settings.get("watched_competitions") or [])
    live_bundles: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    if refresh_live and _is_rate_limited():
        warnings.append(
            f"Kaggle 接口短暂限流，冷却至 {_auto_sync_state.get('rate_limited_until') or ''}（当前展示本地缓存）"
        )
    elif watched and auth.get("authenticated") and refresh_live:
        targets = (
            [cfg for cfg in watched if cfg["slug"] in refresh_slugs]
            if refresh_slugs is not None
            else watched
        )
        for idx, cfg in enumerate(targets):
            if idx > 0:
                time.sleep(0.4)
            if _is_rate_limited():
                warnings.append("触发 Kaggle 429 限流，已暂停本轮其余刷新并回退本地缓存")
                break
            b = _fetch_comp_live_bundle(cfg, True, settings)
            live_bundles[b["slug"]] = b
            if b["errors"]:
                warnings.extend([f"[{b['slug']}] {e}" for e in b["errors"]])

        # Persist refreshed caches
        meta_cache = dict(settings.get("competition_meta_cache") or {})
        subs_cache = dict(settings.get("submissions_cache") or {})
        for slug, b in live_bundles.items():
            if b.get("meta"):
                meta_cache[slug] = b["meta"]
            if b.get("submissions") is not None:
                subs_cache[slug] = b["submissions"]
        settings["competition_meta_cache"] = meta_cache
        settings["submissions_cache"] = subs_cache
        save_settings(settings)

    all_cv_logs: list[dict[str, Any]] = list(settings.get("cv_logs") or [])
    competitions_view: list[dict[str, Any]] = []

    for cfg in watched:
        slug = cfg["slug"]
        bundle = live_bundles.get(slug) or {}
        meta = bundle.get("meta") or (settings.get("competition_meta_cache") or {}).get(slug)
        subs = bundle.get("submissions")
        if subs is None:
            subs = (settings.get("submissions_cache") or {}).get(slug) or []

        history = load_snapshot_history(slug)
        latest_snap = history[-1] if history else None
        prev_snap = history[-2] if len(history) >= 2 else None
        snap_diff = diff_snapshots(prev_snap, latest_snap) if prev_snap and latest_snap else None

        effective_limit = int(
            cfg.get("daily_limit")
            or (meta.get("max_daily_submissions") if isinstance(meta, dict) else None)
            or 5
        )
        quota = compute_daily_quota(subs, daily_limit=effective_limit)

        direction = (
            (latest_snap.get("direction") if latest_snap else None)
            or (cfg.get("direction") if cfg.get("direction") in ("higher", "lower") else "higher")
        )
        comp_cv_logs = [x for x in all_cv_logs if x.get("competition") == slug]
        cv_analysis = analyze_cv_lb(comp_cv_logs, direction=direction)

        # Best public score from submissions as fallback when no LB snapshot yet
        best_sub_score = _best_sub_score_for_direction(subs, direction)

        competitions_view.append(
            {
                "slug": slug,
                "label": cfg.get("label") or _pretty_label(slug),
                "url": f"https://www.kaggle.com/competitions/{slug}",
                "direction": direction,
                "direction_config": cfg.get("direction", "auto"),
                "daily_limit": effective_limit,
                "target_medal": cfg.get("target_medal", "gold"),
                "notes": cfg.get("notes", ""),
                "meta": meta,
                "quota": quota,
                "submissions": subs[:15],
                "best_submission_score": best_sub_score,
                "snapshot_count": len(history),
                "latest_snapshot": latest_snap,
                "diff": snap_diff,
                "trend": _compact_trend(history),
                "cv_analysis": cv_analysis,
                "cv_logs": comp_cv_logs[:30],
            }
        )

    # Kernels
    kernels: list[dict[str, Any]] = list(settings.get("kernels_cache") or [])
    status_cache = dict(settings.get("kernel_status_cache") or {})
    if include_kernels and auth.get("authenticated") and (refresh_live or not kernels) and not _is_rate_limited():
        try:
            kernels = client.list_my_kernels(page_size=20)
            settings["kernels_cache"] = kernels
            save_settings(settings)
        except Exception as exc:
            if _is_rate_limit_error(exc):
                _set_rate_limit_cooldown()
            warnings.append(f"Kernel 列表刷新失败: {exc}")
    for k in kernels:
        cached = status_cache.get(k["ref"])
        if cached:
            k["status"] = cached.get("status")
            k["failure_message"] = cached.get("failure_message")
            k["status_checked_at"] = cached.get("checked_at")

    # Pick active competition
    active_slug = selected_competition or settings.get("selected_competition") or ""
    valid_slugs = [c["slug"] for c in competitions_view]
    if active_slug not in valid_slugs:
        active_slug = valid_slugs[0] if valid_slugs else ""

    workspace_scan = scan_workspace_artifacts(settings.get("workspace_dir", ""))

    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "auth": auth,
        "selected_competition": active_slug,
        "competitions": competitions_view,
        "kernels": kernels,
        "watched_kernels": list(settings.get("watched_kernels") or []),
        "all_cv_logs": all_cv_logs[:60],
        "preferences": {
            "poll_interval_seconds": int(settings.get("poll_interval_seconds") or 0),
            "auto_sync_enabled": bool(settings.get("auto_sync_enabled", True)),
            "submissions_sync_interval_seconds": int(
                settings.get("submissions_sync_interval_seconds") or 180
            ),
            "lb_sync_interval_seconds": int(
                settings.get("lb_sync_interval_seconds")
                if settings.get("lb_sync_interval_seconds") is not None
                else 900
            ),
            "workspace_dir": settings.get("workspace_dir") or "",
            "data_dir": str(get_data_dir()),
        },
        "auto_sync": _auto_sync_status_payload(settings),
        "workspace": {
            "exists": workspace_scan["exists"],
            "workspace_dir": workspace_scan["workspace_dir"],
            "csv_count": len(workspace_scan["leaderboard_csvs"]),
            "local_kernel_count": len(workspace_scan["local_kernels"]),
            "discovered_competitions": workspace_scan["discovered_competitions"],
            "local_kernels": workspace_scan["local_kernels"][:20],
        },
        "warnings": warnings[:8],
        "notice": notice,
    }


def _format_overview_text(snap: dict[str, Any]) -> str:
    auth = snap.get("auth") or {}
    lines = [
        f"# Kaggle Cockpit ({auth.get('username') or '未认证'})",
        f"- 更新时间: {snap.get('updated_at', '')}",
    ]
    if snap.get("notice"):
        lines.append(f"- 提示: {snap['notice']}")
    if not auth.get("authenticated"):
        lines.append(f"- 认证状态: 失败 ({auth.get('error')})")

    comps = snap.get("competitions") or []
    if not comps:
        lines.append("\n暂未关注比赛。可用 `watch_competition` 添加比赛或 `scan_local_workspace` 导入本地榜单。")
    else:
        lines.append(f"\n## 关注比赛 ({len(comps)})")
        for c in comps:
            q = c.get("quota") or {}
            ls = c.get("latest_snapshot") or {}
            u = ls.get("user") or {}
            cut = ls.get("cutoffs") or {}
            diff = c.get("diff") or {}
            rank_str = f"#{u['rank']}/{ls.get('total_teams')}" if u.get("rank") else "未上榜/无快照"
            medal = (u.get("medal") or "none").upper()
            delta_str = ""
            if diff.get("rank_delta") is not None:
                d = diff["rank_delta"]
                delta_str = f" ({'+' if d > 0 else ''}{d})"
            gap_g = u.get("gap_to_gold")
            gap_str = f"距金线 {gap_g}" if gap_g is not None else "无金线数据"
            lines.append(
                f"- **{c['label']}** (`{c['slug']}`): 排名 {rank_str}{delta_str} [{medal}] · "
                f"当前分 `{u.get('score')}` · 金线 `{cut.get('gold_score')}` ({gap_str}) · "
                f"今日配额 `{q.get('used_today_utc', 0)}/{q.get('daily_limit', 5)}` (剩 {q.get('remaining_today', 0)}, {q.get('reset_in_label', '')}后重置)"
            )

    ks = snap.get("kernels") or []
    if ks:
        lines.append(f"\n## 最近 Kernels ({len(ks)})")
        for k in ks[:5]:
            st = k.get("status") or "未探测"
            lines.append(f"- `{k['ref']}` ({st}) · 最近运行 {k.get('last_run_time', '')}")

    if snap.get("warnings"):
        lines.append("\n## 警告")
        for w in snap["warnings"]:
            lines.append(f"- {w}")

    return "\n".join(lines)


def _tool_result(snapshot: dict[str, Any], text: str = "") -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text or _format_overview_text(snapshot))],
        structuredContent=snapshot,
    )


def _error_result(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)],
        structuredContent={"ok": False, "error": message},
        isError=True,
    )


@mcp.resource(
    APP_URI,
    name="Kaggle Cockpit Dashboard",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": {"prefersBorder": False}},
)
def dashboard_html() -> str:
    html_path = Path(os.environ.get("KAGGLE_COCKPIT_APP_HTML", str(DEFAULT_HTML_PATH)))
    if not html_path.exists():
        return "<html><body><p>Kaggle Cockpit UI bundle not found. Run pnpm build in ui/.</p></body></html>"
    return html_path.read_text(encoding="utf-8")


@mcp.tool(
    name="open_kaggle_cockpit",
    title="Kaggle Cockpit",
    description="Open the interactive Kaggle Cockpit dashboard in the side pane or sidebar, showing watched competitions, live leaderboards, official Gold/Silver/Bronze cutoffs, snapshot diffs, daily UTC submission quotas, CV vs LB tracking, and remote Kernel status.",
    meta=PANE_META,
)
async def open_kaggle_cockpit(competition: str = "") -> types.CallToolResult:
    snap = await asyncio.to_thread(
        _collect_overview,
        refresh_live=True,
        selected_competition=competition,
    )
    return _tool_result(snap)


@mcp.tool(
    name="get_kaggle_overview",
    title="Get Kaggle Overview",
    description="Fetch current Kaggle Cockpit snapshot including watched competitions, latest LB ranks, medal cutoffs, snapshot diffs, daily UTC submission quotas, CV vs LB analytics, and recent Kernels. Set refresh_live=False for instant cached read.",
    meta=MODEL_AND_APP_META,
)
async def get_kaggle_overview(
    competition: str = "",
    refresh_live: bool = True,
) -> types.CallToolResult:
    snap = await asyncio.to_thread(
        _collect_overview,
        refresh_live=refresh_live,
        selected_competition=competition,
    )
    return _tool_result(snap)


@mcp.tool(
    name="watch_competition",
    title="Watch or Manage Competition",
    description="Add, update, or remove a Kaggle competition in Kaggle Cockpit watchlist. Supports slug or full Kaggle competition URL, custom label, score direction ('auto'|'higher'|'lower'), daily submission limit, target medal ('gold'|'silver'|'bronze'), and notes.",
    meta=MODEL_AND_APP_META,
)
async def watch_competition(
    slug: str,
    action: Literal["add", "update", "remove"] = "add",
    label: str = "",
    direction: Literal["auto", "higher", "lower"] = "auto",
    daily_limit: int = 5,
    target_medal: Literal["gold", "silver", "bronze"] = "gold",
    notes: str = "",
) -> types.CallToolResult:
    try:
        clean = sanitize_slug(slug)
        if action == "remove":
            removed = await asyncio.to_thread(remove_watched_competition, clean)
            notice = f"已取消关注比赛 `{clean}`" if removed else f"比赛 `{clean}` 不在关注列表中"
        else:
            await asyncio.to_thread(
                upsert_watched_competition,
                clean,
                label=label or _pretty_label(clean),
                direction=direction,
                daily_limit=daily_limit,
                target_medal=target_medal,
                notes=notes,
            )
            notice = f"已保存比赛 `{clean}` 的关注配置"
        snap = await asyncio.to_thread(
            _collect_overview,
            refresh_live=(action != "remove"),
            selected_competition="" if action == "remove" else clean,
            notice=notice,
        )
        return _tool_result(snap)
    except Exception as exc:
        return _error_result(f"更新关注比赛失败：{exc}")


@mcp.tool(
    name="fetch_leaderboard_snapshot",
    title="Fetch Live Leaderboard Snapshot",
    description="Download the full live public leaderboard CSV for a Kaggle competition, compute official Gold/Silver/Bronze cutoffs, your exact rank & gap to medals, and diff against the previous saved snapshot.",
    meta=MODEL_AND_APP_META,
)
async def fetch_leaderboard_snapshot(competition: str) -> types.CallToolResult:
    try:
        clean = sanitize_slug(competition)
        auth = await asyncio.to_thread(client.check_auth)
        if not auth.get("authenticated"):
            return _error_result(f"Kaggle 未认证：{auth.get('error')}")
        username = auth.get("username") or ""

        settings = load_settings()
        cfg = next(
            (c for c in settings.get("watched_competitions") or [] if c["slug"] == clean),
            None,
        )
        if cfg is None:
            cfg = upsert_watched_competition(clean, label=_pretty_label(clean))

        dest_dir = get_snapshots_dir(clean)
        csv_path = await asyncio.to_thread(client.download_leaderboard_csv, clean, dest_dir)
        parsed = await asyncio.to_thread(
            parse_leaderboard_csv,
            csv_path,
            username=username,
            direction_hint=cfg.get("direction", "auto"),
            source="live",
        )
        await asyncio.to_thread(append_snapshot_record, clean, parsed)

        u = parsed.get("user") or {}
        notice = (
            f"已抓取 `{clean}` 最新全量榜单 ({parsed['total_teams']} 队)"
            + (f" · 当前排名 #{u['rank']} ({u['score']})" if u.get("rank") else "")
        )
        snap = await asyncio.to_thread(
            _collect_overview,
            refresh_live=True,
            refresh_slugs={clean},
            selected_competition=clean,
            notice=notice,
        )
        return _tool_result(snap)
    except Exception as exc:
        if _is_rate_limit_error(exc):
            _set_rate_limit_cooldown()
        return _error_result(f"抓取榜单快照失败：{exc}")


@mcp.tool(
    name="list_competition_submissions",
    title="List Competition Submissions & Daily Quota",
    description="Fetch recent submissions for a Kaggle competition and calculate today's UTC submission count, remaining daily quota, and countdown to UTC midnight reset.",
    meta=MODEL_AND_APP_META,
)
async def list_competition_submissions(
    competition: str, limit: int = 20
) -> types.CallToolResult:
    try:
        clean = sanitize_slug(competition)
        subs = await asyncio.to_thread(client.list_submissions, clean, limit)
        settings = load_settings()
        cfg = next(
            (c for c in settings.get("watched_competitions") or [] if c["slug"] == clean),
            {},
        )
        quota = compute_daily_quota(subs, daily_limit=int(cfg.get("daily_limit") or 5))
        lines = [
            f"## `{clean}` 提交记录 (今日 UTC 已用 {quota['used_today_utc']}/{quota['daily_limit']}，剩余 {quota['remaining_today']}，{quota['reset_in_label']} 后重置)"
        ]
        for s in subs[:15]:
            lines.append(
                f"- [{s['status']}] `{s['date'][:19]}` · score=`{s['public_score']}` · `{s['file_name']}` · {s['description'][:90]}"
            )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text="\n".join(lines))],
            structuredContent={
                "competition": clean,
                "quota": quota,
                "submissions": subs,
            },
        )
    except Exception as exc:
        return _error_result(f"拉取提交列表失败：{exc}")


@mcp.tool(
    name="submit_kaggle_file",
    title="Submit File to Kaggle Competition",
    description="Submit a local prediction file to a Kaggle competition after verifying file existence, non-empty size, and daily UTC quota. Always confirm with the user before submitting.",
    meta=MODEL_AND_APP_META,
)
async def submit_kaggle_file(
    competition: str,
    file_path: str,
    message: str,
) -> types.CallToolResult:
    try:
        clean = sanitize_slug(competition)
        res = await asyncio.to_thread(client.submit_file, clean, file_path, message)
        snap = await asyncio.to_thread(
            _collect_overview,
            refresh_live=True,
            refresh_slugs={clean},
            selected_competition=clean,
            notice=f"已提交 `{Path(file_path).name}` 到 `{clean}`：{res['response']}",
        )
        return _tool_result(snap)
    except Exception as exc:
        return _error_result(f"提交失败：{exc}")


@mcp.tool(
    name="list_kaggle_kernels",
    title="List My Kaggle Kernels",
    description="List your Kaggle Kernels and optionally probe live execution status (RUNNING/COMPLETE/ERROR) for the top N recent kernels.",
    meta=MODEL_AND_APP_META,
)
async def list_kaggle_kernels(
    search: str = "",
    page_size: int = 20,
    check_status_top: int = 5,
) -> types.CallToolResult:
    try:
        kernels = await asyncio.to_thread(client.list_my_kernels, page_size, search)
        settings = load_settings()
        cache = dict(settings.get("kernel_status_cache") or {})
        probe_refs = [k["ref"] for k in kernels[: max(0, min(10, check_status_top))]]
        if probe_refs:
            def _probe(ref: str) -> tuple[str, Optional[dict[str, Any]]]:
                try:
                    return ref, client.get_kernel_status(ref)
                except Exception as exc:
                    return ref, {"ref": ref, "status": "CHECK_FAILED", "failure_message": str(exc)}

            with ThreadPoolExecutor(max_workers=min(4, len(probe_refs))) as pool:
                for ref, st in pool.map(_probe, probe_refs):
                    if st:
                        cache[ref] = st
            settings["kernel_status_cache"] = cache
            save_settings(settings)

        for k in kernels:
            if k["ref"] in cache:
                k["status"] = cache[k["ref"]].get("status")
                k["failure_message"] = cache[k["ref"]].get("failure_message")
                k["status_checked_at"] = cache[k["ref"]].get("checked_at")

        lines = [f"## 我的 Kaggle Kernels ({len(kernels)})"]
        for k in kernels[:15]:
            st = k.get("status") or "未探测"
            err = f" — {k['failure_message']}" if k.get("failure_message") else ""
            lines.append(f"- `{k['ref']}` [{st}] · {k.get('last_run_time', '')[:19]}{err}")

        return types.CallToolResult(
            content=[types.TextContent(type="text", text="\n".join(lines))],
            structuredContent={"kernels": kernels},
        )
    except Exception as exc:
        return _error_result(f"获取 Kernel 列表失败：{exc}")


@mcp.tool(
    name="get_kaggle_kernel_status",
    title="Get Kaggle Kernel Status",
    description="Check the live execution status (RUNNING, COMPLETE, ERROR, QUEUED) and any failure message for a Kaggle Kernel ref (username/slug).",
    meta=MODEL_AND_APP_META,
)
async def get_kaggle_kernel_status(kernel_ref: str) -> types.CallToolResult:
    try:
        st = await asyncio.to_thread(client.get_kernel_status, kernel_ref)
        settings = load_settings()
        cache = dict(settings.get("kernel_status_cache") or {})
        cache[st["ref"]] = st
        settings["kernel_status_cache"] = cache
        save_settings(settings)
        msg = f"Kernel `{st['ref']}` 状态: **{st['status']}**"
        if st.get("failure_message"):
            msg += f"\n错误信息: {st['failure_message']}"
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=msg)],
            structuredContent=st,
        )
    except Exception as exc:
        return _error_result(f"查询 Kernel 状态失败：{exc}")


@mcp.tool(
    name="pull_kaggle_kernel_output",
    title="Pull Kaggle Kernel Output",
    description="Download output files and execution logs from a completed Kaggle Kernel to a local directory.",
    meta=MODEL_AND_APP_META,
)
async def pull_kaggle_kernel_output(
    kernel_ref: str,
    output_dir: str = "",
) -> types.CallToolResult:
    try:
        slug_part = kernel_ref.strip().split("/")[-1]
        if output_dir.strip():
            dest = Path(output_dir).expanduser().resolve()
        else:
            dest = get_data_dir() / "kernel_outputs" / slug_part
        res = await asyncio.to_thread(client.pull_kernel_output, kernel_ref, dest)
        text = (
            f"已拉取 Kernel `{kernel_ref}` 输出到 `{res['output_dir']}`，"
            f"共 {len(res['files'])} 个文件，{len(res['log_files'])} 个日志。"
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"拉取 Kernel 输出失败：{exc}")


@mcp.tool(
    name="log_cv_experiment",
    title="Log CV vs LB Experiment",
    description="Record an experiment's local CV score alongside its Public LB score (optional), submission ref, compute source (e.g. colab-a100, colab-l4, kaggle-gpu, local), and notes for CV-LB correlation and overfitting tracking.",
    meta=MODEL_AND_APP_META,
)
async def log_cv_experiment(
    competition: str,
    experiment: str,
    cv_score: float,
    lb_score: Optional[float] = None,
    submission_ref: str = "",
    compute_source: str = "",
    notes: str = "",
) -> types.CallToolResult:
    try:
        clean = sanitize_slug(competition)
        entry = await asyncio.to_thread(
            add_cv_log,
            competition=clean,
            experiment=experiment,
            cv_score=cv_score,
            lb_score=lb_score,
            submission_ref=submission_ref,
            compute_source=compute_source,
            notes=notes,
        )
        snap = await asyncio.to_thread(
            _collect_overview,
            refresh_live=False,
            selected_competition=clean,
            notice=f"已记录实验「{entry['experiment']}」(CV={entry['cv_score']}"
            + (f", LB={entry['lb_score']}" if entry["lb_score"] is not None else "")
            + ")",
        )
        return _tool_result(snap)
    except Exception as exc:
        return _error_result(f"记录 CV/LB 实验失败：{exc}")


@mcp.tool(
    name="delete_cv_experiment",
    title="Delete CV vs LB Experiment",
    description="Delete a logged CV vs LB experiment entry by its ID.",
    meta=MODEL_AND_APP_META,
)
async def delete_cv_experiment(entry_id: str) -> types.CallToolResult:
    try:
        removed = await asyncio.to_thread(delete_cv_log, entry_id)
        notice = "已删除该实验记录" if removed else "未找到对应实验记录"
        snap = await asyncio.to_thread(
            _collect_overview, refresh_live=False, notice=notice
        )
        return _tool_result(snap)
    except Exception as exc:
        return _error_result(f"删除实验记录失败：{exc}")


@mcp.tool(
    name="scan_local_workspace",
    title="Scan & Import Local Kaggle Workspace",
    description="Scan a local Kaggle workspace directory (e.g. ~/kaggle) for historical *-publicleaderboard*.csv snapshots and kernel-metadata.json files, and optionally import them into Kaggle Cockpit.",
    meta=MODEL_AND_APP_META,
)
async def scan_local_workspace(
    workspace_dir: str = "",
    import_snapshots: bool = True,
) -> types.CallToolResult:
    try:
        auth = await asyncio.to_thread(client.check_auth)
        username = auth.get("username") or ""
        if import_snapshots:
            res = await asyncio.to_thread(
                _import_workspace_snapshots_sync, workspace_dir, username
            )
            notice = (
                f"工作区扫描完成：发现 {len(res['scan']['discovered_competitions'])} 个比赛、"
                f"{len(res['scan']['leaderboard_csvs'])} 份榜单 CSV（已导入 {res['imported_count']} 份）、"
                f"{len(res['scan']['local_kernels'])} 个本地 Kernel 配置"
            )
            snap = await asyncio.to_thread(
                _collect_overview, refresh_live=True, notice=notice
            )
            return _tool_result(snap)
        else:
            settings = load_settings()
            scan = await asyncio.to_thread(
                scan_workspace_artifacts,
                workspace_dir or settings.get("workspace_dir", ""),
            )
            return types.CallToolResult(
                content=[
                    types.TextContent(
                        type="text",
                        text=f"工作区 `{scan['workspace_dir']}`: 发现 {len(scan['discovered_competitions'])} 个比赛, {len(scan['leaderboard_csvs'])} 份榜单 CSV, {len(scan['local_kernels'])} 个本地 Kernel。",
                    )
                ],
                structuredContent=scan,
            )
    except Exception as exc:
        return _error_result(f"扫描本地工作区失败：{exc}")


@mcp.tool(
    name="app_update_settings",
    title="Update Kaggle Cockpit Settings",
    description="App-only tool to persist dashboard preferences (poll interval, workspace directory, selected competition, pinned kernels).",
    meta=APP_ONLY_META,
)
async def app_update_settings(
    poll_interval_seconds: Optional[int] = None,
    auto_sync_enabled: Optional[bool] = None,
    lb_sync_interval_seconds: Optional[int] = None,
    workspace_dir: Optional[str] = None,
    selected_competition: Optional[str] = None,
    toggle_watched_kernel: Optional[str] = None,
) -> types.CallToolResult:
    try:
        settings = load_settings()
        notices: list[str] = []
        if poll_interval_seconds is not None:
            val = int(poll_interval_seconds)
            if val not in ALLOWED_POLL_INTERVALS:
                return _error_result(f"刷新间隔仅支持 {ALLOWED_POLL_INTERVALS}")
            settings["poll_interval_seconds"] = val
            settings["auto_sync_migrated_v2"] = True
            notices.append(f"界面轮询设为 {'关闭' if val == 0 else f'{val}s'}")
        if auto_sync_enabled is not None:
            settings["auto_sync_enabled"] = bool(auto_sync_enabled)
            settings["auto_sync_migrated_v2"] = True
            notices.append(f"后台自动同步已{'开启' if auto_sync_enabled else '关闭'}")
        if lb_sync_interval_seconds is not None:
            val = int(lb_sync_interval_seconds)
            if val not in ALLOWED_LB_SYNC_INTERVALS:
                return _error_result(f"榜单同步间隔仅支持 {ALLOWED_LB_SYNC_INTERVALS}")
            settings["lb_sync_interval_seconds"] = val
            settings["auto_sync_migrated_v2"] = True
            notices.append(f"榜单自动同步设为 {'手动' if val == 0 else f'{val // 60}m'}")
        if workspace_dir is not None:
            settings["workspace_dir"] = workspace_dir.strip()
            notices.append("已更新本地工作区路径")
        if selected_competition is not None:
            settings["selected_competition"] = selected_competition.strip()
        if toggle_watched_kernel:
            ref = toggle_watched_kernel.strip()
            wk = list(settings.get("watched_kernels") or [])
            if ref in wk:
                wk.remove(ref)
                notices.append(f"已取消置顶 Kernel `{ref}`")
            else:
                wk.insert(0, ref)
                notices.append(f"已置顶监控 Kernel `{ref}`")
            settings["watched_kernels"] = wk[:20]
        save_settings(settings)
        snap = await asyncio.to_thread(
            _collect_overview,
            refresh_live=False,
            selected_competition=settings.get("selected_competition", ""),
            notice="；".join(notices),
        )
        return _tool_result(snap)
    except Exception as exc:
        return _error_result(f"保存设置失败：{exc}")


def _sync_leaderboards_batch(
    *,
    only_needed: bool,
    max_downloads: int = 5,
    spacing_s: float = 2.0,
) -> tuple[int, list[str], Optional[str]]:
    """Sequentially refresh watched competition leaderboards safely under rate limits."""
    auth = client.check_auth()
    if not auth.get("authenticated"):
        return 0, [], f"Kaggle 未认证：{auth.get('error')}"
    username = auth.get("username") or ""
    settings = load_settings()
    watched = list(settings.get("watched_competitions") or [])
    if not watched:
        return 0, [], None

    subs_cache = dict(settings.get("submissions_cache") or {})
    lb_interval_s = int(
        settings.get("lb_sync_interval_seconds")
        if settings.get("lb_sync_interval_seconds") is not None
        else 900
    )
    now_utc = datetime.now(timezone.utc)
    updated: list[str] = []
    err_msg: Optional[str] = None

    for cfg in watched:
        if len(updated) >= max_downloads:
            break
        if _is_rate_limited():
            err_msg = "触发限流冷却，已跳过剩余榜单抓取"
            break
        slug = cfg["slug"]
        history = load_snapshot_history(slug)
        latest_snap = history[-1] if history else None
        direction = (
            (latest_snap.get("direction") if latest_snap else None)
            or (cfg.get("direction") if cfg.get("direction") in ("higher", "lower") else "higher")
        )
        subs = subs_cache.get(slug) or []
        best_sub = _best_sub_score_for_direction(subs, direction)
        need, _reason = _needs_leaderboard_refresh(
            latest_snap, best_sub, lb_interval_s, now_utc=now_utc
        )
        if only_needed and not need:
            continue

        if updated:
            time.sleep(spacing_s)
        try:
            dest_dir = get_snapshots_dir(slug)
            csv_path = client.download_leaderboard_csv(slug, dest_dir)
            parsed = parse_leaderboard_csv(
                csv_path,
                username=username,
                direction_hint=cfg.get("direction", "auto"),
                source="auto" if only_needed else "live",
            )
            append_snapshot_record(slug, parsed)
            updated.append(slug)
            _auto_sync_state["last_lb_sync_at"] = datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            if _is_rate_limit_error(exc):
                _set_rate_limit_cooldown()
                err_msg = f"抓取 {slug} 时触发 429 限流，冷却 90s"
                break
            err_msg = f"抓取 {slug} 失败: {exc}"
            logger.warning("Leaderboard sync failed for %s: %s", slug, exc)

    return len(updated), updated, err_msg


def _run_background_sync_tick() -> None:
    if not _sync_lock.acquire(blocking=False):
        return
    try:
        settings = load_settings()
        if not settings.get("auto_sync_enabled", True):
            return
        if _is_rate_limited():
            return
        watched = list(settings.get("watched_competitions") or [])
        if not watched:
            return
        subs_interval = max(
            60, int(settings.get("submissions_sync_interval_seconds") or 180)
        )
        now_mono = time.monotonic()
        last_mono = float(_auto_sync_state.get("last_sync_mono") or 0.0)
        if last_mono > 0 and (now_mono - last_mono) < subs_interval:
            return

        auth = client.check_auth()
        if not auth.get("authenticated"):
            return

        _auto_sync_state["in_progress"] = True
        _auto_sync_state["last_error"] = None
        last_err: Optional[str] = None

        meta_cache = dict(settings.get("competition_meta_cache") or {})
        subs_cache = dict(settings.get("submissions_cache") or {})
        for idx, cfg in enumerate(watched):
            if _is_rate_limited():
                last_err = "触发 Kaggle 429 限流，冷却 90s"
                break
            if idx > 0:
                time.sleep(1.2)
            b = _fetch_comp_live_bundle(cfg, True, settings)
            if b.get("meta"):
                meta_cache[b["slug"]] = b["meta"]
            if b.get("submissions") is not None:
                subs_cache[b["slug"]] = b["submissions"]
            if b["errors"]:
                last_err = b["errors"][0]

        settings["competition_meta_cache"] = meta_cache
        settings["submissions_cache"] = subs_cache

        if not _is_rate_limited():
            try:
                ks = client.list_my_kernels(page_size=20)
                settings["kernels_cache"] = ks
                status_cache = dict(settings.get("kernel_status_cache") or {})
                probe_refs = [
                    k["ref"]
                    for k in ks[:5]
                    if (status_cache.get(k["ref"]) or {}).get("status")
                    in ("RUNNING", "QUEUED", None)
                ][:3]
                for ref in probe_refs:
                    if _is_rate_limited():
                        break
                    time.sleep(0.5)
                    try:
                        status_cache[ref] = client.get_kernel_status(ref)
                    except Exception as exc:
                        if _is_rate_limit_error(exc):
                            _set_rate_limit_cooldown()
                            break
                settings["kernel_status_cache"] = status_cache
            except Exception as exc:
                if _is_rate_limit_error(exc):
                    _set_rate_limit_cooldown()
                    last_err = "Kernel 列表触发 429 限流，冷却 90s"
                else:
                    last_err = f"Kernel 刷新失败: {exc}"

        save_settings(settings)

        if not _is_rate_limited():
            _cnt, _updated, lb_err = _sync_leaderboards_batch(
                only_needed=True, max_downloads=2, spacing_s=2.5
            )
            if lb_err:
                last_err = lb_err

        _auto_sync_state["last_sync_at"] = datetime.now(timezone.utc).isoformat()
        _auto_sync_state["last_sync_mono"] = time.monotonic()
        _auto_sync_state["last_error"] = last_err
    except Exception as exc:
        _auto_sync_state["last_error"] = str(exc)
        logger.warning("Background auto-sync tick error: %s", exc)
    finally:
        _auto_sync_state["in_progress"] = False
        _sync_lock.release()


def _auto_sync_loop() -> None:
    _auto_sync_state["running"] = True
    logger.info("Background auto-sync worker started (checks every 20s)")
    time.sleep(5.0)
    while True:
        try:
            _run_background_sync_tick()
        except Exception as exc:
            logger.warning("Auto-sync loop error: %s", exc)
        time.sleep(20.0)


def _start_auto_sync_worker() -> None:
    global _auto_sync_thread, _auto_sync_started
    if _auto_sync_started:
        return
    _auto_sync_started = True
    _auto_sync_thread = threading.Thread(
        target=_auto_sync_loop, name="kaggle-cockpit-auto-sync", daemon=True
    )
    _auto_sync_thread.start()


@mcp.tool(
    name="app_sync_all_leaderboards",
    title="Sync All Watched Leaderboards",
    description="App-only tool to gently refresh full public leaderboard snapshots for all watched competitions sequentially with rate-limit spacing.",
    meta=APP_ONLY_META,
)
async def app_sync_all_leaderboards() -> types.CallToolResult:
    try:
        def _run() -> tuple[int, list[str], Optional[str]]:
            with _sync_lock:
                _auto_sync_state["in_progress"] = True
                try:
                    return _sync_leaderboards_batch(
                        only_needed=False, max_downloads=10, spacing_s=2.0
                    )
                finally:
                    _auto_sync_state["in_progress"] = False

        cnt, updated, err_msg = await asyncio.to_thread(_run)
        notice = f"已顺序刷新 {cnt} 个比赛的最新榜单"
        if updated:
            notice += f"（{', '.join(updated)}）"
        if err_msg:
            notice += f" · {err_msg}"
        snap = await asyncio.to_thread(
            _collect_overview, refresh_live=False, notice=notice
        )
        return _tool_result(snap)
    except Exception as exc:
        return _error_result(f"批量刷新榜单失败：{exc}")


@mcp.tool(
    name="app_check_kernel_statuses",
    title="Batch Check Kernel Statuses",
    description="App-only tool to probe live execution status for a list of Kaggle Kernel refs.",
    meta=APP_ONLY_META,
)
async def app_check_kernel_statuses(
    kernel_refs: Optional[list[str]] = None,
) -> types.CallToolResult:
    try:
        refs = [r.strip() for r in (kernel_refs or []) if r and "/" in r][:10]
        if not refs:
            ks = await asyncio.to_thread(client.list_my_kernels, 8)
            refs = [k["ref"] for k in ks[:6]]

        def _probe(ref: str) -> tuple[str, dict[str, Any]]:
            try:
                return ref, client.get_kernel_status(ref)
            except Exception as exc:
                return ref, {
                    "ref": ref,
                    "status": "CHECK_FAILED",
                    "failure_message": str(exc),
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                }

        results: dict[str, dict[str, Any]] = {}
        if refs:
            def _run_batch() -> dict[str, dict[str, Any]]:
                out: dict[str, dict[str, Any]] = {}
                with ThreadPoolExecutor(max_workers=min(4, len(refs))) as pool:
                    for ref, st in pool.map(_probe, refs):
                        out[ref] = st
                return out

            results = await asyncio.to_thread(_run_batch)
            settings = load_settings()
            cache = dict(settings.get("kernel_status_cache") or {})
            cache.update(results)
            settings["kernel_status_cache"] = cache
            save_settings(settings)

        snap = await asyncio.to_thread(
            _collect_overview,
            refresh_live=False,
            notice=f"已探测 {len(results)} 个 Kernel 的最新运行状态",
        )
        return _tool_result(snap)
    except Exception as exc:
        return _error_result(f"批量查询 Kernel 状态失败：{exc}")


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data-dir", dest="data_dir", default=None)
    args, _ = parser.parse_known_args()
    data_dir = args.data_dir or os.environ.get("KAGGLE_COCKPIT_DATA_DIR")
    if data_dir:
        set_data_dir(data_dir)
    _start_auto_sync_worker()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
