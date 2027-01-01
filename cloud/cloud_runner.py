#!/usr/bin/env python3
"""Master Autonomous Cloud Runner for GitHub Actions.
Supports 3-Times-Daily Scheduled Slots (Optimized for Zapier Free Plan):
  Slot 1 (12:10 PM PKT / 07:10 UTC): Space, Cosmic & Flag Curiosities
  Slot 2 (06:10 PM PKT / 13:10 UTC): Mind-Blowing Science & Physics
  Slot 3 (10:10 PM PKT / 17:10 UTC): Survival Scenarios & Dark History

Enforces 5-Layer Defense-in-Depth Content Uniqueness Gate System:
  Gate 1: Semantic Topic Uniqueness & Reservation (Pre-Script)
  Gate 2: Script Narration Fingerprinting & 3-Gram Overlap (Pre-Voice)
  Gate 3: Visual & Composition Planning Diversity (Pre-Render)
  Gate 4: Perceptual Video Quality & 10-Frame dHash Auditor (Post-Render)
  Gate 5: Application-Level Publication Idempotency (Pre-Upload)
"""
from __future__ import annotations

import os
import re
import sys
import json
import time
import shutil
import argparse
import urllib.request
import urllib.error
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple, Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from googleapiclient.errors import HttpError
except ImportError:
    HttpError = Exception

from cloud.state_manager import StateManager, get_state_manager
from cloud.topic_guard import TopicGuard, extract_content_tokens, load_concept_blacklist
from cloud.script_guard import ScriptGuard
from cloud.asset_guard import AssetGuard, compute_asset_seed
from cloud.audio_master import normalize_to_lufs_ffmpeg
from cloud.preflight_qa import (
    DANGLING_END_WORDS,
    DIRECTIONAL_ANTONYM_PAIRS,
    PILL_DANGLING_WORDS,
    PILL_LEADING_VERBS,
    OFF_SLOT_HASHTAGS,
    check_title_claim_polarity,
    verify_whisper_alignment,
    verify_audio_mix,
    verify_duration_bounds,
    verify_script_integrity,
    verify_metadata_integrity,
    verify_template_leakage,
    run_chrome_smoke_check,
)
from cloud.style_router import scaffold_styled_project
from cloud.visual_engine_2d import scaffold_2d_project, evaluate_visual_uniqueness, build_music_config
from cloud.kit_library import format_gemini_kit_prompt
from cloud.video_composer import compose_short_with_moviepy
from cloud.duplicate_detector import VideoQualityAuditor, compute_file_sha256
from cloud.analytics_sync import format_performance_prompt_guidance
from cloud.topic_queue import (
    next_candidate as next_queued_topic,
    mark_consumed as mark_queue_consumed,
    mark_skipped as mark_queue_skipped,
    queue_runway as compute_queue_runway,
)

PUBLISHED_FILE = ROOT / '_published.md'
SKILL_DIR = ROOT / 'faceless-shorts'
PROJECTS_DIR = ROOT / 'projects'
SLOTS_FILE = ROOT / 'config' / 'slots.json'


DAY_OF_WEEK_SLOT_MAP: Dict[int, str] = {
    0: "1",  # Monday    15:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
    1: "2",  # Tuesday   15:00 UTC -> Slot 2: Counterintuitive Survival Physics
    2: "1",  # Wednesday 15:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
    3: "2",  # Thursday  15:00 UTC -> Slot 2: Counterintuitive Survival Physics
    4: "1",  # Friday    15:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
    5: "1",  # Saturday  15:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
    6: "3",  # Sunday    15:00 UTC -> Slot 3: Everyday Sensory & Physics Paradoxes
}

DAY_OF_WEEK_SLOT_MAP_03UTC: Dict[int, str] = {
    0: "2",  # Monday    03:00 UTC -> Slot 2: Counterintuitive Survival Physics
    1: "1",  # Tuesday   03:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
    2: "3",  # Wednesday 03:00 UTC -> Slot 3: Everyday Sensory & Physics Paradoxes
    3: "1",  # Thursday  03:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
    4: "2",  # Friday    03:00 UTC -> Slot 2: Counterintuitive Survival Physics
    5: "1",  # Saturday  03:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
    6: "1",  # Sunday    03:00 UTC -> Slot 1: Human Body Mechanics & Everyday Myths
}

WEEKDAY_ABBR = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def load_slots_payload() -> dict:
    if not SLOTS_FILE.exists():
        raise FileNotFoundError(f"Missing config file: {SLOTS_FILE}")
    return json.loads(SLOTS_FILE.read_text(encoding='utf-8'))


def load_slots_config():
    return load_slots_payload()['slots']


