#!/usr/bin/env python3
"""Weekly YouTube Shorts Performance Sync & Prompt Feedback Engine.

Fetches `statistics` and `contentDetails` for all `youtube_video_id` entries in
`cloud/state/published_videos.json` via YouTube Data API v3 (`videos.list`), computes
`like_rate` and `comment_rate` per slot and style (`stick-story` vs `literal-diagram`),
and writes a compact `cloud/state/performance_summary.json` consumed by `cloud_runner.py`.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from googleapiclient.discovery import build
except ImportError:
    build = None

from cloud.state_manager import STATE_DIR, StateManager, atomic_save, load_json_safe
from cloud.upload_youtube import get_authenticated_service

DEFAULT_SUMMARY_FILE = STATE_DIR / "performance_summary.json"


def build_youtube_read_service() -> Optional[Any]:
    """Builds a YouTube Data API v3 read client using OAuth credentials or YOUTUBE_API_KEY."""
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if api_key and build is not None:
        return build("youtube", "v3", developerKey=api_key)

    if all(os.environ.get(k) for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")):
        return get_authenticated_service()

    return None


def fetch_video_statistics(youtube: Any, video_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Calls YouTube videos.list(part='statistics,contentDetails') in chunks of 50."""
    clean_ids = [str(v).strip() for v in video_ids if str(v).strip()]
    stats: Dict[str, Dict[str, Any]] = {}
    if not clean_ids or youtube is None:
        return stats

    for start in range(0, len(clean_ids), 50):
        batch = clean_ids[start:start + 50]
        resp = youtube.videos().list(
            part="statistics,contentDetails",
            id=",".join(batch),
        ).execute()
        for item in (resp or {}).get("items", []):
            vid = str(item.get("id", "")).strip()
            if not vid:
                continue
            st = item.get("statistics", {}) or {}
            cd = item.get("contentDetails", {}) or {}
            views = int(st.get("viewCount", 0) or 0)
            likes = int(st.get("likeCount", 0) or 0)
            comments = int(st.get("commentCount", 0) or 0)
            stats[vid] = {
                "views": views,
                "likes": likes,
                "comments": comments,
                "duration_iso": str(cd.get("duration", "")),
            }
    return stats


