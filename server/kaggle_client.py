"""Resilient wrapper around KaggleApi with retry, normalization, and zip extraction."""

from __future__ import annotations

import logging
import os
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from kaggle.api.kaggle_api_extended import KaggleApi

logger = logging.getLogger("kaggle-cockpit")
T = TypeVar("T")


def _to_iso(dt: Any) -> str:
    if dt is None:
        return ""
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    return str(dt)


def _clean_status(raw: Any) -> str:
    s = str(raw or "").strip()
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    return s.upper() or "UNKNOWN"


def _unwrap_items(resp: Any, attr: str) -> list[Any]:
    """Unwrap kaggle==2.2.6 ApiList*Response wrappers or plain Python lists."""
    if resp is None:
        return []
    if hasattr(resp, attr):
        return list(getattr(resp, attr) or [])
    return list(resp)


class KaggleClient:
    """Thread-safe Kaggle API wrapper with automatic retry for transient SSL/network errors."""

    def __init__(self, max_retries: int = 3, base_backoff: float = 0.8) -> None:
        self._lock = threading.Lock()
        self._api: Optional[KaggleApi] = None
        self._max_retries = max_retries
        self._base_backoff = base_backoff

    def _get_api(self) -> KaggleApi:
        with self._lock:
            if self._api is None:
                api = KaggleApi()
                api.authenticate()
                self._api = api
            return self._api

    def reset(self) -> None:
        with self._lock:
            self._api = None

    def _call_with_retry(self, fn: Callable[[KaggleApi], T]) -> T:
        last_exc: Optional[Exception] = None
        for attempt in range(self._max_retries):
            try:
                api = self._get_api()
                return fn(api)
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                transient = any(
                    k in msg
                    for k in (
                        "SSLEOFError",
                        "SSLError",
                        "UNEXPECTED_EOF",
                        "ConnectionError",
                        "ReadTimeout",
                        "RemoteDisconnected",
                        "429",
                        "502",
                        "503",
                        "504",
                    )
                )
                if not transient or attempt == self._max_retries - 1:
                    raise
                sleep_s = self._base_backoff * (2**attempt)
                logger.warning(
                    "Transient Kaggle API error (attempt %d/%d): %s; retrying in %.1fs",
                    attempt + 1,
                    self._max_retries,
                    msg[:180],
                    sleep_s,
                )
                self.reset()
                time.sleep(sleep_s)
        assert last_exc is not None
        raise last_exc

    def check_auth(self) -> dict[str, Any]:
        kaggle_dir = Path(os.environ.get("KAGGLE_CONFIG_DIR") or (Path.home() / ".kaggle"))
        has_token = (kaggle_dir / "access_token").exists()
        has_json = (kaggle_dir / "kaggle.json").exists()
        try:
            api = self._get_api()
            username = api.get_config_value("username") or ""
            return {
                "authenticated": True,
                "username": username,
                "auth_method": "ACCESS_TOKEN" if has_token else ("KAGGLE_JSON" if has_json else "ENV"),
                "config_dir": str(kaggle_dir),
                "error": None,
            }
        except Exception as exc:
            return {
                "authenticated": False,
                "username": "",
                "auth_method": "NONE",
                "config_dir": str(kaggle_dir),
                "error": str(exc),
            }

    def get_competition_meta(self, slug: str) -> Optional[dict[str, Any]]:
        def _run(api: KaggleApi) -> Optional[dict[str, Any]]:
            comps = _unwrap_items(api.competitions_list(search=slug), "competitions")
            target = None
            for c in comps:
                ref = str(getattr(c, "ref", "") or "")
                c_slug = ref.rstrip("/").rsplit("/", 1)[-1].lower()
                if c_slug == slug.lower():
                    target = c
                    break
            if target is None and comps:
                target = comps[0]
            if target is None:
                return None
            deadline_dt = getattr(target, "deadline", None)
            days_left = None
            if isinstance(deadline_dt, datetime):
                d_utc = (
                    deadline_dt.replace(tzinfo=timezone.utc)
                    if deadline_dt.tzinfo is None
                    else deadline_dt
                )
                days_left = round((d_utc - datetime.now(timezone.utc)).total_seconds() / 86400.0, 1)
            return {
                "slug": slug,
                "ref": str(getattr(target, "ref", f"https://www.kaggle.com/competitions/{slug}")),
                "title": str(getattr(target, "title", "") or slug),
                "category": str(getattr(target, "category", "") or ""),
                "reward": str(getattr(target, "reward", "") or ""),
                "deadline": _to_iso(deadline_dt),
                "days_left": days_left,
                "team_count": int(getattr(target, "team_count", 0) or 0),
                "user_has_entered": bool(getattr(target, "user_has_entered", False)),
                "user_rank": getattr(target, "user_rank", None),
                "evaluation_metric": str(getattr(target, "evaluation_metric", "") or ""),
                "max_daily_submissions": getattr(target, "max_daily_submissions", None),
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            }

        return self._call_with_retry(_run)

    def list_submissions(self, slug: str, limit: int = 25) -> list[dict[str, Any]]:
        def _run(api: KaggleApi) -> list[dict[str, Any]]:
            subs = _unwrap_items(api.competition_submissions(slug), "submissions")
            out: list[dict[str, Any]] = []
            for s in subs[: max(1, min(100, limit))]:
                pub_raw = getattr(s, "public_score", None)
                priv_raw = getattr(s, "private_score", None)
                out.append(
                    {
                        "ref": str(getattr(s, "ref", "") or ""),
                        "file_name": str(getattr(s, "file_name", "") or ""),
                        "date": _to_iso(getattr(s, "date", None)),
                        "description": str(getattr(s, "description", "") or ""),
                        "status": _clean_status(getattr(s, "status", "")),
                        "public_score": str(pub_raw).strip() if pub_raw not in (None, "") else None,
                        "private_score": str(priv_raw).strip() if priv_raw not in (None, "") else None,
                        "error_description": str(getattr(s, "error_description", "") or "").strip() or None,
                    }
                )
            return out

        return self._call_with_retry(_run)

    def submit_file(self, slug: str, file_path: str, message: str) -> dict[str, Any]:
        fpath = Path(file_path).expanduser().resolve()
        if not fpath.is_file():
            raise FileNotFoundError(f"提交文件不存在：{fpath}")
        if fpath.stat().st_size == 0:
            raise ValueError(f"提交文件为空：{fpath}")
        msg = (message or "").strip() or f"Submitted {fpath.name} via Kaggle Cockpit"

        def _run(api: KaggleApi) -> dict[str, Any]:
            res = api.competition_submit(
                file_name=str(fpath),
                message=msg,
                competition=slug,
                quiet=True,
            )
            return {
                "ok": True,
                "competition": slug,
                "file_path": str(fpath),
                "file_size_bytes": fpath.stat().st_size,
                "message": msg,
                "response": str(res or "Successfully submitted"),
                "submitted_at": datetime.now(timezone.utc).isoformat(),
            }

        return self._call_with_retry(_run)

    def download_leaderboard_csv(self, slug: str, dest_dir: Path) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")

        def _run(api: KaggleApi) -> Path:
            api.competition_leaderboard_download(
                competition=slug, path=str(dest_dir), quiet=True
            )
            zip_path = dest_dir / f"{slug}.zip"
            if not zip_path.exists():
                zips = sorted(
                    dest_dir.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True
                )
                if not zips:
                    raise FileNotFoundError(f"未找到下载的榜单压缩包：{dest_dir}")
                zip_path = zips[0]

            extracted_csv: Optional[Path] = None
            with zipfile.ZipFile(zip_path, "r") as zf:
                csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
                if not csv_names:
                    raise ValueError(f"榜单压缩包内无 CSV 文件：{zip_path}")
                target_name = csv_names[0]
                out_csv = dest_dir / f"{slug}-publicleaderboard-{stamp}.csv"
                out_csv.write_bytes(zf.read(target_name))
                extracted_csv = out_csv
            try:
                zip_path.unlink(missing_ok=True)
            except Exception:
                pass
            assert extracted_csv is not None
            return extracted_csv

        return self._call_with_retry(_run)

    def list_my_kernels(self, page_size: int = 20, search: str = "") -> list[dict[str, Any]]:
        def _run(api: KaggleApi) -> list[dict[str, Any]]:
            kwargs: dict[str, Any] = {
                "mine": True,
                "page_size": max(1, min(50, int(page_size))),
            }
            if search.strip():
                kwargs["search"] = search.strip()
            ks = _unwrap_items(api.kernels_list(**kwargs), "kernels")
            out: list[dict[str, Any]] = []
            for k in ks:
                ref = str(getattr(k, "ref", "") or "")
                out.append(
                    {
                        "ref": ref,
                        "title": str(getattr(k, "title", "") or ref),
                        "author": str(getattr(k, "author", "") or ""),
                        "last_run_time": _to_iso(getattr(k, "last_run_time", None)),
                        "total_votes": int(getattr(k, "total_votes", 0) or 0),
                        "url": f"https://www.kaggle.com/code/{ref}" if ref else "",
                    }
                )
            out.sort(key=lambda x: x.get("last_run_time") or "", reverse=True)
            return out

        return self._call_with_retry(_run)

    def get_kernel_status(self, kernel_ref: str) -> dict[str, Any]:
        ref = (kernel_ref or "").strip()
        if "/" not in ref:
            raise ValueError(f"Kernel ref 格式应为 username/slug：{kernel_ref!r}")

        def _run(api: KaggleApi) -> dict[str, Any]:
            st = api.kernels_status(ref)
            status_val = getattr(st, "status", None)
            failure = getattr(st, "failure_message", None)
            if isinstance(st, dict):
                status_val = st.get("status")
                failure = st.get("failureMessage") or st.get("failure_message")
            return {
                "ref": ref,
                "status": _clean_status(status_val),
                "failure_message": str(failure or "").strip() or None,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "url": f"https://www.kaggle.com/code/{ref}",
            }

        return self._call_with_retry(_run)

    def pull_kernel_output(self, kernel_ref: str, dest_dir: Path) -> dict[str, Any]:
        ref = (kernel_ref or "").strip()
        if "/" not in ref:
            raise ValueError(f"Kernel ref 格式应为 username/slug：{kernel_ref!r}")
        dest_dir.mkdir(parents=True, exist_ok=True)

        def _run(api: KaggleApi) -> dict[str, Any]:
            files, _ = api.kernels_output(ref, path=str(dest_dir), quiet=True)
            downloaded = [
                {
                    "path": str(Path(f)),
                    "name": Path(f).name,
                    "size_bytes": Path(f).stat().st_size if Path(f).exists() else 0,
                }
                for f in (files or [])
            ]
            # Also list any log files created in dest_dir
            log_files = [str(p) for p in sorted(dest_dir.glob("*.log"))]
            return {
                "ok": True,
                "ref": ref,
                "output_dir": str(dest_dir),
                "files": downloaded,
                "log_files": log_files,
            }

        return self._call_with_retry(_run)