def detect_publish_window(
    schedule_cron: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> str:
    """Identifies the spaced daily window ('03_utc' vs '15_utc') from cron or UTC clock."""
    sched = (schedule_cron if schedule_cron is not None else os.environ.get("GITHUB_SCHEDULE", "")).strip()
    if sched == "0 3 * * *":
        return "03_utc"
    if sched == "0 15 * * *":
        return "15_utc"
    dt = now_utc or datetime.now(timezone.utc)
    return "03_utc" if dt.hour < 9 else "15_utc"


def detect_current_slot(
    slots_cfg: dict,
    schedule_cron: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> str:
    """Routes `--slot auto` across 14 spaced weekly slots (8/4/2 complementary 60/25/15 split).

    15:00 UTC: Mon=1, Tue=2, Wed=1, Thu=2, Fri=1, Sat=1, Sun=3 (4 / 2 / 1)
    03:00 UTC: Mon=2, Tue=1, Wed=3, Thu=1, Fri=2, Sat=1, Sun=1 (4 / 2 / 1)
    Combined weekly distribution: 8x Slot 1 (57.1%), 4x Slot 2 (28.6%), 2x Slot 3 (14.3%).
    """
    dt = now_utc or datetime.now(timezone.utc)
    window = detect_publish_window(schedule_cron=schedule_cron, now_utc=dt)
    weekday_idx = dt.weekday()
    weekday_tag = WEEKDAY_ABBR[weekday_idx]

    day_field = "days_of_week_03utc" if window == "03_utc" else "days_of_week"
    fallback_map = DAY_OF_WEEK_SLOT_MAP_03UTC if window == "03_utc" else DAY_OF_WEEK_SLOT_MAP

    for slot_id, info in slots_cfg.items():
        days = [str(d).strip().lower() for d in info.get(day_field, [])]
        if weekday_tag in days:
            return str(slot_id)

    mapped = fallback_map.get(weekday_idx, "1")
    return mapped if mapped in slots_cfg else next(iter(slots_cfg.keys()), "1")


def get_published_topics(
    published_file: Optional[Path] = None,
    state_mgr: Optional[StateManager] = None
) -> set:
    state_mgr = state_mgr or get_state_manager()
    pub_file = Path(published_file) if published_file else getattr(state_mgr, "published_file", PUBLISHED_FILE)
    topics = set()
    for item in state_mgr.get_all_published_and_reserved_topics():
        t = item.get("topic", "").lower().strip()
        if t:
            topics.add(t)
        title = item.get("title", "").lower().strip()
        if title:
            topics.add(title)
    if pub_file.exists():
        text = pub_file.read_text(encoding='utf-8')
        for line in text.splitlines():
            line = line.strip()
            if line.startswith('|') and not line.startswith('| Date') and not line.startswith('|---'):
                parts = [p.strip() for p in line.split('|')]
                if len(parts) >= 3 and parts[2]:
                    topics.add(parts[2].lower())
                if len(parts) >= 5 and parts[4]:
                    topics.add(parts[4].lower())
    return topics


def _recent_published_list(
    published_topics: set,
    state_mgr: Optional[StateManager] = None,
    limit: Optional[int] = None,
) -> List[str]:
    """Returns published/reserved topics ordered newest-first (entire history by default)."""
    ordered: List[str] = []
    seen = set()
    if state_mgr is not None:
        records = sorted(
            state_mgr.get_all_historical_concept_records(),
            key=lambda r: str(r.get("published_at") or r.get("reserved_at") or r.get("updated_at") or ""),
            reverse=True,
        )
        for r in records:
            t = str(r.get("topic", "")).strip()
            ck = str(r.get("concept_key", "")).strip()
            label = f"{t} [{ck}]" if ck else t
            if t and t.lower() not in seen:
                seen.add(t.lower())
                ordered.append(label)
    for t in sorted(published_topics):
        if t and t.lower() not in seen:
            seen.add(t.lower())
            ordered.append(t)
    return ordered[:limit] if limit is not None else ordered


def run_pre_render_qa_gates(
    proj_dir: Path,
    script_data: Dict[str, Any],
    metadata_candidate: Dict[str, Any],
    slot_info: Dict[str, Any],
    cover_out: Optional[Path] = None,
    allow_fallback: bool = True,
    min_hook_luma: float = 18.0,
    core_claim: str = "",
) -> Dict[str, Any]:
    """Runs all Gate 3C fail-fast checks before Stage 4 Chrome video rendering begins."""
    ok_al, al_msg, al_meta = verify_whisper_alignment(proj_dir, allow_fallback=allow_fallback)
    if not ok_al:
        raise RuntimeError(f"Gate 3C Whisper Alignment Rejected: {al_msg}")

    mix_wav = Path(proj_dir) / 'data' / 'mix.wav'
    ok_au, au_msg, au_meta = verify_audio_mix(mix_wav, expected_duration=al_meta.get('duration_sec'))
    if not ok_au:
        raise RuntimeError(f"Gate 3C Audio Mix Rejected: {au_msg}")

    ok_dur, dur_msg, dur_meta = verify_duration_bounds(mix_wav=mix_wav, duration_sec=au_meta.get('duration_sec'))
    if not ok_dur:
        raise RuntimeError(f"Gate 3C Duration Bounds Rejected: {dur_msg}")

    ok_sc, sc_msg, sc_meta = verify_script_integrity(script_data, slot_info=slot_info)
    if not ok_sc:
        raise RuntimeError(f"Gate 3C Script Integrity Rejected: {sc_msg}")

    ok_md, md_msg, md_meta = verify_metadata_integrity(
        metadata=metadata_candidate,
        slot_info=slot_info,
        core_claim=core_claim,
    )
    if not ok_md:
        raise RuntimeError(f"Gate 3C Metadata Integrity Rejected: {md_msg}")

    ok_lk, lk_msg, lk_meta = verify_template_leakage(proj_dir=proj_dir, script_data=script_data)
    if not ok_lk:
        raise RuntimeError(f"Gate 3C Template Leakage Rejected: {lk_msg}")

    ok_ch, ch_msg, ch_meta = run_chrome_smoke_check(
        proj_dir,
        cover_out=cover_out,
        min_hook_luma=min_hook_luma,
        audio_duration=au_meta.get('duration_sec'),
    )
    if not ok_ch:
        raise RuntimeError(f"Gate 3C Chrome 5-Keyframe Smoke Check Rejected: {ch_msg}")

    print(f"[Gate 3C PASSED] {al_msg} | {au_msg} | {dur_msg} | {sc_msg} | {md_msg} | {lk_msg} | {ch_msg}")
    return {
        "alignment": al_meta,
        "audio": au_meta,
        "duration": dur_meta,
        "script": sc_meta,
        "metadata": md_meta,
        "leakage": lk_meta,
        "chrome": ch_meta,
    }


def _generate_caps_chunks(text: str, focus_word: str = "") -> str:
    """Splits a narration sentence into 1-3 word caption chunks with one *focus word."""
    words = [w for w in str(text or "").strip().split() if w]
    if not words:
        return ""
    focus_idx = -1
    if focus_word:
        fw_low = re.sub(r'[^\w]', '', focus_word.lower())
        for idx, w in enumerate(words):
            if fw_low and fw_low in re.sub(r'[^\w]', '', w.lower()):
                focus_idx = idx
                break
    if focus_idx < 0:
        # Pick longest informative word
        best_len = -1
        for idx, w in enumerate(words):
            clean_w = re.sub(r'[^\w]', '', w)
            if len(clean_w) > best_len:
                best_len = len(clean_w)
                focus_idx = idx

    chunks = []
    for start in range(0, len(words), 3):
        grp = []
        for offset, w in enumerate(words[start:start + 3]):
            abs_i = start + offset
            if abs_i == focus_idx and not w.startswith("*"):
                grp.append(f"*{w}")
            else:
                grp.append(w)
        chunks.append(" ".join(grp))
    return " | ".join(chunks)


def normalize_script_payload(candidate: Dict[str, Any]) -> Dict[str, Any]:
    """Normalizes beat-based Gemini output or legacy fallback dicts into unified lines + metadata."""
    out = dict(candidate)
    core_claim = str(out.get("core_claim") or out.get("core_phenomenon") or "").strip()
    if core_claim:
        out["core_claim"] = core_claim
        out["core_phenomenon"] = core_claim

    if isinstance(out.get("beats"), list) and out["beats"]:
        lines: List[Dict[str, Any]] = []
        for idx, beat in enumerate(out["beats"]):
            if not isinstance(beat, dict):
                continue
            narration = sanitize_text_for_tts(str(beat.get("narration") or beat.get("text") or "").strip())
            pill_label = str(beat.get("pill_label") or beat.get("pill") or "").strip()
            visual_action = str(beat.get("visual_action") or "").strip()
            scene_type = str(beat.get("scene_type") or "").strip()
            focus_word = str(beat.get("focus_word") or "").strip()
            if not focus_word and narration:
                content_toks = [re.sub(r'[^\w]', '', w) for w in narration.split() if len(re.sub(r'[^\w]', '', w)) >= 4]
                focus_word = content_toks[-1] if content_toks else ""
            caps = str(beat.get("caps") or "").strip() or _generate_caps_chunks(narration, focus_word)
            vis_obj: Dict[str, Any] = {"pill": pill_label, "focus_word": focus_word}
            if visual_action:
                vis_obj["visual_action"] = visual_action
            if scene_type:
                vis_obj["scene_type"] = scene_type
            raw_asset_ids = beat.get("asset_ids")
            if isinstance(raw_asset_ids, list) and raw_asset_ids:
                vis_obj["asset_ids"] = [str(aid).strip() for aid in raw_asset_ids if str(aid).strip()]
            if beat.get("host_pose"):
                vis_obj["host_pose"] = str(beat["host_pose"]).strip()
            if beat.get("expression"):
                vis_obj["expression"] = str(beat["expression"]).strip()
            if beat.get("sfx_cue"):
                vis_obj["sfx_cue"] = str(beat["sfx_cue"]).strip()
            if isinstance(beat.get("card_data"), dict):
                vis_obj["card_data"] = dict(beat["card_data"])
            elif idx == len(out["beats"]) - 1 and core_claim:
                summary_words = " ".join(core_claim.split()[:4]).upper().rstrip(".,!?")
                vis_obj["card_data"] = {"takeaway": summary_words}

            line_entry: Dict[str, Any] = {
                "text": narration,
                "caps": caps,
                "visual": vis_obj,
            }
            if "gap" in beat:
                line_entry["gap"] = beat["gap"]
            lines.append(line_entry)
        out["lines"] = lines
    elif isinstance(out.get("lines"), list):
        norm_lines = []
        for ln in out["lines"]:
            if not isinstance(ln, dict):
                continue
            ln_copy = dict(ln)
            ln_copy["text"] = sanitize_text_for_tts(str(ln_copy.get("text", "")))
            if not ln_copy.get("caps"):
                fw = ln_copy.get("visual", {}).get("focus_word", "") if isinstance(ln_copy.get("visual"), dict) else ""
                ln_copy["caps"] = _generate_caps_chunks(ln_copy["text"], fw)
            norm_lines.append(ln_copy)
        out["lines"] = norm_lines

    out.setdefault("ending_type", "payoff_punchline")
    return out


def validate_pill_label(label: str) -> Tuple[bool, str]:
    """Validates that a pill_label is 2-4 natural English words (<= 24 chars), never garbled fragments."""
    raw = str(label or "").strip()
    if not raw:
        return False, "Empty pill_label."
    if len(raw) > 24:
        return False, f"pill_label '{raw}' exceeds 24 chars ({len(raw)})."
    if re.search(r'[{}[\]<>|_=\\]', raw):
        return False, f"pill_label '{raw}' contains invalid markup symbols."

    words = [w for w in raw.split() if w]
    if len(words) < 2 or len(words) > 4:
        return False, f"pill_label '{raw}' must be 2-4 words (got {len(words)})."

    cleaned = [re.sub(r'[^a-z0-9]', '', w.lower()) for w in words]
    if any(not cw for cw in cleaned):
        return False, f"pill_label '{raw}' contains non-alphanumeric fragment."
    if cleaned[0] in PILL_DANGLING_WORDS or cleaned[-1] in PILL_DANGLING_WORDS:
        return False, f"pill_label '{raw}' has dangling connector word."
    if cleaned[0] in PILL_LEADING_VERBS:
        return False, f"pill_label '{raw}' is a garbled verb-first fragment."
    for idx in range(len(cleaned) - 1):
        if cleaned[idx] == cleaned[idx + 1]:
            return False, f"pill_label '{raw}' repeats consecutive word '{cleaned[idx]}'."

    # Catch stacked conflicting/redundant thermal fragments (e.g. "FREEZE FASTER COLD")
    stacked_mods = {"freeze", "frozen", "cold", "icy", "hot", "warm", "boil", "faster", "slower", "quicker"}
    if len(cleaned) >= 3 and all(w in stacked_mods for w in cleaned):
        return False, f"pill_label '{raw}' is a garbled modifier stack without a noun."
    if {"freeze", "cold"}.issubset(set(cleaned)) and len(cleaned) <= 3 and "faster" in cleaned:
        return False, f"pill_label '{raw}' is a garbled keyword fragment."

    return True, "OK"


def validate_generated_script(
    candidate: Dict[str, Any],
    slot_info: Optional[Dict[str, Any]] = None,
    strict_beat_schema: bool = True,
) -> Tuple[bool, str]:
    """Programmatic post-generation QA gate for title, word count, endings, polarity, pills, and SEO."""
    if not isinstance(candidate, dict):
        return False, "Candidate payload is not a JSON object."

    norm = normalize_script_payload(candidate)
    title = str(norm.get("title") or "").strip()
    clean_title = re.sub(r'#shorts', '', title, flags=re.IGNORECASE).strip()
    if not title or not clean_title:
        return False, "Missing video title."
    if "#shorts" in title.lower():
        return False, f"Title '{title}' must not stuff '#shorts' into the title."
    if len(title) > 52:
        return False, f"Title '{title}' exceeds 52 chars ({len(title)})."

    core_claim = str(norm.get("core_claim") or "").strip()
    if len(core_claim) < 10:
        return False, "Missing or too-short core_claim."

    ending_type = str(norm.get("ending_type") or "").strip()
    if ending_type not in ("payoff_punchline", "verified_loop"):
        return False, f"Invalid ending_type '{ending_type}'; must be 'payoff_punchline' or 'verified_loop'."

    # Directional / polarity consistency check between title and core_claim
    pol_ok, pol_reason = check_title_claim_polarity(title, core_claim)
    if not pol_ok:
        return False, pol_reason

    beats = norm.get("beats") if isinstance(norm.get("beats"), list) else None
    lines = norm.get("lines") if isinstance(norm.get("lines"), list) else []
    if strict_beat_schema:
        if not beats or not (4 <= len(beats) <= 6):
            cnt = len(beats) if beats else 0
            return False, f"Expected 4-6 beats in Gemini schema (got {cnt})."
    elif not (4 <= len(lines) <= 7):
        return False, f"Expected 4-7 lines (got {len(lines)})."

    # Word count check (60..88 words)
    all_texts = [str(ln.get("text") or "").strip() for ln in lines if str(ln.get("text") or "").strip()]
    if not all_texts:
        return False, "Script contains no spoken narration lines."
    words = " ".join(all_texts).split()
    word_count = len(words)
    if word_count < 60 or word_count > 88:
        return False, f"Narration word count {word_count} out of 60-88 word target range."

    # Final line completeness & anti-dangling check
    last_line = all_texts[-1].rstrip('"\') ')
    if last_line.endswith("..") or "..." in last_line:
        return False, f"Dangling ellipsis cutoff in final line: '{all_texts[-1]}'."
    if not re.search(r'[.!?]$', last_line):
        return False, f"Final line missing terminal punctuation (. ! ?): '{all_texts[-1]}'."
    final_word = re.sub(r'[^a-zA-Z]', '', last_line.split()[-1]).lower()
    if final_word in DANGLING_END_WORDS:
        return False, f"Final line ends on dangling connector '{final_word}': '{all_texts[-1]}'."

    # Validate every pill_label
    if beats:
        for idx, b in enumerate(beats):
            pill = str(b.get("pill_label") or b.get("pill") or "").strip()
            p_ok, p_reason = validate_pill_label(pill)
            if not p_ok:
                return False, f"Beat {idx + 1} invalid pill_label: {p_reason}"
    else:
        for idx, ln in enumerate(lines):
            vis = ln.get("visual") if isinstance(ln.get("visual"), dict) else {}
            pill = str(vis.get("pill") or "").strip()
            if pill:
                p_ok, p_reason = validate_pill_label(pill)
                if not p_ok:
                    return False, f"Line {idx + 1} invalid visual.pill: {p_reason}"

    # Description & pinned comment validation
    desc = str(norm.get("description") or "").strip()
    if strict_beat_schema or desc:
        if not desc:
            return False, "Missing description."
        if "watch full explainer" in desc.lower():
            return False, "Description contains forbidden boilerplate 'Watch full explainer videos!'."
        found_tags = [ht.lower() for ht in re.findall(r'#[A-Za-z0-9_]+', desc)]
        slot_name_l = str((slot_info or {}).get("name", "")).lower()
        if "space" not in slot_name_l and "cosmic" not in slot_name_l:
            bad_tags = [ht for ht in found_tags if ht in OFF_SLOT_HASHTAGS]
            if bad_tags:
                return False, f"Description contains off-slot space hashtags: {bad_tags}."
        if len(found_tags) < 3 or len(found_tags) > 4:
            return False, f"Description must contain 3-4 topic-accurate hashtags (got {len(found_tags)})."
        prose_only = re.sub(r'#[A-Za-z0-9_]+', '', desc).strip()
        if len(prose_only) < 20:
            return False, "Description prose is too short."

    pinned = str(norm.get("pinned_comment") or "").strip()
    if strict_beat_schema or pinned:
        if len(pinned) < 10 or not pinned.endswith("?"):
            return False, f"pinned_comment must be a specific engagement question ending in '?' (got '{pinned}')."

    return True, f"Script validated ({word_count} words, {len(lines)} beats, ending={ending_type})."


def build_script_json_data(
    item: Dict[str, Any],
    manifest: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Builds high-energy script.json payload (am_michael, 1.10x, tight dead-air pacing)."""
    final_music_cfg = (manifest or {}).get("music_config", {"mode": "bed", "bpm": 88, "root_hz": 220.0, "music_seed": 17})
    loop_lines = [dict(l) for l in item.get("lines", [])]
    if loop_lines:
        loop_lines[-1]["gap"] = min(float(loop_lines[-1].get("gap", 0.0)), 0.06)

    return {
        "title": item.get("title", ""),
        "voice": "am_michael",
        "speed": float(os.environ.get("VOICE_SPEED", "1.10")),
        "lead": float(os.environ.get("SCRIPT_LEAD", "0.04")),
        "outro": float(os.environ.get("SCRIPT_OUTRO", "0.12")),
        "gap": float(os.environ.get("SCRIPT_GAP", "0.06")),
        "ending_type": item.get("ending_type", "payoff_punchline"),
        "music": final_music_cfg.get("mode", "bed"),
        "music_config": final_music_cfg,
        "sources": item.get("sources", ["Peer-Reviewed Physiology & Physics Literature"]),
        "lines": loop_lines,
    }


def _slot_default_hashtags(slot_info: dict, topic: str) -> List[str]:
    """Selects 3-4 strictly slot-accurate hashtags (never off-slot #space on body/survival/sensory)."""
    slot_id = str(slot_info.get("slot_id", ""))
    slot_name_l = str(slot_info.get("name", "")).lower()
    if slot_id == "1" or "body" in slot_name_l:
        base = ["#humanbody", "#anatomy", "#sciencefacts"]
    elif slot_id == "2" or "survival" in slot_name_l:
        base = ["#survival", "#physics", "#safetyfacts"]
    elif slot_id == "3" or "paradox" in slot_name_l or "sensory" in slot_name_l:
        base = ["#physics", "#scienceexperiment", "#everydayscience"]
    else:
        base = ["#science", "#facts", "#shorts"]

    topic_tokens = [tok.lower() for tok in sorted(extract_content_tokens(topic)) if len(tok) >= 4]
    for tok in topic_tokens:
        ht = f"#{tok}"
        if ht not in base and ht not in OFF_SLOT_HASHTAGS:
            base.append(ht)
            break
    return base[:4]


def build_release_metadata(
    title: str,
    topic: str,
    lines: List[Dict],
    slot_info: dict,
    tags: List[str],
    sources: List[str],
    category_id: str,
    theme_name: str,
    style: str,
    palette_id: str,
    duration_sec: Optional[float] = None,
    lufs: Optional[float] = None,
    pinned_comment: str = "",
    mirror_url: str = "",
    cover_file: str = "cover.jpg",
    description: str = "",
    core_claim: str = "",
    ending_type: str = "payoff_punchline",
    publish_window: str = "",
) -> Dict[str, Any]:
    """Builds rich SEO metadata payload for direct YouTube upload and Zapier GitHub Releases."""
    clean_title = re.sub(r'#shorts', '', title, flags=re.IGNORECASE).strip()
    hook_line = str(lines[0].get("text", topic)).strip() if lines else topic
    key_beat = str(core_claim or (lines[min(2, len(lines) - 1)].get("text", "") if lines else "")).strip()
    topic_tokens = [tok.lower() for tok in sorted(extract_content_tokens(topic))[:4]]
    slot_hashtags = _slot_default_hashtags(slot_info, topic)

    raw_desc = str(description or "").strip()
    if raw_desc:
        # Sanitize any accidental off-slot tags or boilerplate
        cleaned_desc = re.sub(r'watch full explainer videos!?', '', raw_desc, flags=re.IGNORECASE).strip()
        slot_name_l = str(slot_info.get("name", "")).lower()
        if "space" not in slot_name_l and "cosmic" not in slot_name_l:
            for bad_ht in OFF_SLOT_HASHTAGS:
                cleaned_desc = re.sub(re.escape(bad_ht) + r'\b', '', cleaned_desc, flags=re.IGNORECASE)
        cleaned_desc = re.sub(r'\s{2,}', ' ', cleaned_desc).strip()
        found_hashtags = re.findall(r'#[A-Za-z0-9_]+', cleaned_desc)
        if len(found_hashtags) < 3:
            needed = [ht for ht in slot_hashtags if ht.lower() not in [f.lower() for f in found_hashtags]]
            cleaned_desc = f"{cleaned_desc} {' '.join(needed[:max(0, 3 - len(found_hashtags))])}".strip()
        elif len(found_hashtags) > 4:
            # Keep first 4 hashtags
            prose = re.sub(r'#[A-Za-z0-9_]+', '', cleaned_desc).strip()
            cleaned_desc = f"{prose} {' '.join(found_hashtags[:4])}".strip()
        hashtags = re.findall(r'#[A-Za-z0-9_]+', cleaned_desc)[:4]
        final_description = cleaned_desc
    else:
        hashtags = slot_hashtags[:4]
        desc_parts = [hook_line]
        if key_beat and key_beat != hook_line:
            desc_parts.append(key_beat)
        if sources:
            desc_parts.append("Sources: " + " | ".join(str(s) for s in sources[:3]))
        if "#shorts" not in [h.lower() for h in hashtags]:
            hashtags = (["#shorts"] + hashtags)[:4]
        desc_parts.append(" ".join(hashtags))
        final_description = "\n\n".join(desc_parts)

    merged_tags = list(dict.fromkeys(
        [str(t).strip().lstrip("#") for t in (tags or []) if str(t).strip()]
        + [h.lstrip("#").lower() for h in hashtags]
        + [tok for tok in topic_tokens]
    ))[:12]

    default_comment = pinned_comment.strip() or f"Did you already believe the myth about {clean_title.lower().rstrip('?.!')}?"

    return {
        "title": clean_title,
        "clean_title": clean_title,
        "core_claim": core_claim,
        "ending_type": ending_type,
        "description": final_description,
        "tags": merged_tags,
        "hashtags": hashtags,
        "category_id": str(category_id),
        "pinned_comment": default_comment,
        "sources": list(sources or []),
        "topic": topic,
        "genre": slot_info.get("name", ""),
        "theme": theme_name,
        "style": style,
        "palette_id": palette_id,
        "duration_sec": duration_sec,
        "lufs": lufs,
        "cover_file": cover_file,
        "mirror_url": mirror_url,
        "publish_window": publish_window,
    }


def compute_curriculum_runway(slots_cfg: dict, published_topics: set) -> Dict[str, int]:
    """Counts remaining unused fallback topics per slot for proactive GitHub Step Summary alerts."""
    runway: Dict[str, int] = {}
    for sid, info in slots_cfg.items():
        rem = 0
        for fb in info.get("fallbacks", []):
            if fb["topic"].lower() not in published_topics and fb["title"].lower() not in published_topics:
                rem += 1
        runway[str(sid)] = rem
    return runway


_SUBDOMAIN_LENSES: Dict[str, List[str]] = {
    "1": [
        "ocular & visual perception quirks (pupil dilation, tear ducts, afterimages, blind spots)",
        "auditory, inner-ear & balance mechanics (eustachian tubes, vertigo, bone conduction)",
        "digestive, swallowing & gut-brain reflexes (peristalsis, hiccups, brain freeze)",
        "musculoskeletal, tendon & joint biomechanics (cramps, grip reflexes, shivering)",
        "thermoregulation, sweat & circulatory pressure shifts (vasoconstriction, blushing, goosebumps)",
        "respiratory, vocal & airway reflexes (yawning, sneezing, vocal cord pitch)",
        "sleep-wake transitions & autonomic nervous system glitches (hypnic jerks, REM paralysis)",
        "skin, touch receptors & peripheral nerve illusions (phantom itch, thermal adaptation)",
    ],
    "2": [
        "urban & vehicle emergency physics (seatbelt lockups, glass tension, submerged doors)",
        "wilderness terrain, mud, snow & avalanche mechanics (load distribution, snowpack shear)",
        "fire, smoke, heat transfer & flashover behavior (thermal layers, oxygen starvation)",
        "water, buoyancy, currents & cold-immersion survival (river hydraulics, undertows, breath-hold)",
        "structural collapse, falls & impact deceleration physics (crumple zones, landing posture)",
        "electrical, storm & atmospheric hazards (step potential, pressure drops, static discharge)",
        "wildlife encounter & acoustic/visual deterrent mechanics (predator depth perception, scent)",
        "desert, dehydration & extreme-heat survival paradoxes (sweat evaporation, shade radiation)",
    ],
    "3": [
        "kitchen & phase-change thermodynamics (superheating, nucleation sites, evaporative cooling)",
        "household fluid dynamics & surface tension (siphons, Marangoni flow, laminar jets)",
        "optics, mirrors, shadows & color perception illusions (refraction, polarization, Rayleigh scatter)",
        "acoustics, resonance & everyday sound paradoxes (Doppler shifts, Helmholtz cavities, standing waves)",
        "friction, static electricity & everyday mechanics (triboelectric charge, gyroscopic torque)",
        "materials, polymers & non-Newtonian household physics (shear thickening, thermal expansion)",
        "time perception, proprioception & sensory adaptation tricks (chronostasis, thermal grill)",
        "magnetism, induction & everyday electronics physics (eddy currents, microwave hotspots)",
    ],
}


def _resolve_slot_id(slot_info: Optional[dict]) -> str:
    """Resolves canonical slot_id ('1', '2', or '3') from slot_info."""
    if not slot_info:
        return "1"
    slot_id = str(slot_info.get("slot_id") or "").strip()
    if slot_id:
        return slot_id
    g_low = str(slot_info.get("name", "")).lower()
    if any(k in g_low for k in ("body", "health", "bio", "human", "brain", "habit")):
        return "1"
    if any(k in g_low for k in ("surviv", "danger", "tactic", "emerg", "shock")):
        return "2"
    if any(k in g_low for k in ("sensory", "paradox", "everyday", "optic", "physics", "space")):
        return "3"
    return "2"


def _pick_subdomain_lens(slot_id: str, attempt: int = 1) -> str:
    """Rotates through diverse sub-domain lenses across runs and retry attempts."""
    lenses = _SUBDOMAIN_LENSES.get(str(slot_id), _SUBDOMAIN_LENSES["1"])
    day_offset = datetime.now(timezone.utc).timetuple().tm_yday
    idx = (day_offset + max(1, attempt) - 1) % len(lenses)
    return lenses[idx]


def _curriculum_exclusion_list(
    slot_info: Optional[dict] = None,
    state_mgr: Optional[StateManager] = None,
) -> List[str]:
    """Collects all fallback topics and concept_keys from config/slots.json so Gemini never duplicates them."""
    exclusions: List[str] = []
    seen = set()

    def _add_fallbacks(fallbacks: Any) -> None:
        if not isinstance(fallbacks, list):
            return
        for fb in fallbacks:
            if not isinstance(fb, dict):
                continue
            topic = str(fb.get("topic", "")).strip()
            ck = str(fb.get("concept_key", "")).strip()
            label = f"{topic} [{ck}]" if (topic and ck) else (topic or ck)
            key = label.lower()
            if label and key not in seen:
                seen.add(key)
                exclusions.append(label)

    try:
        slots_cfg = load_slots_config()
        if isinstance(slots_cfg, dict):
            for info in slots_cfg.values():
                if isinstance(info, dict):
                    _add_fallbacks(info.get("fallbacks", []))
    except Exception:
        pass

    if isinstance(slot_info, dict):
        _add_fallbacks(slot_info.get("fallbacks", []))

    return exclusions


def _extract_gemini_response_text(data: dict) -> str:
    """Extracts concatenated text from Gemini generateContent response parts."""
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))


def _extract_first_json_payload(raw_text: str) -> Any:
    """Extracts and parses the first JSON object or array from model output (handling markdown fences and trailing prose)."""
    if not raw_text:
        raise ValueError("Empty response text")
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch in ("{", "["):
            try:
                obj, _ = decoder.raw_decode(cleaned[idx:])
                return obj
            except json.JSONDecodeError:
                continue
    raise ValueError("No valid JSON object in response")


def research_unique_topic_ideas(
    api_key: str,
    published_topics: set,
    slot_info: dict,
    topic_guard: TopicGuard,
    negative_constraints: str = "",
    state_mgr: Optional[StateManager] = None,
    count: int = 6,
    lens_hint: str = "",
    temperature: float = 0.9,
) -> Tuple[Optional[dict], List[Tuple[str, str]]]:
    """Prompts Gemini for a batch of diverse candidate ideas, filters locally via TopicGuard,
    and returns (first_approved_idea, rejected_pairs).
    """
    genre_name = slot_info["name"]
    prompt_theme = slot_info["prompt_theme"]
    slot_id = _resolve_slot_id(slot_info)
    all_published = _recent_published_list(published_topics, state_mgr=state_mgr, limit=None)
    concept_blacklist = load_concept_blacklist()
    curriculum_exclusions = _curriculum_exclusion_list(slot_info, state_mgr=state_mgr)
    lens_line = f"\nSub-Domain Lens to Explore: {lens_hint}" if lens_hint else ""

    prompt = f"""You are a science & myth-busting researcher finding completely fresh, non-overlapping YouTube Shorts topic ideas.

Current Specialized Genre: {genre_name}
Genre Focus & Constraints: {prompt_theme}{lens_line}
90-Day Concept Blacklist (ABSOLUTELY FORBIDDEN): {concept_blacklist}
Curated Curriculum Fallbacks to NEVER duplicate or reword: {curriculum_exclusions}
Previously published topics to NEVER repeat or reword: {all_published}
{negative_constraints}

Generate {count} COMPLETELY DISTINCT, non-overlapping topic candidates strictly within this genre.
Each candidate MUST:
- Have direct human/body/survival/everyday stakes ("you")
- Break a counterintuitive myth or reveal a surprising physical/biological mechanism
- Have a completely distinct `concept_key` (2-3 underscore-separated root keywords) and `core_phenomenon` from all other candidates in this batch and from every forbidden/published/curriculum item above.

Return strictly valid JSON with this exact schema:
{{
  "ideas": [
    {{
      "topic": "Short topic description",
      "title": "Clean Myth-Break Title <= 52 Chars (NO #shorts)",
      "concept_key": "two_three_roots",
      "core_phenomenon": "One factual sentence summarizing the exact mechanism.",
      "why_unique": "Brief note on how this differs from all excluded concepts."
    }}
  ]
}}
Only return valid JSON."""

    env_models = [m.strip() for m in os.environ.get("GEMINI_MODELS", "").split(",") if m.strip()]
    models = env_models or ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]
    clean_key = api_key.strip()
    use_grounding = os.environ.get("ENABLE_GEMINI_SEARCH_GROUNDING", "1").strip() != "0"
    errors: List[str] = []

    for model in models:
        for ver in ["v1beta", "v1"]:
            # On v1beta with grounding enabled, try grounded first, then gracefully fall back to ungrounded JSON
            modes = ["grounded", "ungrounded_json"] if (ver == "v1beta" and use_grounding) else ["ungrounded"]
            for mode in modes:
                body: Dict[str, Any] = {"contents": [{"parts": [{"text": prompt}]}]}
                if ver == "v1beta":
                    gen_cfg: Dict[str, Any] = {"temperature": round(float(temperature), 2)}
                    if mode != "grounded":
                        gen_cfg["responseMimeType"] = "application/json"
                    body["generationConfig"] = gen_cfg
                if mode == "grounded":
                    body["tools"] = [{"google_search": {}}]
                payload = json.dumps(body).encode("utf-8")

                for net_attempt in range(2):
                    try:
                        url = f"https://generativelanguage.googleapis.com/{ver}/models/{model}:generateContent?key={clean_key}"
                        req = urllib.request.Request(
                            url,
                            data=payload,
                            headers={
                                "Content-Type": "application/json",
                                "x-goog-api-key": clean_key,
                            },
                        )
                        with urllib.request.urlopen(req, timeout=20) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                        raw_text = _extract_gemini_response_text(data)
                        parsed = _extract_first_json_payload(raw_text)
                        ideas = parsed.get("ideas") if isinstance(parsed, dict) else parsed
                        if not isinstance(ideas, list) or not ideas:
                            errors.append(f"{model} ({ver}/{mode}): empty ideas list")
                            break

                        rejected_pairs: List[Tuple[str, str]] = []
                        approved_idea: Optional[dict] = None
                        for idea in ideas:
                            if not isinstance(idea, dict):
                                continue
                            topic = str(idea.get("topic", "")).strip()
                            title = str(idea.get("title", "")).strip()
                            ck = str(idea.get("concept_key", "")).strip()
                            phenom = str(idea.get("core_claim") or idea.get("core_phenomenon") or "").strip()
                            if not topic:
                                continue
                            is_u, reason, _ = topic_guard.evaluate_topic_uniqueness(
                                candidate_topic=topic,
                                candidate_title=title,
                                concept_key=ck,
                                core_phenomenon=phenom,
                                require_concept_metadata=True,
                            )
                            if is_u:
                                if approved_idea is None:
                                    approved_idea = dict(idea)
                                    if phenom and not approved_idea.get("core_phenomenon"):
                                        approved_idea["core_phenomenon"] = phenom
                                    if phenom and not approved_idea.get("core_claim"):
                                        approved_idea["core_claim"] = phenom
                                    break
                            else:
                                rejected_pairs.append((topic, reason))

                        return approved_idea, rejected_pairs
                    except urllib.error.HTTPError as he:
                        err_body = ""
                        try:
                            err_body = he.read().decode("utf-8", errors="replace")[:160].replace("\n", " ")
                        except Exception:
                            pass
                        err_body = re.sub(r"([?&]key=)[^&\s'\"]+", r"\1REDACTED", err_body)
                        errors.append(f"{model} ({ver}/{mode}): HTTP {he.code} {err_body}")
                        if he.code in (429, 500, 503) and net_attempt == 0:
                            time.sleep(2)
                            continue
                        break
                    except Exception as e:
                        safe_err = re.sub(r"([?&]key=)[^&\s'\"]+", r"\1REDACTED", str(e))
                        errors.append(f"{model} ({ver}/{mode}): {type(e).__name__}: {safe_err}")
                        break

    summary = "; ".join(errors[:4])
    raise ValueError(f"All Gemini research endpoints failed ({summary})")


def generate_with_gemini(
    api_key: str,
    published_topics: set,
    slot_info: dict,
    negative_constraints: str = "",
    state_mgr: Optional[StateManager] = None,
    target_idea: Optional[dict] = None,
    lens_hint: str = "",
    temperature: float = 0.85,
) -> dict:
    prompt_theme = slot_info['prompt_theme']
    genre_name = slot_info['name']
    style = slot_info.get('style', '2d-motion')
    slot_id = _resolve_slot_id(slot_info)

    # Full historical topic + concept registry + 90-day blacklist + real channel performance feedback
    all_published = _recent_published_list(published_topics, state_mgr=state_mgr, limit=None)
    concept_blacklist = load_concept_blacklist()
    curriculum_exclusions = _curriculum_exclusion_list(slot_info, state_mgr=state_mgr)
    perf_guidance = format_performance_prompt_guidance(
        state_dir=state_mgr.state_dir if state_mgr is not None else None
    )
    kit_catalog_prompt = format_gemini_kit_prompt(slot_id)
    lens_section = f"\nPreferred Sub-Domain Lens for this attempt: {lens_hint}" if lens_hint else ""
    target_section = ""
    if isinstance(target_idea, dict) and target_idea.get("topic"):
        t_topic = str(target_idea.get("topic", "")).strip()
        t_title = str(target_idea.get("title", "")).strip()
        t_ck = str(target_idea.get("concept_key", "")).strip()
        t_phenom = str(target_idea.get("core_claim") or target_idea.get("core_phenomenon") or "").strip()
        target_section = (
            "\nLOCKED TARGET TOPIC (WRITE THE SCRIPT STRICTLY FOR THIS EXACT IDEA — DO NOT CHANGE TOPIC OR CONCEPT_KEY):\n"
            f" - topic: {t_topic}\n"
            f" - title: {t_title}\n"
            f" - concept_key: {t_ck}\n"
            f" - core_claim/core_phenomenon: {t_phenom}\n"
        )

    prompt = f"""You are an expert producer of high-retention YouTube Shorts targeting >72% Viewed vs Swiped Away and >90% Average Percentage Viewed (24-32 seconds total, fast 1.5-2.2s visual cut pacing).

Current Specialized Genre: {genre_name}
Genre Focus & Constraints: {prompt_theme}{lens_section}
Visual Engine Mode: editorial-kit (TED-Ed x Life Noggin 2D Sprite & Vector Motion; config style={style})
90-Day Concept Blacklist (ABSOLUTELY FORBIDDEN): {concept_blacklist}
Curated Curriculum Fallbacks to NEVER duplicate or reword: {curriculum_exclusions}
Previously published topics to NEVER repeat or reword: {all_published}
{perf_guidance}{kit_catalog_prompt}{negative_constraints}{target_section}

Pick a completely fresh, unrepeated topic strictly within this genre that passes ALL THREE filters:
(a) Direct human/body stakes ("you")
(b) Counterintuitive myth-break or paradox
(c) Instantly visualizable using the TED-Ed x Life Noggin asset library + vector motion without technical jargon

STRICT SCRIPT RULES:
- Total word count across all beats MUST be 65 to 82 words (yields 24-32s at 1.10x narration speed).
- Provide 4 to 6 short visual-narration beats (~10-16 words each so visuals cut cleanly every 1.5-2.2s).
- Beat 1 (0-2.2s): Immediate pattern-interrupt myth-break addressing "you" directly with a bright visual hook on Frame 0. ZERO intros, ZERO "Have you ever wondered", ZERO academic framing.
- Beats 2-4: Escalate the concrete physical or biological mechanism using everyday analogies and matching `asset_ids` / `host_pose` / `expression` cues from the catalog above.
- Final Beat: Complete, grammatically finished sentence with a memorable twist or takeaway (or clean loop lead-back if `ending_type` is `"verified_loop"`). NEVER end mid-sentence or on dangling fragments like "...which explains why", "...if you survive when", or "...before you experience".
- Both `title` and narration MUST strictly agree on `core_claim` with zero directional contradiction.
- Every `pill_label` MUST be 2-4 natural English words (<= 24 chars), never garbled keyword fragments like "FREEZE FASTER COLD" or "RISES HYDROGEN".
- `description`: 2 concise, keyword-rich sentences summarizing the exact question answered + 3-4 topic-accurate hashtags matching {genre_name}. NEVER include `#space` on non-space topics and NEVER include "Watch full explainer videos!".

Format strictly as JSON with this exact schema:
{{
  "topic": "Short topic description",
  "concept_key": "two_three_roots",
  "core_claim": "One factual sentence that BOTH the title and narration agree on.",
  "style": "{style}",
  "title": "Clean Myth-Break Title <= 52 Chars (NO #shorts)",
  "ending_type": "payoff_punchline",
  "description": "Two concise sentences summarizing the exact answer. #tag1 #tag2 #tag3",
  "pinned_comment": "One short specific engagement question tied to the myth?",
  "music_mood": "bed or tension or ambient",
  "sources": ["Source 1", "Source 2"],
  "beats": [
    {{
      "narration": "Beat 1 direct myth-break hook addressing you...",
      "caps": "Direct *myth-break | hook *line",
      "visual_action": "Concrete visual motion on screen",
      "pill_label": "TWO TO FOUR WORDS",
      "scene_type": "HERO_MECHANISM",
      "asset_ids": ["P1-001", "UNI-033"],
      "host_pose": "UNI-002",
      "expression": "UNI-018",
      "sfx_cue": "paper_swoosh"
    }}
  ]
}}
CRITICAL: `ending_type` must be `"payoff_punchline"` (default) or `"verified_loop"`.
Only return valid JSON."""

    env_models = [m.strip() for m in os.environ.get("GEMINI_MODELS", "").split(",") if m.strip()]
    models = env_models or ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]
    clean_key = api_key.strip()
    errors: List[str] = []

    for model in models:
        for ver in ["v1beta", "v1"]:
            body: Dict[str, Any] = {"contents": [{"parts": [{"text": prompt}]}]}
            if ver == "v1beta":
                body["generationConfig"] = {
                    "responseMimeType": "application/json",
                    "temperature": round(float(temperature), 2),
                }
            payload = json.dumps(body).encode('utf-8')
            for net_attempt in range(2):
                try:
                    url = f"https://generativelanguage.googleapis.com/{ver}/models/{model}:generateContent?key={clean_key}"
                    req = urllib.request.Request(
                        url,
                        data=payload,
                        headers={
                            "Content-Type": "application/json",
                            "x-goog-api-key": clean_key
                        }
                    )
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        data = json.loads(resp.read().decode('utf-8'))
                        raw_text = _extract_gemini_response_text(data)
                        res = _extract_first_json_payload(raw_text)
                        if isinstance(res, dict):
                            has_beats_or_lines = (
                                (isinstance(res.get("beats"), list) and len(res["beats"]) > 0)
                                or (isinstance(res.get("lines"), list) and len(res["lines"]) > 0)
                            )
                            if (
                                isinstance(res, dict)
                                and res.get("topic")
                                and res.get("title")
                                and res.get("concept_key")
                                and (res.get("core_claim") or res.get("core_phenomenon"))
                                and has_beats_or_lines
                            ):
                                norm_res = normalize_script_payload(res)
                                val_ok, val_reason = validate_generated_script(
                                    norm_res,
                                    slot_info=slot_info,
                                    strict_beat_schema=isinstance(res.get("beats"), list),
                                )
                                if not val_ok:
                                    errors.append(f"{model} ({ver}): script validator rejected output ({val_reason})")
                                    break
                                print(f"Successfully generated {genre_name} script using {model} ({ver})!")
                                return norm_res
                            errors.append(f"{model} ({ver}): incomplete JSON schema")
                        else:
                            errors.append(f"{model} ({ver}): JSON payload is not an object")
                        break
                except urllib.error.HTTPError as he:
                    err_body = ""
                    try:
                        err_body = he.read().decode('utf-8', errors='replace')[:160].replace('\n', ' ')
                    except Exception:
                        pass
                    err_body = re.sub(r'([?&]key=)[^&\s\'"]+', r'\1REDACTED', err_body)
                    errors.append(f"{model} ({ver}): HTTP {he.code} {err_body}")
                    if he.code in (429, 500, 503) and net_attempt == 0:
                        time.sleep(2)
                        continue
                    break
                except Exception as e:
                    safe_err = re.sub(r'([?&]key=)[^&\s\'"]+', r'\1REDACTED', str(e))
                    errors.append(f"{model} ({ver}): {type(e).__name__}: {safe_err}")
                    break

    summary = "; ".join(errors[:4])
    raise ValueError(f"All Gemini model endpoints failed ({summary})")


