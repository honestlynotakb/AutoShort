#!/usr/bin/env python3
"""Direct YouTube Data API v3 uploader using OAuth2 refresh token.

Uploads 1080x1920 MP4 Shorts directly to YouTube using rich metadata from
`release_metadata.json`, automatically posts the engagement pinned comment via
`commentThreads.insert`, and persists `youtube_video_id` + `published_at` into
`cloud/state/published_videos.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from googleapiclient.errors import HttpError
except ImportError:
    Credentials = None
    Request = None
    build = None
    HttpError = Exception
    MediaFileUpload = None

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cloud.state_manager import get_state_manager

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def get_authenticated_service(scopes: Optional[List[str]] = None):
    """Builds authenticated YouTube v3 client using OAuth2 refresh token."""
    if Credentials is None:
        raise ImportError(
            "google-api-python-client or google-auth-oauthlib is not installed in this environment."
        )

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]):
        raise ValueError(
            "Missing YouTube credentials! Ensure YOUTUBE_CLIENT_ID, "
            "YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN are set in environment/secrets."
        )

    # Keep scopes=None during refresh unless explicitly specified so older upload-only
    # refresh tokens keep working without triggering OAuth invalid_scope errors.
    creds = Credentials(
        None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=scopes,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def build_upload_payload(
    title: str,
    description: str,
    tags: Optional[List[str]] = None,
    category_id: str = "27",
    privacy_status: str = "public",
) -> Dict[str, Any]:
    """Constructs the exact YouTube videos.insert payload."""
    clean_title = str(title or "").strip()[:100]
    clean_desc = str(description or "").strip()[:5000]
    clean_tags: List[str] = []
    seen = set()
    for t in (tags or []):
        tok = str(t or "").strip().lstrip("#")
        if tok and tok.lower() not in seen:
            seen.add(tok.lower())
            clean_tags.append(tok)
    if not clean_tags:
        clean_tags = ["shorts", "science", "curiosity"]

    cat_str = str(category_id or "27").strip()
    if cat_str not in {"27", "28"} and not cat_str.isdigit():
        cat_str = "27"

    return {
        "snippet": {
            "title": clean_title,
            "description": clean_desc,
            "tags": clean_tags[:15],
            "categoryId": cat_str,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
            "license": "youtube",
        },
    }


def build_comment_payload(video_id: str, comment_text: str) -> Dict[str, Any]:
    """Constructs the exact YouTube commentThreads.insert payload."""
    return {
        "snippet": {
            "videoId": str(video_id),
            "topLevelComment": {
                "snippet": {
                    "textOriginal": str(comment_text or "").strip(),
                }
            },
        }
    }


def post_top_level_comment(youtube: Any, video_id: str, comment_text: str) -> Optional[str]:
    """Posts the top-level engagement comment on a newly uploaded Short."""
    text = str(comment_text or "").strip()
    if not text or not video_id:
        return None
    body = build_comment_payload(video_id, text)
    try:
        resp = youtube.commentThreads().insert(part="snippet", body=body).execute()
        cid = resp.get("id", "") if isinstance(resp, dict) else ""
        print(f"[YouTube Comment] Posted top-level engagement comment (id={cid or 'ok'}).")
        return cid or "posted"
    except Exception as e:
        print(
            f"[YouTube Comment Warning] Failed to auto-post top-level comment on {video_id} "
            f"(ensure token has youtube.force-ssl scope): {e}"
        )
        return None


def load_metadata_for_upload(metadata_path: Path) -> Dict[str, Any]:
    """Loads release_metadata.json and normalizes upload fields."""
    mp = Path(metadata_path)
    if not mp.exists():
        raise FileNotFoundError(f"Release metadata JSON not found: {mp}")
    raw = json.loads(mp.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Malformed release metadata JSON: {mp}")
    return raw


def format_zapier_release_notes(metadata_path: Optional[Path], video_url: str) -> str:
    """Formats cleanly delimited GitHub Release body fields for Zapier parsing."""
    meta: Dict[str, Any] = {}
    if metadata_path and Path(metadata_path).exists():
        try:
            meta = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
        except Exception:
            meta = {}

    title = str(meta.get("title") or meta.get("clean_title") or "").strip()
    desc = str(meta.get("description") or "").strip()
    hashtags_raw = meta.get("hashtags") or re.findall(r"#[A-Za-z0-9_]+", desc)
    hashtags_str = " ".join(str(h).strip() for h in hashtags_raw if str(h).strip())
    pinned = str(meta.get("pinned_comment") or "").strip()

    # Single-line-safe collapse of newlines inside DESCRIPTION so line delimiters never break
    desc_clean = re.sub(r"\s*\n+\s*", " ", desc).strip()
    return "\n".join([
        f"TITLE: {title}",
        f"DESCRIPTION: {desc_clean}",
        f"HASHTAGS: {hashtags_str}",
        f"PINNED_COMMENT: {pinned}",
        f"VIDEO_URL: {str(video_url or '').strip()}",
    ])


def prepare_upload_bundle(
    video_path: Optional[Path] = None,
    metadata_path: Optional[Path] = None,
    title: str = "",
    description: str = "",
    tags: Optional[List[str]] = None,
    category_id: str = "27",
    privacy_status: str = "public",
    pinned_comment: str = "",
) -> Dict[str, Any]:
    """Builds complete dry-run/upload payload from release_metadata.json + CLI overrides."""
    meta: Dict[str, Any] = load_metadata_for_upload(metadata_path) if metadata_path else {}
    resolved_title = str(title or meta.get("title") or meta.get("clean_title") or "").strip()
    resolved_desc = str(description or meta.get("description") or "").strip()
    resolved_tags = tags if tags is not None else meta.get("tags")
    resolved_cat = str(category_id or meta.get("category_id") or "27")
    resolved_pinned = str(pinned_comment or meta.get("pinned_comment") or "").strip()

    upload_body = build_upload_payload(
        title=resolved_title,
        description=resolved_desc,
        tags=resolved_tags,
        category_id=resolved_cat,
        privacy_status=privacy_status,
    )
    comment_body = build_comment_payload("PENDING_VIDEO_ID", resolved_pinned) if resolved_pinned else None
    return {
        "video_path": str(video_path) if video_path else "",
        "upload_body": upload_body,
        "comment_body": comment_body,
        "pinned_comment": resolved_pinned,
        "hashtags": meta.get("hashtags", []),
        "slot_id": str(meta.get("slot_id") or ""),
        "style": str(meta.get("style") or ""),
        "topic": str(meta.get("topic") or ""),
        "publish_window": str(meta.get("publish_window") or ""),
    }


def upload_short(
    video_path,
    title,
    description,
    tags=None,
    category_id="27",
    privacy_status="public",
    run_id: Optional[str] = None,
    pinned_comment: str = "",
    slot_id: str = "",
    style: str = "",
    topic: str = "",
    publish_window: str = "",
    dry_run: bool = False,
) -> Tuple[str, str]:
    """Uploads MP4 video to YouTube with Gate 5 idempotency, pinned comment & state tracking.

    Returns:
        (video_id, short_url)
    """
    body = build_upload_payload(
        title=title,
        description=description,
        tags=tags,
        category_id=category_id,
        privacy_status=privacy_status,
    )

    if dry_run:
        preview = {
            "dry_run": True,
            "video_path": str(video_path),
            "upload_body": body,
            "comment_body": build_comment_payload("DRY_RUN_VIDEO_ID", pinned_comment) if pinned_comment else None,
        }
        print(json.dumps(preview, indent=2, ensure_ascii=False))
        return "DRY_RUN", "https://www.youtube.com/shorts/DRY_RUN"

    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    # Gate 5: Pre-Upload Idempotency Verification
    state_mgr = get_state_manager()
    video_hash = compute_file_sha256(video_path)

    existing_record = state_mgr.is_video_hash_published(video_hash)
    if existing_record:
        vid_id = existing_record.get("youtube_id", "")
        short_url = existing_record.get("short_url", f"https://www.youtube.com/shorts/{vid_id}")
        print(f"[Gate 5 Idempotency] Video file SHA-256 ({video_hash[:12]}) already published!")
        print(f"[Gate 5 Idempotency] Reusing confirmed YouTube publication: {short_url}")
        return vid_id, short_url

    if run_id and state_mgr.is_run_published(run_id):
        existing_record = state_mgr.publications["records"].get(str(run_id), {})
        vid_id = existing_record.get("youtube_id", "")
        short_url = existing_record.get("short_url", f"https://www.youtube.com/shorts/{vid_id}")
        print(f"[Gate 5 Idempotency] Run ID ({run_id}) already has a confirmed upload record!")
        print(f"[Gate 5 Idempotency] Skipping duplicate API upload: {short_url}")
        return vid_id, short_url

    print(f"Preparing upload for: {video_path.name}")
    print(f"Title: {body['snippet']['title']}")
    print(f"File size: {video_path.stat().st_size / (1024*1024):.2f} MB")
    print(f"SHA-256: {video_hash[:16]}...")

    youtube = get_authenticated_service()

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=1024 * 1024 * 5,  # 5MB chunks
        resumable=True,
    )

    request = youtube.videos().insert(
        part=",".join(body.keys()),
        body=body,
        media_body=media,
    )

    response = None
    retry_count = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                print(f"Upload progress: {int(status.progress() * 100)}%")
        except HttpError as e:
            if hasattr(e, "resp") and e.resp.status in [500, 502, 503, 504] and retry_count < 5:
                retry_count += 1
                wait_time = 2 ** retry_count
                print(f"Transient HTTP {e.resp.status}. Retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                raise

    video_id = response["id"]
    short_url = f"https://www.youtube.com/shorts/{video_id}"
    published_at = datetime.now(timezone.utc).isoformat()
    print("\nUpload Successful!")
    print(f"Video ID: {video_id}")
    print(f"Shorts URL: {short_url}")

    if pinned_comment:
        post_top_level_comment(youtube, video_id, pinned_comment)

    state_mgr.record_published_video(
        youtube_video_id=video_id,
        published_at=published_at,
        title=body["snippet"]["title"],
        topic=topic,
        slot_id=slot_id,
        style=style,
        short_url=short_url,
        run_id=str(run_id or ""),
        publish_window=publish_window,
    )

    return video_id, short_url


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upload YouTube Short using OAuth2 and release_metadata.json")
    parser.add_argument("video", nargs="?", default="", help="Path to MP4 file")
    parser.add_argument("--metadata", default="", help="Path to release_metadata.json")
    parser.add_argument("--title", default="", help="Video title override")
    parser.add_argument("--desc", default="", help="Video description override")
    parser.add_argument("--tags", default="", help="Comma-separated tags override")
    parser.add_argument("--category", default="", help="Category ID override (27=Education, 28=Science & Tech)")
    parser.add_argument("--pinned-comment", default="", help="Top-level engagement comment override")
    parser.add_argument("--privacy", default="public", choices=["public", "unlisted", "private"])
    parser.add_argument("--run-id", default=None, help="Execution run ID for idempotency")
    parser.add_argument("--dry-run", action="store_true", help="Print upload & comment JSON payloads without uploading")
    parser.add_argument("--format-release-notes", default="", help="Video CDN URL for formatting Zapier GitHub Release notes")

    args = parser.parse_args()

    if args.format_release_notes:
        notes = format_zapier_release_notes(
            Path(args.metadata) if args.metadata else None,
            args.format_release_notes,
        )
        print(notes)
        sys.exit(0)

    tags_override = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else None
    meta_path = Path(args.metadata) if args.metadata else None
    bundle = prepare_upload_bundle(
        video_path=Path(args.video) if args.video else None,
        metadata_path=meta_path,
        title=args.title,
        description=args.desc,
        tags=tags_override,
        category_id=args.category,
        privacy_status=args.privacy,
        pinned_comment=args.pinned_comment,
    )

    if not args.dry_run and not args.video:
        parser.error("Positional `video` MP4 path is required unless --dry-run or --format-release-notes is used.")

    snippet = bundle["upload_body"]["snippet"]
    upload_short(
        video_path=args.video or "dry_run_preview.mp4",
        title=snippet["title"],
        description=snippet["description"],
        tags=snippet["tags"],
        category_id=snippet["categoryId"],
        privacy_status=args.privacy,
        run_id=args.run_id,
        pinned_comment=bundle["pinned_comment"],
        slot_id=bundle["slot_id"],
        style=bundle["style"],
        topic=bundle["topic"],
        publish_window=bundle["publish_window"],
        dry_run=args.dry_run,
    )