def _aggregate_group(items: List[Dict[str, Any]], key_field: str) -> Dict[str, Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in items:
        key = str(row.get(key_field) or "unknown").strip() or "unknown"
        groups.setdefault(key, []).append(row)

    out: Dict[str, Dict[str, Any]] = {}
    for key, rows in sorted(groups.items()):
        n = len(rows)
        tot_views = sum(r["views"] for r in rows)
        tot_likes = sum(r["likes"] for r in rows)
        tot_comments = sum(r["comments"] for r in rows)
        out[key] = {
            "count": n,
            "total_views": tot_views,
            "avg_views": round(tot_views / n, 2),
            "avg_like_rate": round(tot_likes / tot_views, 6) if tot_views > 0 else round(sum(r["like_rate"] for r in rows) / n, 6),
            "avg_comment_rate": round(tot_comments / tot_views, 6) if tot_views > 0 else round(sum(r["comment_rate"] for r in rows) / n, 6),
        }
    return out


def compute_performance_summary(
    video_records: List[Dict[str, Any]],
    stats_by_id: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Computes per-video rates, per-slot/per-style breakdowns, top 5 winners & bottom 5 underperformers."""
    enriched: List[Dict[str, Any]] = []
    for rec in video_records:
        vid = str(rec.get("youtube_video_id") or rec.get("youtube_id") or "").strip()
        if not vid or vid.lower() in {"pending", "zapier-release", "dry_run"}:
            continue
        st = stats_by_id.get(vid, {})
        views = int(st.get("views", rec.get("views", 0)) or 0)
        likes = int(st.get("likes", rec.get("likes", 0)) or 0)
        comments = int(st.get("comments", rec.get("comments", 0)) or 0)
        like_rate = round(likes / views, 6) if views > 0 else 0.0
        comment_rate = round(comments / views, 6) if views > 0 else 0.0
        enriched.append({
            "youtube_video_id": vid,
            "title": str(rec.get("title") or ""),
            "topic": str(rec.get("topic") or ""),
            "slot_id": str(rec.get("slot_id") or "unknown"),
            "style": str(rec.get("style") or "unknown"),
            "publish_window": str(rec.get("publish_window") or "unknown"),
            "published_at": str(rec.get("published_at") or ""),
            "duration_iso": str(st.get("duration_iso", rec.get("duration_iso", ""))),
            "views": views,
            "likes": likes,
            "comments": comments,
            "like_rate": like_rate,
            "comment_rate": comment_rate,
        })

    ranked = sorted(enriched, key=lambda r: (r["views"], r["like_rate"], r["likes"]), reverse=True)
    top_count = 5 if len(ranked) >= 10 else min(5, len(ranked))
    top_performers = ranked[:top_count]
    top_ids = {r["youtube_video_id"] for r in top_performers}
    bottom_performers = [r for r in reversed(ranked) if r["youtube_video_id"] not in top_ids][:5]

    return {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_videos": len(enriched),
        "by_slot": _aggregate_group(enriched, "slot_id"),
        "by_style": _aggregate_group(enriched, "style"),
        "by_window": _aggregate_group(enriched, "publish_window"),
        "top_performers": top_performers,
        "bottom_performers": bottom_performers,
        "videos": ranked,
    }


def format_performance_prompt_guidance(
    summary_path: Optional[Path] = None,
    state_dir: Optional[Path] = None,
) -> str:
    """Formats top 5 winning and bottom 5 underperforming hooks for Gemini few-shot guidance."""
    target = Path(summary_path) if summary_path else (Path(state_dir) / "performance_summary.json" if state_dir else DEFAULT_SUMMARY_FILE)
    data = load_json_safe(target, None)
    if not isinstance(data, dict):
        return ""

    top = data.get("top_performers") or []
    bottom = data.get("bottom_performers") or []
    if not top and not bottom:
        return ""

    lines: List[str] = ["\nREAL CHANNEL PERFORMANCE FEEDBACK (model hooks like these winners; avoid patterns like these underperformers):"]
    if top:
        lines.append("TOP WINNERS:")
        for r in top[:5]:
            lines.append(
                f'- "{r.get("title", "")}" (style={r.get("style", "unknown")}, '
                f'window={r.get("publish_window", "unknown")}, '
                f'views={r.get("views", 0)}, like_rate={float(r.get("like_rate", 0.0)):.2%})'
            )
    if bottom:
        lines.append("LOW PERFORMERS (AVOID THESE PATTERNS):")
        for r in bottom[:5]:
            lines.append(
                f'- "{r.get("title", "")}" (style={r.get("style", "unknown")}, '
                f'window={r.get("publish_window", "unknown")}, '
                f'views={r.get("views", 0)}, like_rate={float(r.get("like_rate", 0.0)):.2%})'
            )
    return "\n".join(lines) + "\n"


def sync_performance(
    state_dir: Optional[Path] = None,
    youtube_service: Any = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Syncs YouTube statistics for all published_videos.json entries and writes performance_summary.json."""
    state_mgr = StateManager(state_dir=state_dir)
    records = state_mgr.get_published_videos()
    video_ids = [str(r.get("youtube_video_id", "")).strip() for r in records if r.get("youtube_video_id")]

    stats_by_id: Dict[str, Dict[str, Any]] = {}
    if video_ids and not dry_run:
        yt = youtube_service if youtube_service is not None else build_youtube_read_service()
        if yt is None:
            print("[Analytics Sync] No YouTube API credentials configured; writing summary from cached state.")
        else:
            stats_by_id = fetch_video_statistics(yt, video_ids)

    summary = compute_performance_summary(records, stats_by_id)
    summary_file = state_mgr.state_dir / "performance_summary.json"
    if not dry_run:
        atomic_save(summary_file, summary)
        print(f"[Analytics Sync] Updated {summary_file} ({summary['total_videos']} videos summarized).")
    else:
        print(f"[Analytics Sync DRY RUN] Would write {summary['total_videos']} videos to {summary_file}.")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync YouTube Shorts performance statistics")
    parser.add_argument("--state-dir", default="", help="Override state directory (default: cloud/state)")
    parser.add_argument("--dry-run", action="store_true", help="Compute summary without calling YouTube API or saving")
    args = parser.parse_args()

    s_dir = Path(args.state_dir) if args.state_dir else None
    sync_performance(state_dir=s_dir, dry_run=args.dry_run)