def _select_available_fallback(
    fallbacks: List[dict],
    published_topics: set,
    topic_guard: TopicGuard,
    script_guard: ScriptGuard,
    target_slot_id: str,
    run_id: str,
    source_slot_id: Optional[str] = None,
    source_slot_info: Optional[dict] = None,
) -> Optional[dict]:
    """Selects and atomically reserves the first fallback passing Gates 1 and 2."""
    for item in fallbacks:
        if item['topic'].lower() in published_topics or item['title'].lower() in published_topics:
            continue
        item_norm = normalize_script_payload(item)
        concept_key = item_norm.get('concept_key', '')
        core_phenomenon = item_norm.get('core_claim', item_norm.get('core_phenomenon', ''))
        val_ok, _ = validate_generated_script(item_norm, slot_info=source_slot_info, strict_beat_schema=False)
        if not val_ok:
            continue
        is_u, _, _ = topic_guard.evaluate_topic_uniqueness(
            item_norm['topic'],
            item_norm['title'],
            concept_key=concept_key,
            core_phenomenon=core_phenomenon,
            require_concept_metadata=True,
        )
        if not is_u:
            continue
        script_u, _, script_meta = script_guard.evaluate_script_uniqueness(item_norm['lines'], item_norm['topic'], item_norm['title'])
        if not script_u:
            continue

        reserved, _ = topic_guard.reserve_if_unique(
            candidate_topic=item_norm['topic'],
            candidate_title=item_norm['title'],
            slot_id=target_slot_id,
            run_id=run_id,
            concept_key=concept_key,
            core_phenomenon=core_phenomenon,
            require_concept_metadata=True,
        )
        if reserved:
            selected = dict(item_norm)
            selected['lines'] = [dict(line) for line in item_norm.get('lines', [])]
            selected['_script_meta'] = script_meta
            if source_slot_id is not None:
                selected['_source_slot_id'] = source_slot_id
            if source_slot_info is not None:
                selected['_source_slot_info'] = source_slot_info
            return selected
    return None


def pick_topic_for_slot(
    slot_info: dict,
    published_topics: set,
    slot_id: str = "1",
    run_id: str = "auto",
    state_mgr: Optional[StateManager] = None,
    use_topic_queue: bool = False,
) -> dict:
    """Gate 1 & Gate 2 Orchestration: Selects and reserves a strictly unique topic and script.

    Returns:
        item_dict with attached _script_meta
    """
    state_mgr = state_mgr or get_state_manager()
    topic_guard = TopicGuard(state_mgr)
    script_guard = ScriptGuard(state_mgr)

    api_key = os.environ.get('GEMINI_API_KEY')
    rejected_candidates: List[Tuple[str, str]] = []
    max_attempts = 8
    max_consecutive_api_errors = 3
    consecutive_api_errors = 0

    # 1. Attempt Gemini Dynamic Research + Generation (up to 8 guard-rejection retries, max 3 consecutive API errors)
    if api_key:
        print(f"[Gate 1] Querying Gemini AI for fresh topic in {slot_info['name']}...")
        for attempt in range(1, max_attempts + 1):
            lens_hint = _pick_subdomain_lens(slot_id, attempt=attempt)
            attempt_temp = min(1.2, 0.85 + 0.05 * (attempt - 1))
            neg_constraint = topic_guard.build_gemini_rejection_constraint(rejected_candidates)
            target_idea: Optional[dict] = None
            queued_item: Optional[dict] = None

            if use_topic_queue:
                queued_item, q_idx, q_skipped = next_queued_topic(
                    slot_id=slot_id,
                    topic_guard=topic_guard,
                    state_mgr=state_mgr,
                    mode="per_slot",
                )
                if q_skipped:
                    rejected_candidates.extend(q_skipped)
                    neg_constraint = topic_guard.build_gemini_rejection_constraint(rejected_candidates)
                if queued_item is not None:
                    target_idea = {
                        "topic": queued_item["topic"],
                        "concept_key": queued_item.get("concept_key", ""),
                        "core_phenomenon": queued_item.get("core_phenomenon", ""),
                        "core_claim": queued_item.get("core_phenomenon", ""),
                        "id": queued_item.get("id"),
                        "_queue_index": q_idx,
                        "_queue_mode": queued_item.get("_queue_mode", "per_slot"),
                    }
                    print(
                        f"[TopicQueue] Selected sequential topic #{queued_item.get('id')} "
                        f"(Slot {slot_id}, idx={q_idx}): '{queued_item['topic']}'"
                    )

            if target_idea is None:
                try:
                    target_idea, batch_rejected = research_unique_topic_ideas(
                        api_key=api_key,
                        published_topics=published_topics,
                        slot_info=slot_info,
                        topic_guard=topic_guard,
                        negative_constraints=neg_constraint,
                        state_mgr=state_mgr,
                        count=6,
                        lens_hint=lens_hint,
                        temperature=attempt_temp,
                    )
                    if batch_rejected:
                        rejected_candidates.extend(batch_rejected)
                        neg_constraint = topic_guard.build_gemini_rejection_constraint(rejected_candidates)
                    if target_idea is None:
                        print(
                            f"[Gate 1 Research Rejection] [Attempt {attempt}/{max_attempts}] "
                            "All researched candidates rejected by TopicGuard."
                        )
                        consecutive_api_errors = 0
                        continue
                except Exception as research_err:
                    print(
                        f"[Gate 1 Research Warning] [Attempt {attempt}/{max_attempts}] "
                        f"Research step failed ({research_err}); falling back to direct generation."
                    )
                    target_idea = None

            try:
                script_fix_hint = ""
                candidate = None
                val_ok = False
                val_reason = ""
                script_retries = 2 if target_idea is not None else 1
                for _ in range(script_retries):
                    gen_constraints = f"{neg_constraint}{script_fix_hint}"
                    candidate = generate_with_gemini(
                        api_key,
                        published_topics,
                        slot_info,
                        gen_constraints,
                        state_mgr=state_mgr,
                        target_idea=target_idea,
                        lens_hint=lens_hint,
                        temperature=attempt_temp,
                    )
                    consecutive_api_errors = 0
                    candidate = normalize_script_payload(candidate)
                    val_ok, val_reason = validate_generated_script(
                        candidate,
                        slot_info=slot_info,
                        strict_beat_schema=isinstance(candidate.get("beats"), list),
                    )
                    if val_ok:
                        break
                    script_fix_hint = (
                        f"\nSCRIPT QA FIX REQUIRED: Your previous script draft for this topic failed validation "
                        f"({val_reason}). Keep the exact same unique topic, fix the script structure/word count, "
                        f"and return valid JSON."
                    )

                if not val_ok or candidate is None:
                    print(f"[Script Validator Rejection] [Attempt {attempt}/{max_attempts}] {val_reason}")
                    if queued_item is not None:
                        mark_queue_skipped(
                            queued_item.get("id"),
                            val_reason,
                            state_mgr=state_mgr,
                            slot_id=slot_id,
                            queue_index=queued_item.get("_queue_index"),
                            mode=queued_item.get("_queue_mode", "per_slot"),
                        )
                    if target_idea is None and candidate is not None:
                        rejected_candidates.append((candidate.get("topic", ""), val_reason))
                    continue

                # Gate 1: Check concept & topic uniqueness
                is_unique, reason, _ = topic_guard.evaluate_topic_uniqueness(
                    candidate_topic=candidate.get("topic", ""),
                    candidate_title=candidate.get("title", ""),
                    concept_key=candidate.get("concept_key", ""),
                    core_phenomenon=candidate.get("core_claim", candidate.get("core_phenomenon", "")),
                    require_concept_metadata=True,
                )
                if not is_unique:
                    print(f"[Gate 1 Rejection] [Attempt {attempt}/{max_attempts}] {reason}")
                    if queued_item is not None:
                        mark_queue_skipped(
                            queued_item.get("id"),
                            reason,
                            state_mgr=state_mgr,
                            slot_id=slot_id,
                            queue_index=queued_item.get("_queue_index"),
                            mode=queued_item.get("_queue_mode", "per_slot"),
                        )
                    rejected_candidates.append((candidate.get("topic", ""), reason))
                    continue

                # Gate 2: Check script uniqueness
                script_ok, script_reason, script_meta = script_guard.evaluate_script_uniqueness(
                    lines=candidate.get("lines", []),
                    topic=candidate.get("topic", ""),
                    title=candidate.get("title", "")
                )
                if not script_ok:
                    print(f"[Gate 2 Rejection] [Attempt {attempt}/{max_attempts}] {script_reason}")
                    if queued_item is not None:
                        mark_queue_skipped(
                            queued_item.get("id"),
                            script_reason,
                            state_mgr=state_mgr,
                            slot_id=slot_id,
                            queue_index=queued_item.get("_queue_index"),
                            mode=queued_item.get("_queue_mode", "per_slot"),
                        )
                    rejected_candidates.append((candidate.get("topic", ""), script_reason))
                    continue

                # Reserve topic atomically
                reserved, res_msg = topic_guard.reserve_if_unique(
                    candidate_topic=candidate["topic"],
                    candidate_title=candidate["title"],
                    slot_id=slot_id,
                    run_id=run_id,
                    concept_key=candidate.get("concept_key", ""),
                    core_phenomenon=candidate.get("core_claim", candidate.get("core_phenomenon", "")),
                    require_concept_metadata=True,
                )
                if reserved:
                    if queued_item is not None:
                        mark_queue_consumed(
                            queued_item.get("id"),
                            state_mgr=state_mgr,
                            slot_id=slot_id,
                            queue_index=queued_item.get("_queue_index"),
                            mode=queued_item.get("_queue_mode", "per_slot"),
                        )
                    print(f"[Gate 1 & 2 Approved] Candidate verified & reserved: '{candidate['topic']}'")
                    candidate['_script_meta'] = script_meta
                    return candidate
                else:
                    print(f"[Gate 1 Warning] {res_msg}")
                    rejected_candidates.append((candidate.get("topic", ""), res_msg))

            except Exception as e:
                consecutive_api_errors += 1
                print(
                    f"[Gate 1 Warning] Gemini API attempt {attempt}/{max_attempts} failed "
                    f"({consecutive_api_errors}/{max_consecutive_api_errors}): {e}"
                )
                if consecutive_api_errors >= max_consecutive_api_errors:
                    break
                time.sleep(1)

        print("[Gate 1] Dynamic Gemini generation exhausted or failed; failing over to curated curriculum...")

    # 2. Curated Offline Curriculum Selection
    fallbacks = slot_info.get('fallbacks', [])
    selected = _select_available_fallback(
        fallbacks=fallbacks,
        published_topics=published_topics,
        topic_guard=topic_guard,
        script_guard=script_guard,
        target_slot_id=slot_id,
        run_id=run_id
    )
    if selected is not None:
        print(f"[Gate 1 Curriculum] Selected unused fallback topic: '{selected['topic']}'")
        return selected

    # 3. Cross-Slot Fallback Search (balanced by most remaining unused fallbacks)
    print(f"[Gate 1 Curriculum] All fallbacks for Slot {slot_id} have been used. Searching other slots...")
    slots_cfg = load_slots_config()

    def _remaining_count(info: dict) -> int:
        count = 0
        for fb in info.get('fallbacks', []):
            if fb['topic'].lower() in published_topics or fb['title'].lower() in published_topics:
                continue
            is_u, _, _ = topic_guard.evaluate_topic_uniqueness(fb['topic'], fb['title'])
            if is_u:
                count += 1
        return count

    other_slots = [
        (other_id, other_info)
        for other_id, other_info in slots_cfg.items()
        if other_id != slot_id
    ]
    other_slots.sort(key=lambda pair: _remaining_count(pair[1]), reverse=True)

    for other_slot_id, other_info in other_slots:
        selected = _select_available_fallback(
            fallbacks=other_info.get('fallbacks', []),
            published_topics=published_topics,
            topic_guard=topic_guard,
            script_guard=script_guard,
            target_slot_id=slot_id,
            run_id=run_id,
            source_slot_id=other_slot_id,
            source_slot_info=other_info
        )
        if selected is not None:
            print(f"[Gate 1 Cross-Curriculum] Selected unused topic from Slot {other_slot_id}: '{selected['topic']}'")
            return selected

    # 4. Critical Safe Failure: Never recycle index 0!
    raise RuntimeError(
        f"CRITICAL: All {len(fallbacks)} fallback topics have been published and Gemini API is unavailable. "
        "Pipeline halted safely to prevent duplicate content generation."
    )


def slugify(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:35]


def sanitize_text_for_tts(text: str) -> str:
    """Normalizes Unicode characters, replaces typographic marks, and strips emojis to protect Kokoro ONNX."""
    if not text:
        return ""
    text = text.replace('“', '"').replace('”', '"').replace('‘', "'").replace('’', "'")
    text = text.replace('—', ' - ').replace('–', ' - ').replace('…', '...')
    text = re.sub(r'[^\x00-\x7F]+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def verify_youtube_auth():
    """Fail-fast Stage 0: checks YouTube credentials and token refreshability before running CPU-heavy rendering."""
    client_id = os.environ.get('YOUTUBE_CLIENT_ID')
    client_secret = os.environ.get('YOUTUBE_CLIENT_SECRET')
    refresh_token = os.environ.get('YOUTUBE_REFRESH_TOKEN')

    if not all([client_id, client_secret, refresh_token]):
        print("[Stage 0] YouTube credentials not fully configured in environment (YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN).")
        print("[Stage 0] Video will render and be backed up to artifacts, but direct upload will be skipped.")
        return False

    try:
        from cloud.upload_youtube import get_authenticated_service
        get_authenticated_service()
        print("[Stage 0] Pre-flight YouTube OAuth credentials verified & active.")
        return True
    except Exception as e:
        print(f"[Stage 0 CRITICAL WARNING] YouTube OAuth pre-flight refresh failed: {e}")
        print("Please check credentials or re-run get_youtube_token.py if token was revoked.")
        return False


def write_adaptive_shots(proj_dir, title, sample_lines, style="2d-motion"):
    """Backward-compatible helper to generate 2D adaptive shots.js."""
    from cloud.visual_engine_2d import generate_shots_js, pick_variation_palette, detect_topic_theme
    theme = detect_topic_theme(title, sample_lines)
    palette = pick_variation_palette(theme, [])
    code, seq, vec = generate_shots_js(title, title, sample_lines, theme, palette)
    shots_file = Path(proj_dir) / 'src' / 'shots.js'
    shots_file.parent.mkdir(parents=True, exist_ok=True)
    shots_file.write_text(code, encoding='utf-8')
    return shots_file


def write_step_summary(
    title,
    slot_info,
    topic,
    style,
    video_name,
    short_url,
    stage_metrics,
    total_time,
    run_id,
    runway: Optional[Dict[str, int]] = None,
):
    summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
    if not summary_path:
        return

    content = f"""# 🎬 Autonomous YouTube Short Publication Summary

| Parameter | Value |
|---|---|
| **Run ID** | `{run_id}` |
| **Video Title** | **{title}** |
| **Genre** | {slot_info['name']} (Slot {slot_info.get('slot_id', 1)}) |
| **Topic** | {topic} |
| **Visual Style** | `{style}` |
| **Rendered File** | `{video_name}` |
| **Publish Target** | {short_url} |
| **Total Duration** | **{total_time:.2f}s** |

### ⚡ Pipeline Stage Telemetry
| Stage | Execution Duration |
|---|---|
"""
    for stage, dur in stage_metrics.items():
        content += f"| {stage} | {dur:.2f}s |\n"

    content += f"| **Total Pipeline** | **{total_time:.2f}s** |\n"

    if runway:
        low_slots = [f"Slot {sid}: {cnt} left" for sid, cnt in runway.items() if cnt <= 5]
        runway_str = ", ".join(f"Slot {sid}={cnt}" for sid, cnt in runway.items())
        content += f"\n**Offline Curriculum Runway:** {runway_str}\n"
        if low_slots:
            content += f"\n> [!WARNING]\n> Low offline topic runway detected ({', '.join(low_slots)}). Consider adding topics or checking `GEMINI_API_KEY`.\n"

    try:
        with open(summary_path, 'a', encoding='utf-8') as f:
            f.write(content)
    except Exception as e:
        print(f"Warning: Failed to write step summary: {e}")


def run_cmd(cmd, cwd=None, env=None):
    print(f"\n[EXEC] {cmd}", flush=True)
    process = subprocess.Popen(
        cmd,
        shell=True,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    collected = []
    if process.stdout:
        for line in iter(process.stdout.readline, ''):
            print(line, end='', flush=True)
            collected.append(line)
        process.stdout.close()
    ret = process.wait()
    if ret != 0:
        raise RuntimeError(f"Command failed with exit code {ret}: {cmd}")
    return ''.join(collected)


def parse_slot_selection(slot_arg: str, slots_cfg: dict) -> str:
    if not slot_arg:
        return detect_current_slot(slots_cfg)
    clean = str(slot_arg).strip().lower()
    if clean in ('auto', 'true', 'false', 'none', ''):
        return detect_current_slot(slots_cfg)
    m = re.match(r'(\d+)', clean)
    if m:
        matched = m.group(1)
        if matched in slots_cfg:
            return matched
    return detect_current_slot(slots_cfg)


def main():
    parser = argparse.ArgumentParser(description="Autonomous Cloud Runner for YouTube Shorts")
    parser.add_argument('--slot', default=None, help="Slot ID (1-3 or auto)")
    parser.add_argument('--dry-run', action='store_true', help="Resolve slot and script without rendering/uploading")
    parser.add_argument('--force', action='store_true', help="Bypass 20-hour publication cooldown guard")
    parser.add_argument('--state-dir', default=None, help="Override state directory (useful for isolated tests)")
    parser.add_argument('--published-file', default=None, help="Override _published.md path")
    parser.add_argument('--keep-reservation', action='store_true', help="Keep dry-run topic reservation active across sequential checks")
    args = parser.parse_args()

    print("=" * 60, flush=True)
    print(" 2x-DAILY SPACED AUTONOMOUS SHORTS PIPELINE (8/4/2 NICHE SPLIT)", flush=True)
    print("=" * 60, flush=True)

    schedule_cron = os.environ.get("GITHUB_SCHEDULE", "").strip()
    publish_window = detect_publish_window(schedule_cron=schedule_cron)
    dual_enabled = os.environ.get("ENABLE_DUAL_DAILY", "true").strip().lower() not in ("0", "false", "no")
    if schedule_cron == "0 3 * * *" and not dual_enabled and not args.force:
        msg = "03:00 UTC second daily slot skipped because ENABLE_DUAL_DAILY is disabled."
        print(f"[Kill-Switch] {msg}", flush=True)
        summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
        if summary_path:
            try:
                with open(summary_path, 'a', encoding='utf-8') as sf:
                    sf.write(f"## ⏸️ Dual-Daily Slot Paused\n\n{msg}\n")
            except Exception:
                pass
        return

    state_mgr = get_state_manager(
        state_dir=Path(args.state_dir) if args.state_dir else None,
        published_file=Path(args.published_file) if args.published_file else None
    )

    if not args.dry_run and not args.force:
        cooldown_ok, cooldown_msg, _ = state_mgr.check_publication_cooldown()
        if not cooldown_ok:
            print(f"[Cooldown Guard] {cooldown_msg}", flush=True)
            summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
            if summary_path:
                try:
                    with open(summary_path, 'a', encoding='utf-8') as sf:
                        sf.write(f"## ⏳ Publication Cooldown Active\n\n{cooldown_msg}\n")
                except Exception:
                    pass
            return

    slots_cfg = load_slots_config()
    slot_arg = args.slot if args.slot is not None else os.environ.get('INPUT_SLOT', 'auto')
    slot_id = parse_slot_selection(slot_arg, slots_cfg)
    print(f"Selected/Detected Slot ID: {slot_id}", flush=True)

    slot_info = slots_cfg.get(slot_id, slots_cfg["1"])
    print(f"Slot {slot_id}: {slot_info['name']} (Scheduled: {slot_info['time_pkt']} PKT)", flush=True)

    # Generate unique execution run ID for application-level idempotency
    run_id = f"slot{slot_id}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{os.getpid()}"
    print(f"Execution Run ID: {run_id}", flush=True)

    published = get_published_topics(state_mgr=state_mgr)
    print(f"Found {len(published)} previously registered topics.", flush=True)
    runway = compute_curriculum_runway(slots_cfg, published)
    print(f"Offline Fallback Runway: {runway}", flush=True)
    low_runway = [sid for sid, rem in runway.items() if rem <= 5]
    if low_runway:
        print(f"[RUNWAY WARNING] Low offline fallbacks remaining for Slot(s) {low_runway}: {runway}", flush=True)

    q_runway = compute_queue_runway(state_mgr=state_mgr)
    use_queue = os.environ.get("AUTOSHORT_USE_QUEUE", "1").strip().lower() not in ("0", "false", "no")
    if q_runway["total_loaded"] > 0:
        print(
            f"Sequential Topic Queue Runway: {q_runway['remaining_total']}/{q_runway['total_loaded']} remaining "
            f"(by slot: {q_runway['remaining_by_slot']}, consumed={q_runway['consumed_count']}, skipped={q_runway['skipped_count']})",
            flush=True,
        )

    # Gate 1 & 2: Semantic Topic & Script Originality Verification
    item = pick_topic_for_slot(
        slot_info,
        published,
        state_mgr=state_mgr,
        slot_id=slot_id,
        run_id=run_id,
        use_topic_queue=use_queue,
    )
    script_meta = item.get('_script_meta', {})
    effective_slot_info = item.get('_source_slot_info', slot_info)
    effective_slot_id = item.get('_source_slot_id', slot_id)

    # Sanitize lines to eliminate special Unicode/emojis that crash Kokoro ONNX TTS
    for line in item['lines']:
        line['text'] = sanitize_text_for_tts(line['text'])

    topic = item['topic']
    style = item.get('style', effective_slot_info.get('style', '2d-motion'))
    title = item['title']
    category_id = effective_slot_info.get('category_id', '28')
    tags = effective_slot_info.get('tags', ["shorts", "facts", "curiosity"])

    slug = slugify(title.replace('#shorts', ''))
    proj_dir = PROJECTS_DIR / f"{run_id}_{slug}"

    print(f"\nTopic: {topic}")
    print(f"Genre: {effective_slot_info['name']}" + (f" (Cross-Slot from Slot {effective_slot_id})" if effective_slot_id != slot_id else ""))
    print(f"Style: {style}")
    print(f"Title: {title}")
    print(f"Category: {category_id}")
    print(f"Project Folder: {proj_dir}")

    keep_reservation = args.keep_reservation or os.environ.get("AUTOSHORT_KEEP_RESERVATION") == "1"
    if args.dry_run:
        print("\n[DRY-RUN] Script Preview:")
        for idx, line in enumerate(item['lines']):
            print(f"  Line {idx}: {line['text']}")
        print(f"[DRY-RUN] Tags: {tags}")
        print("\nDRY-RUN COMPLETE.")
        if not keep_reservation:
            # Release reservation in single-shot dry-run so live state isn't locked
            state_mgr.release_topic(topic)
        return

    # Gate 3 & 3B: Visual Composition + Fresh Per-Video Asset Verification
    auditor = VideoQualityAuditor(state_mgr)
    asset_guard = AssetGuard(state_mgr)
    recent_assets = state_mgr.get_asset_history()
    recent_palettes = [
        p for p in (
            [entry.get("palette") for entry in reversed(auditor.history[-5:]) if entry.get("palette")] +
            [entry.get("palette_id") for entry in reversed(recent_assets[-5:]) if entry.get("palette_id")]
        )
    ]
    recent_palettes = list(dict.fromkeys(recent_palettes))

    print("\n--- [Stage 0.5/5] Scaffolding Fresh Multi-Style 2D Assets ---")
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    script_text_all = " ".join(l.get("text", "") for l in item['lines'])

    theme_name = ""
    palette_id = ""
    chosen_style = style or "2d-motion"
    scene_sequence: List[str] = []
    manifest: Dict[str, Any] = {}
    last_gate3_reason = ""
    requested_style = item.get("visual_style") or os.environ.get("FORCE_STYLE", "")

    for variant in range(5):
        if proj_dir.exists():
            shutil.rmtree(proj_dir)

        asset_seed = compute_asset_seed(run_id, topic, variant=variant)
        prelim_theme = item.get("theme") or ("SURVIVAL_TACTICAL" if effective_slot_id == "2" else "ATOMIC_PHYSICS")
        music_cfg = build_music_config(
            prelim_theme,
            asset_seed,
            recent_assets=recent_assets,
            requested_mood=item.get("music_mood", "")
        )

        theme_name, palette_id, scene_sequence, chosen_style = scaffold_styled_project(
            proj_dir=proj_dir,
            title=title,
            topic=topic,
            lines=item['lines'],
            recent_palette_ids=recent_palettes,
            run_id=run_id,
            asset_seed=asset_seed,
            recent_assets=recent_assets,
            music_config=music_cfg,
            variant_offset=variant,
            requested_style=requested_style,
        )

        manifest = json.loads((proj_dir / "asset_manifest.json").read_text(encoding="utf-8"))
        vis_ok, vis_reason = evaluate_visual_uniqueness(
            theme_name=theme_name,
            palette_id=palette_id,
            scene_sequence=scene_sequence,
            history_entries=auditor.history
        )
        asset_ok, asset_reason = asset_guard.evaluate_asset_uniqueness(
            manifest=manifest,
            topic=topic,
            title=title,
            script_text=script_text_all
        )
        fresh_ok, fresh_reason = asset_guard.verify_project_freshness(proj_dir, run_id)

        if vis_ok and asset_ok and fresh_ok:
            print(f"[Gate 3 Visual] Style={chosen_style} | {vis_reason}")
            print(f"[Gate 3B Assets] {asset_reason} | {fresh_reason}")
            break
        last_gate3_reason = f"{vis_reason}; {asset_reason}; {fresh_reason}"
        print(f"[Gate 3 Retry {variant + 1}/5] {last_gate3_reason}")
    else:
        state_mgr.release_topic(topic)
        raise ValueError(f"Gate 3 Asset/Visual Uniqueness Rejected after 5 attempts: {last_gate3_reason}")

    # Build crisp high-energy script.json (am_michael @ 1.10x, tightened dead air)
    script_data = build_script_json_data(item, manifest=manifest)
    (proj_dir / 'script.json').write_text(json.dumps(script_data, indent=2), encoding='utf-8')

    py = sys.executable
    env = os.environ.copy()
    env['SOFTWARE_GL'] = '1'
    env['PYTHONPATH'] = str(ROOT)
    env.setdefault('FPS', '30')
    env.setdefault('QS', '&res=0.85&aa=1&shadow=1024')
    env.setdefault('PYTHONUNBUFFERED', '1')
    t_pipeline_start = time.time()
    stage_metrics = {}

    # 0. Eager Pre-flight Auth Check
    print("\n--- [Stage 0/5] Pre-Flight Publishing & Auth Check ---")
    t0 = time.time()
    auth_ok = verify_youtube_auth()
    if not auth_ok:
        print("[Stage 0] Publishing Mode: Zapier via GitHub Releases (direct OAuth secrets unset).")
    stage_metrics['Pre-Flight Auth Check'] = round(time.time() - t0, 2)

    # 1. Synthesize Voice
    print("\n--- [Stage 1/5] Synthesizing Calm Voiceover (Kokoro ONNX) ---")
    t0 = time.time()
    run_cmd(f'"{py}" "{SKILL_DIR}/scripts/voice.py" "{proj_dir}"', env=env)
    stage_metrics['Voice Synthesis'] = round(time.time() - t0, 2)

    # 2. Whisper Word Alignment
    print("\n--- [Stage 2/5] Subtitle Word Alignment (Faster-Whisper) ---")
    t0 = time.time()
    run_cmd(f'"{py}" "{SKILL_DIR}/scripts/words.py" "{proj_dir}"', env=env)
    stage_metrics['Whisper Alignment'] = round(time.time() - t0, 2)

    # 3. Audio Cues, Mixing & -14 LUFS Mastering
    print("\n--- [Stage 3/5] Mixing Soundscape & -14 LUFS Audio Mastering ---")
    t0 = time.time()
    run_cmd('node tools/capture.mjs cues', cwd=proj_dir, env=env)
    run_cmd(f'"{py}" tools/mix.py .', cwd=proj_dir, env=env)
    master_res = normalize_to_lufs_ffmpeg(proj_dir / 'data' / 'mix.wav', target_lufs=-14.0, true_peak=-1.0)
    measured_lufs = master_res.get("after_metrics", {}).get("lufs")
    print(f"[Audio Mastering] applied={master_res.get('applied')} | lufs={measured_lufs} | peak={master_res.get('after_metrics', {}).get('peak_dbfs')} dBFS")
    stage_metrics['Audio Cues & Mastering'] = round(time.time() - t0, 2)

    # 3.5. Gate 3C: Pre-Render Fail-Fast Alignment, Audio, Duration, Script, Metadata, Leakage & 5-Keyframe Visual QA
    renders_dir = proj_dir / 'renders'
    renders_dir.mkdir(exist_ok=True)
    cover_out = renders_dir / 'cover.jpg'
    print("\n--- [Stage 3.5/5] Gate 3C: Pre-Render Fail-Fast QA & 5-Keyframe Visual Telemetry ---")
    t0 = time.time()
    allow_est = os.environ.get("REQUIRE_WHISPER", "0") != "1"
    rel_meta_pre = build_release_metadata(
        title=title,
        topic=topic,
        lines=item['lines'],
        slot_info=effective_slot_info,
        tags=tags,
        sources=item.get('sources', ["Peer-Reviewed Physiology & Physics Literature"]),
        category_id=category_id,
        theme_name=theme_name,
        style=chosen_style,
        palette_id=palette_id,
        duration_sec=None,
        lufs=measured_lufs,
        pinned_comment=item.get("pinned_comment", ""),
        mirror_url="",
        cover_file=cover_out.name,
        description=item.get("description", ""),
        core_claim=item.get("core_claim", item.get("core_phenomenon", "")),
        ending_type=item.get("ending_type", "payoff_punchline"),
        publish_window=publish_window,
    )
    try:
        qa_summary = run_pre_render_qa_gates(
            proj_dir=proj_dir,
            script_data=script_data,
            metadata_candidate=rel_meta_pre,
            slot_info=effective_slot_info,
            cover_out=cover_out,
            allow_fallback=allow_est,
            min_hook_luma=18.0,
            core_claim=item.get("core_claim", item.get("core_phenomenon", "")),
        )
    except Exception:
        state_mgr.release_topic(topic)
        raise
    al_meta = qa_summary["alignment"]
    stage_metrics['Gate 3C Pre-Render QA'] = round(time.time() - t0, 2)

    # 4. Render Video (Chrome Overlapping Cut Clips + MoviePy NLE Transitions)
    video_out = renders_dir / f"{slug}.mp4"
    use_moviepy_cuts = (
        chosen_style == "editorial-kit"
        and os.environ.get("ENABLE_MOVIEPY_CUTS", "1") != "0"
        and (proj_dir / "tools" / "render_cuts.mjs").exists()
    )
    if use_moviepy_cuts:
        print("\n--- [Stage 4/5] Rendering Overlapping Anidoodle Cuts (Chrome) + MoviePy NLE Master ---")
        t0 = time.time()
        run_cmd("node tools/render_cuts.mjs", cwd=proj_dir, env=env)
        stage_metrics['Chrome Cut Clips'] = round(time.time() - t0, 2)

        t1 = time.time()
        comp_stats = compose_short_with_moviepy(proj_dir=proj_dir, out_mp4=video_out)
        stage_metrics['MoviePy NLE Compose'] = round(time.time() - t1, 2)
        print(f"[MoviePy Composer] {comp_stats['clips_composed']} clips | dur={comp_stats['duration_sec']}s | transitions={comp_stats['transitions']}")
    else:
        print("\n--- [Stage 4/5] Rendering 1080x1920 MP4 Video (Headless Chrome) ---")
        t0 = time.time()
        run_cmd(f'node tools/capture.mjs video "renders/{slug}.mp4"', cwd=proj_dir, env=env)
        stage_metrics['Chrome Headless Render'] = round(time.time() - t0, 2)

    if not video_out.exists():
        state_mgr.release_topic(topic)
        raise FileNotFoundError(f"Render failed, {video_out} not created")

    # Gate 4: Quality Audit & Perceptual Duplicate Check
    print("\n--- [Stage 4.5/5] Gate 4 Pre-Upload Quality & Perceptual Deduplication Audit ---")
    t0 = time.time()
    is_dup, dup_reason, meta = auditor.audit_and_check_duplicate(
        video_path=video_out,
        topic=topic,
        title=title,
        theme=theme_name,
        palette=palette_id,
        scene_sequence=scene_sequence,
        max_similarity_threshold=float(os.environ.get("GATE4_SIMILARITY_THRESHOLD", "0.85")),
        style=chosen_style,
        lufs=measured_lufs,
    )
    stage_metrics['Quality & Deduplication Audit'] = round(time.time() - t0, 2)

    if is_dup:
        print(f"\n[CRITICAL QUALITY REJECTION] Video failed Gate 4 audit: {dup_reason}")
        state_mgr.release_topic(topic)
        raise ValueError(f"Deduplication Audit Failed: {dup_reason}")
    else:
        print(f"[Gate 4 PASSED] {dup_reason}")
        auditor.record_approved_video(meta)
        asset_guard.record_approved_assets(manifest)
        script_guard = ScriptGuard(state_mgr)
        script_guard.record_approved_script(item['lines'], topic, title, script_meta.get('sha256', ''))

    # Gate 5: Upload / Zapier Release Metadata Package
    print("\n--- [Stage 5/5] Preparing SEO Metadata & Publishing Short ---")
    t0 = time.time()
    short_url = None
    vid_id = None
    video_hash = compute_file_sha256(video_out)

    mirror_url = ""
    if not auth_ok and os.environ.get("ENABLE_MIRROR_HOST") == "1":
        try:
            from cloud.upload_helper import upload_to_direct_host
            mirror_url = upload_to_direct_host(video_out)
        except Exception as me:
            print(f"[Mirror Host Notice] Optional backup host skipped: {me}")

    rel_meta = build_release_metadata(
        title=title,
        topic=topic,
        lines=item['lines'],
        slot_info=effective_slot_info,
        tags=tags,
        sources=item.get('sources', ["Peer-Reviewed Physiology & Physics Literature"]),
        category_id=category_id,
        theme_name=theme_name,
        style=chosen_style,
        palette_id=palette_id,
        duration_sec=meta.get("duration_sec") or al_meta.get("duration_sec"),
        lufs=measured_lufs,
        pinned_comment=item.get("pinned_comment", ""),
        mirror_url=mirror_url,
        cover_file=cover_out.name if cover_out.exists() else "",
        description=item.get("description", ""),
        core_claim=item.get("core_claim", item.get("core_phenomenon", "")),
        ending_type=item.get("ending_type", "payoff_punchline"),
        publish_window=publish_window,
    )
    (renders_dir / "release_metadata.json").write_text(
        json.dumps(rel_meta, indent=2, ensure_ascii=False),
        encoding="utf-8",
        newline="\n",
    )

    if auth_ok:
        try:
            from cloud.upload_youtube import upload_short
            vid_id, short_url = upload_short(
                video_path=video_out,
                title=rel_meta["title"],
                description=rel_meta["description"],
                tags=rel_meta["tags"],
                category_id=rel_meta["category_id"],
                privacy_status="public",
                run_id=run_id,
                pinned_comment=rel_meta.get("pinned_comment", ""),
                slot_id=effective_slot_id,
                style=chosen_style,
                topic=topic,
                publish_window=publish_window,
            )
            pub_status = "PUBLISHED"
        except HttpError as he:
            status_code = getattr(getattr(he, 'resp', None), 'status', None)
            err_str = str(he)
            if status_code == 403 and 'quotaExceeded' in err_str:
                print("\n[CRITICAL WARNING] YouTube Data API daily upload quota exceeded!")
            elif 'invalid_grant' in err_str:
                print("\n[CRITICAL WARNING] YouTube OAuth token expired or revoked. Please run get_youtube_token.py.")
            else:
                print(f"YouTube HTTP Error {status_code or 'Unknown'}: {he}")
            short_url = f"[Quota/Upload Error] {video_out.name}"
            pub_status = "PENDING_MANUAL"
        except Exception as e:
            print(f"Direct YouTube upload failed: {e}")
            short_url = f"[Upload Error] {video_out.name}"
            pub_status = "PENDING_MANUAL"
    else:
        short_url = mirror_url if mirror_url else f"[Zapier Release] {video_out.name}"
        pub_status = "RELEASE_READY_ZAPIER"
        print(f"[Stage 5] Generated SEO package renders/release_metadata.json -> {short_url}")

    rel_meta["publish_status"] = pub_status
    if vid_id:
        rel_meta["youtube_video_id"] = vid_id
    (renders_dir / "release_metadata.json").write_text(
        json.dumps(rel_meta, indent=2, ensure_ascii=False),
        encoding="utf-8",
        newline="\n",
    )

    gh_output = os.environ.get("GITHUB_OUTPUT")
    if gh_output:
        try:
            with open(gh_output, "a", encoding="utf-8") as gh_f:
                gh_f.write(f"publish_status={pub_status}\n")
                if vid_id:
                    gh_f.write(f"youtube_video_id={vid_id}\n")
        except Exception as oe:
            print(f"[GitHub Output Notice] Could not write GITHUB_OUTPUT: {oe}")

    stage_metrics['YouTube / Release Handoff'] = round(time.time() - t0, 2)

    # 6. Record Publication in Persistent State and _published.md
    state_mgr.record_publication(
        run_id=run_id,
        topic=topic,
        title=title,
        video_hash=video_hash,
        youtube_id=vid_id or ("zapier-release" if pub_status == "RELEASE_READY_ZAPIER" else "pending"),
        short_url=short_url,
        slot_id=effective_slot_id,
        status=pub_status,
        concept_key=item.get("concept_key", ""),
        core_phenomenon=item.get("core_phenomenon", ""),
        style=chosen_style,
        publish_window=publish_window,
    )

    today = datetime.now().strftime("%Y-%m-%d")
    log_line = f"| {today} | {topic} | {chosen_style} | {title} | {short_url} |\n"
    with open(state_mgr.published_file, 'a', encoding='utf-8') as f:
        f.write(log_line)

    total_time = round(time.time() - t_pipeline_start, 2)

    # 7. Write GitHub Step Summary
    write_step_summary(
        title=title,
        slot_info=effective_slot_info,
        topic=topic,
        style=chosen_style,
        video_name=video_out.name,
        short_url=short_url,
        stage_metrics=stage_metrics,
        total_time=total_time,
        run_id=run_id,
        runway=runway,
    )

    print("\n" + "=" * 60)
    print(f" 2x-DAILY AUTONOMOUS RUN COMPLETE! ({publish_window})")
    print(f" Published: {title}")
    print(f" Genre:     {effective_slot_info['name']}")
    print(f" Output:    {video_out.name}")
    print(f" URL:       {short_url}")
    print(f" Run ID:    {run_id}")
    print("-" * 60)
    print(" Execution Stage Telemetry:")
    for stage, dur in stage_metrics.items():
        print(f"   • {stage:<24}: {dur:>6.2f}s")
    print(f"   • {'TOTAL TIME':<24}: {total_time:>6.2f}s")
    print("=" * 60)


if __name__ == '__main__':
    main()
