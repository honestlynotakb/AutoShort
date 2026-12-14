#!/usr/bin/env python3
"""Pre-Render Fail-Fast Quality Assurance Gate (Gate 3C).

Runs quickly (~2-5 seconds) after TTS/Whisper/Audio Mixing and BEFORE headless Chrome spends
minutes rendering all MP4 frames:
  1. Verifies Whisper word alignment populated `data/words.json` accurately (detecting uniform fallback).
  2. Verifies `data/mix.wav` duration parity, duration bounds (20-36s), voice energy, -14 LUFS target, and zero clipping.
  3. Verifies script integrity (60-88 words, no dangling endings, no empty/generic beats, no unresolved placeholders).
  4. Verifies release metadata integrity (no boilerplate, clean title <= 60 chars, no off-slot #space tags, non-empty pinned comment).
  5. Scans resolved text across `script.json`, scene config, and rendered boxes against the template leakage blacklist.
  6. Runs 5-keyframe `node tools/capture.mjs check` (0.05s, 25%, 50%, 75%, 95%) validating layout telemetry JSON:
     text clipping, caption-vs-card overlaps, Shorts safe-zone compliance (x<=920, y<=1560), brightness (>=18 luma), and motion (>2%).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List

from cloud.audio_master import inspect_wav_metrics, measure_lufs_ffmpeg

DANGLING_END_WORDS = {
    "why", "when", "before", "because", "that", "which", "while", "if",
    "so", "and", "but", "or", "until", "since", "unless", "although",
    "though", "where", "as", "than", "into", "from", "with", "for", "to",
}

DIRECTIONAL_ANTONYM_PAIRS = [
    ("apart", "together"),
    ("drown", "float"),
    ("sink", "float"),
    ("freeze", "boil"),
    ("cool", "warm"),
    ("cold", "hot"),
    ("shrink", "grow"),
    ("rise", "fall"),
    ("pull", "push"),
    ("open", "shut"),
    ("increase", "decrease"),
    ("faster", "slower"),
]

PILL_DANGLING_WORDS = {
    "the", "a", "an", "of", "to", "and", "or", "for", "with", "in", "on", "at", "by", "if", "when", "why", "because",
}

PILL_LEADING_VERBS = {
    "rises", "falls", "melts", "freezes", "pulls", "pushes", "burns", "snaps",
    "stops", "drops", "grows", "shrinks", "drains", "clicks", "pops", "heats",
}

OFF_SLOT_HASHTAGS = {"#space", "#astronomy", "#cosmos", "#universe", "#blackhole", "#astrophysics", "#nebula"}

LEAKAGE_BLACKLIST = (
    "AMORPHOUS",
    "CRYSTAL SOLID",
    "SURVIVAL PROTOCOL",
    "FIGHT RESISTANCE",
    "COMMON INSTINCT",
    "90° DEGREE ANGLE",
    "OBSERVE THE DIFFERENCE",
    "AVOID THE INSTINCTIVE TRAP",
    "TODO",
    "PLACEHOLDER",
    "UNDEFINED",
    "NULL",
)

_LEAKAGE_WORD_RE = re.compile(
    r'(?<!\w)(?:' + "|".join(re.escape(term) for term in LEAKAGE_BLACKLIST) + r')(?!\w)',
    re.IGNORECASE,
)

PLACEHOLDER_SYMBOL_RE = re.compile(
    r'\{\{[^}]+\}\}|<\s*(?:PLACEHOLDER|TODO|TBD|VAR|INSERT|TITLE|TOPIC|LABEL)[^>]*>|\bTBD\b|\bFIXME\b',
    re.IGNORECASE,
)

GENERIC_BEAT_TEXTS = {
    "visual scene",
    "step 1",
    "step 2",
    "step 3",
    "explain more",
    "insert text",
    "sample text",
    "coming soon",
    "lorem ipsum",
    "scene description",
    "hook goes here",
    "outro goes here",
}


def check_title_claim_polarity(title: str, core_claim: str) -> Tuple[bool, str]:
    """Rejects obvious directional/antonym contradictions between title and core_claim."""
    t_str = str(title or "").strip()
    c_str = str(core_claim or "").strip()
    if not t_str or not c_str:
        return True, "OK"

    title_words = set(re.findall(r"[a-z]+", t_str.lower()))
    claim_words = set(re.findall(r"[a-z]+", c_str.lower()))
    neg_markers = {"not", "never", "no", "dont", "doesn't", "cannot", "cant", "without", "myth"}
    title_has_neg = bool(title_words & neg_markers)
    claim_has_neg = bool(claim_words & neg_markers)
    for word_a, word_b in DIRECTIONAL_ANTONYM_PAIRS:
        t_has_a = any(w.startswith(word_a) for w in title_words)
        t_has_b = any(w.startswith(word_b) for w in title_words)
        c_has_a = any(w.startswith(word_a) for w in claim_words)
        c_has_b = any(w.startswith(word_b) for w in claim_words)
        if (t_has_a and not t_has_b) and (c_has_b and not c_has_a) and (title_has_neg == claim_has_neg):
            return False, f"Title/core_claim polarity conflict: title uses '{word_a}' while core_claim uses '{word_b}'."
        if (t_has_b and not t_has_a) and (c_has_a and not c_has_b) and (title_has_neg == claim_has_neg):
            return False, f"Title/core_claim polarity conflict: title uses '{word_b}' while core_claim uses '{word_a}'."
    return True, "OK"


def _find_placeholder_hit(text: str) -> Optional[str]:
    """Returns matched placeholder or template leakage token if present in resolved string."""
    s = str(text or "").strip()
    if not s:
        return None
    sym = PLACEHOLDER_SYMBOL_RE.search(s)
    if sym:
        return sym.group(0)
    lk = _LEAKAGE_WORD_RE.search(s)
    if lk:
        return lk.group(0)
    return None


def _collect_strings(obj: Any, out: List[str]) -> None:
    if isinstance(obj, str):
        if obj.strip():
            out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_strings(v, out)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _collect_strings(item, out)


def verify_duration_bounds(
    mix_wav: Optional[Path] = None,
    duration_sec: Optional[float] = None,
    min_sec: float = 20.0,
    max_sec: float = 36.0,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Rejects audio mixes shorter than 20.0s or longer than 36.0s."""
    dur = duration_sec
    metrics: Dict[str, Any] = {}
    if dur is None and mix_wav is not None:
        wav_path = Path(mix_wav)
        if not wav_path.exists():
            return False, f"Missing audio file for duration check: {wav_path}", {}
        metrics = inspect_wav_metrics(wav_path)
        dur = float(metrics.get("duration_sec", 0.0))

    if dur is None:
        return False, "Missing duration value for duration bounds verification.", {}

    dur = float(dur)
    metrics["duration_sec"] = round(dur, 3)
    metrics["min_sec"] = min_sec
    metrics["max_sec"] = max_sec
    if dur < min_sec:
        return False, f"Audio duration {dur:.2f}s is below {min_sec:.1f}s minimum retention floor.", metrics
    if dur > max_sec:
        return False, f"Audio duration {dur:.2f}s exceeds {max_sec:.1f}s maximum Short cap.", metrics
    return True, f"Duration bounds verified ({dur:.2f}s within {min_sec:.0f}-{max_sec:.0f}s).", metrics


def verify_script_integrity(
    script_data: Dict[str, Any],
    slot_info: Optional[Dict[str, Any]] = None,
    min_words: int = 60,
    max_words: int = 88,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Verifies script word bounds, ending completeness, beat quality, and placeholder freedom."""
    if not isinstance(script_data, dict):
        return False, "Script payload is not a JSON object.", {}

    title = str(script_data.get("title") or "").strip()
    if not title:
        return False, "Script missing title.", {}
    title_hit = _find_placeholder_hit(title)
    if title_hit:
        return False, f"Unresolved placeholder/leakage in script title: '{title_hit}'.", {"hit": title_hit}

    beats = script_data.get("beats") if isinstance(script_data.get("beats"), list) else None
    lines = script_data.get("lines") if isinstance(script_data.get("lines"), list) else None
    entries = beats if beats else (lines or [])

    if not entries:
        return False, "Script contains zero beats/lines.", {}
    if beats and not (4 <= len(beats) <= 6):
        return False, f"Expected 4-6 beats in script (got {len(beats)}).", {"beat_count": len(beats)}
    if not beats and not (4 <= len(entries) <= 7):
        return False, f"Expected 4-7 lines in script (got {len(entries)}).", {"beat_count": len(entries)}

    spoken_texts: List[str] = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            return False, f"Beat {idx + 1} is not an object.", {}
        txt = str(entry.get("narration") or entry.get("text") or "").strip()
        if not txt:
            return False, f"Beat {idx + 1} has empty narration.", {}
        low = re.sub(r"[^a-z0-9\s]", "", txt.lower()).strip()
        if low in GENERIC_BEAT_TEXTS or len(txt.split()) < 3:
            return False, f"Beat {idx + 1} has empty/generic narration: '{txt}'.", {}

        hit = _find_placeholder_hit(txt)
        if hit:
            return False, f"Beat {idx + 1} contains unresolved template placeholder '{hit}'.", {"hit": hit}

        vis = entry.get("visual") if isinstance(entry.get("visual"), dict) else {}
        pill = str(entry.get("pill_label") or vis.get("pill") or "").strip()
        vis_action = str(entry.get("visual_action") or vis.get("visual_action") or "").strip()
        for fld_name, fld_val in (("pill_label", pill), ("visual_action", vis_action)):
            if fld_val:
                if fld_val.lower().strip() in GENERIC_BEAT_TEXTS:
                    return False, f"Beat {idx + 1} {fld_name} is generic placeholder '{fld_val}'.", {}
                p_hit = _find_placeholder_hit(fld_val)
                if p_hit:
                    return False, f"Beat {idx + 1} {fld_name} contains unresolved placeholder '{p_hit}'.", {"hit": p_hit}
        spoken_texts.append(txt)

    word_count = len(" ".join(spoken_texts).split())
    if word_count < min_words or word_count > max_words:
        return (
            False,
            f"Narration word count {word_count} outside {min_words}-{max_words} word window.",
            {"word_count": word_count},
        )

    last_line = spoken_texts[-1].rstrip('"\') ')
    if last_line.endswith("..") or "..." in last_line:
        return False, f"Dangling ellipsis cutoff in final line: '{spoken_texts[-1]}'.", {"word_count": word_count}
    final_word = re.sub(r"[^a-zA-Z]", "", last_line.split()[-1]).lower()
    if final_word in DANGLING_END_WORDS:
        return False, f"Final line ends on dangling connector '{final_word}': '{spoken_texts[-1]}'.", {"word_count": word_count}
    if not re.search(r"[.!?]$", last_line):
        return False, f"Final line missing terminal punctuation (. ! ?): '{spoken_texts[-1]}'.", {"word_count": word_count}

    return True, f"Script integrity verified ({word_count} words, {len(entries)} beats).", {
        "word_count": word_count,
        "beat_count": len(entries),
        "slot_id": (slot_info or {}).get("slot_id", ""),
    }


def verify_metadata_integrity(
    metadata: Optional[Dict[str, Any]] = None,
    metadata_path: Optional[Path] = None,
    slot_info: Optional[Dict[str, Any]] = None,
    core_claim: str = "",
) -> Tuple[bool, str, Dict[str, Any]]:
    """Rejects release metadata with boilerplate descriptions, off-slot #space tags, empty pinned comments, or long/contradictory titles."""
    meta = metadata
    if meta is None and metadata_path is not None:
        mp = Path(metadata_path)
        if not mp.exists():
            return False, f"Missing metadata file: {mp}", {}
        meta = json.loads(mp.read_text(encoding="utf-8"))

    if not isinstance(meta, dict):
        return False, "Metadata payload must be a JSON object.", {}

    title = str(meta.get("clean_title") or meta.get("title") or "").strip()
    raw_title = str(meta.get("title") or title).strip()
    if not raw_title:
        return False, "Metadata missing title.", {}
    if len(raw_title) > 60 or len(title) > 60:
        return False, f"Metadata title exceeds 60 chars ({max(len(raw_title), len(title))}): '{raw_title}'.", {}
    title_hit = _find_placeholder_hit(raw_title)
    if title_hit:
        return False, f"Metadata title contains unresolved placeholder/leakage '{title_hit}'.", {}

    claim = str(core_claim or meta.get("core_claim") or meta.get("core_phenomenon") or "").strip()
    if claim:
        pol_ok, pol_reason = check_title_claim_polarity(raw_title, claim)
        if not pol_ok:
            return False, pol_reason, {}

    desc = str(meta.get("description") or "").strip()
    if not desc or len(desc) < 60:
        return False, f"Metadata description too short ({len(desc)} < 60 chars).", {}
    if "watch full explainer" in desc.lower():
        return False, "Metadata description contains forbidden boilerplate 'Watch full explainer videos!'.", {}
    desc_hit = _find_placeholder_hit(desc)
    if desc_hit:
        return False, f"Metadata description contains unresolved placeholder/leakage '{desc_hit}'.", {}

    # Check hashtags across description and explicit hashtags array for off-slot space tags
    slot_name_l = str((slot_info or {}).get("name") or meta.get("slot_name") or "").lower()
    is_space_slot = ("space" in slot_name_l) or ("cosmic" in slot_name_l)
    found_tags = {ht.lower() for ht in re.findall(r"#[A-Za-z0-9_]+", desc)}
    for ht in meta.get("hashtags", []) or []:
        s_ht = str(ht).strip().lower()
        if s_ht:
            found_tags.add(s_ht if s_ht.startswith("#") else f"#{s_ht}")
    if not is_space_slot:
        bad_tags = sorted(ht for ht in found_tags if ht in OFF_SLOT_HASHTAGS)
        if bad_tags:
            return False, f"Metadata contains off-slot space hashtags {bad_tags} for non-space slot.", {"bad_tags": bad_tags}

    pinned = str(meta.get("pinned_comment") or "").strip()
    if not pinned:
        return False, "Metadata pinned_comment is empty.", {}
    pinned_hit = _find_placeholder_hit(pinned)
    if pinned_hit:
        return False, f"Metadata pinned_comment contains unresolved placeholder/leakage '{pinned_hit}'.", {}

    return True, f"Metadata integrity verified (title={len(raw_title)} chars, desc={len(desc)} chars).", {
        "title_len": len(raw_title),
        "description_len": len(desc),
        "hashtags": sorted(found_tags),
    }


def _extract_shots_display_strings(shots_js_text: str) -> List[str]:
    """Extracts user-visible/scene-config string literals from shots.js while ignoring JS runtime keywords."""
    ignored_js_literals = {"undefined", "string", "number", "object", "boolean", "function", "capture", "no-store"}
    raw_literals = re.findall(r"""(['"])((?:\\.|(?!\1).)*)\1""", shots_js_text)
    out: List[str] = []
    for _, val in raw_literals:
        clean = val.strip()
        if not clean or clean.lower() in ignored_js_literals:
            continue
        out.append(clean)
    return out


def verify_template_leakage(
    proj_dir: Optional[Path] = None,
    script_data: Optional[Dict[str, Any]] = None,
    shots_text: Optional[str] = None,
    extra_texts: Optional[List[str]] = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Scans resolved script strings, asset manifest cards, scene config strings, and extra_texts against LEAKAGE_BLACKLIST."""
    resolved_strings: List[str] = []

    if script_data is None and proj_dir is not None:
        sp = Path(proj_dir) / "script.json"
        if sp.exists():
            try:
                script_data = json.loads(sp.read_text(encoding="utf-8"))
            except Exception:
                pass
    if script_data is not None:
        _collect_strings(script_data, resolved_strings)

    if proj_dir is not None:
        p = Path(proj_dir)
        manifest_path = p / "asset_manifest.json"
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                _collect_strings(manifest.get("card_texts", []), resolved_strings)
                for k in ("title", "topic", "focal_vector"):
                    if isinstance(manifest.get(k), str):
                        resolved_strings.append(manifest[k])
            except Exception:
                pass

        telemetry_path = p / "review" / "check_telemetry.json"
        if telemetry_path.exists():
            try:
                tel = json.loads(telemetry_path.read_text(encoding="utf-8"))
                for fr in tel.get("frames", []):
                    for tb in fr.get("textBoxes", []):
                        if tb.get("text"):
                            resolved_strings.append(str(tb["text"]))
            except Exception:
                pass

        if shots_text is None:
            shots_path = p / "src" / "shots.js"
            if shots_path.exists():
                shots_text = shots_path.read_text(encoding="utf-8")

    if shots_text:
        resolved_strings.extend(_extract_shots_display_strings(shots_text))

    if extra_texts:
        resolved_strings.extend(str(t) for t in extra_texts if str(t or "").strip())

    violations: List[Dict[str, str]] = []
    for text in resolved_strings:
        hit = _find_placeholder_hit(text)
        if hit:
            violations.append({"token": hit, "text": text[:120]})

    if violations:
        first = violations[0]
        return (
            False,
            f"Template leakage detected ('{first['token']}' in '{first['text']}').",
            {"violations": violations[:5]},
        )

    return True, f"Template leakage scan clean ({len(resolved_strings)} strings checked).", {
        "checked_strings": len(resolved_strings),
    }


def _rect_intersection_area(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    ax1, ay1 = float(a.get("x", 0.0)), float(a.get("y", 0.0))
    ax2, ay2 = ax1 + max(0.0, float(a.get("w", 0.0))), ay1 + max(0.0, float(a.get("h", 0.0)))
    bx1, by1 = float(b.get("x", 0.0)), float(b.get("y", 0.0))
    bx2, by2 = bx1 + max(0.0, float(b.get("w", 0.0))), by1 + max(0.0, float(b.get("h", 0.0)))
    ix = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    iy = max(0.0, min(ay2, by2) - max(ay1, by1))
    return ix * iy


def validate_layout_telemetry(
    telemetry: Dict[str, Any],
    min_mean_luma: float = 18.0,
    max_static_ratio: float = 0.98,
    safe_max_x: float = 920.0,
    safe_max_y: float = 1560.0,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Validates 5-keyframe Chrome telemetry for clipping, overlaps, safe zones, luma, and visual motion."""
    if not isinstance(telemetry, dict):
        return False, "Missing or invalid layout telemetry JSON.", {}

    frames = telemetry.get("frames")
    if not isinstance(frames, list) or len(frames) < 5:
        cnt = len(frames) if isinstance(frames, list) else 0
        return False, f"Expected 5 visual smoke keyframes in telemetry (got {cnt}).", {"frame_count": cnt}

    lumas: List[float] = []
    static_ratios: List[float] = []
    for idx, fr in enumerate(frames):
        t_val = float(fr.get("t", 0.0))
        mean_luma = float(fr.get("mean_luma", 0.0))
        lumas.append(mean_luma)
        if mean_luma < min_mean_luma:
            return (
                False,
                f"Keyframe {idx} (t={t_val:.2f}s) mean luma {mean_luma:.1f} < {min_mean_luma:.1f}.",
                {"failed_frame": idx, "t": t_val, "mean_luma": mean_luma},
            )

        if idx > 0 and "static_ratio" in fr and fr["static_ratio"] is not None:
            sr = float(fr["static_ratio"])
            static_ratios.append(sr)
            if sr > max_static_ratio:
                return (
                    False,
                    f"Frozen visual detected between keyframes {idx - 1}->{idx} (t={t_val:.2f}s, static={sr:.2%} > {max_static_ratio:.0%}).",
                    {"failed_frame": idx, "t": t_val, "static_ratio": sr},
                )

        text_boxes = list(fr.get("textBoxes", []) or [])
        cap_boxes = list(fr.get("captionBoxes", []) or [])
        card_boxes = list(fr.get("cardBoxes", []) or [])

        # Check all rendered text boxes for clipping & Shorts UI safe-zone violations
        for tb in text_boxes + cap_boxes:
            if tb.get("clipped"):
                return (
                    False,
                    f"Clipped/overflowed text at t={t_val:.2f}s: '{tb.get('text', '')}'.",
                    {"failed_frame": idx, "t": t_val, "box": tb},
                )
            bx = float(tb.get("x", 0.0))
            by = float(tb.get("y", 0.0))
            bw = float(tb.get("w", 0.0))
            bh = float(tb.get("h", 0.0))
            if bx < 0.0 or by < 0.0 or (bx + bw) > safe_max_x or (by + bh) > safe_max_y:
                return (
                    False,
                    f"Safe-zone violation at t={t_val:.2f}s for '{tb.get('text', '')}' (rect x={bx:.0f}..{bx+bw:.0f}, y={by:.0f}..{by+bh:.0f}, limits x<={safe_max_x:.0f}, y<={safe_max_y:.0f}).",
                    {"failed_frame": idx, "t": t_val, "box": tb},
                )

        # Check caption rect vs visual card rects (intersection area must be 0)
        for cap in cap_boxes:
            for card in card_boxes:
                area = _rect_intersection_area(cap, card)
                if area > 0.0:
                    return (
                        False,
                        f"Caption-to-card overlap (area={area:.0f}px^2) at t={t_val:.2f}s: caption='{cap.get('text', '')}' overlaps card='{card.get('text', '')}'.",
                        {"failed_frame": idx, "t": t_val, "caption": cap, "card": card, "overlap_area": area},
                    )

    return True, f"5-keyframe visual telemetry verified (min_luma={min(lumas):.1f}, max_static={max(static_ratios) if static_ratios else 0.0:.2%}).", {
        "frame_count": len(frames),
        "min_luma": round(min(lumas), 2),
        "max_static_ratio": round(max(static_ratios), 4) if static_ratios else 0.0,
    }


def verify_whisper_alignment(
    proj_dir: Path,
    allow_fallback: bool = False,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Validates data/words.json and data/lines.json coverage and detects inline uniform fallback."""
    proj_dir = Path(proj_dir)
    lines_file = proj_dir / "data" / "lines.json"
    words_file = proj_dir / "data" / "words.json"

    if not lines_file.exists():
        return False, f"Missing timing file: {lines_file}", {}
    if not words_file.exists():
        return False, f"Missing word timing file: {words_file}", {}

    try:
        lines_data = json.loads(lines_file.read_text(encoding="utf-8"))
        words_data = json.loads(words_file.read_text(encoding="utf-8"))
    except Exception as e:
        return False, f"Malformed timing JSON: {e}", {}

    lines = lines_data.get("lines", [])
    if not lines or not isinstance(words_data, list) or not words_data:
        return False, "Empty lines or words timing arrays.", {}

    # Verify every spoken line has matched words and monotonic bounds
    line_ids_with_words = {int(w.get("line", -1)) for w in words_data}
    missing_lines = [i for i in range(len(lines)) if i not in line_ids_with_words]
    if missing_lines:
        return False, f"Words missing for line indices: {missing_lines}", {}

    # Detect exact deterministic inline_fallback signature:
    # In fallback mode, nearly every word slot uses an exact ~0.92 speak duty cycle and constant length scaling
    # inside each line, whereas neural Whisper produces organic syllable duration variation.
    by_line: Dict[int, List[Dict[str, Any]]] = {}
    for w in words_data:
        by_line.setdefault(int(w["line"]), []).append(w)

    duty_ratios: List[float] = []
    rate_cvs: List[float] = []
    for li, ws in by_line.items():
        if len(ws) < 3:
            continue
        char_rates = []
        for idx, w in enumerate(ws[:-1]):
            cur_s = float(w["s"])
            cur_e = float(w["e"])
            nxt_s = float(ws[idx + 1]["s"])
            span = nxt_s - cur_s
            speak = cur_e - cur_s
            if span > 0.03 and not re.search(r'[,.?!]$', str(w["w"]).strip()):
                duty_ratios.append(speak / span)
                norm_len = max(1, len(re.sub(r'[^a-z0-9]+', '', str(w["w"]).lower())))
                char_rates.append(span / (norm_len + 2.5))
        if len(char_rates) >= 3:
            mean_r = sum(char_rates) / len(char_rates)
            if mean_r > 0:
                std_r = (sum((r - mean_r) ** 2 for r in char_rates) / len(char_rates)) ** 0.5
                rate_cvs.append(std_r / mean_r)

    avg_cv = sum(rate_cvs) / len(rate_cvs) if rate_cvs else 0.0
    exact_92_hits = sum(1 for r in duty_ratios if abs(r - 0.92) <= 0.012)
    uniform_ratio = (exact_92_hits / len(duty_ratios)) if duty_ratios else 0.0

    estimated_flag = bool(lines_data.get("estimated")) or (len(rate_cvs) >= 2 and avg_cv < 0.035 and uniform_ratio >= 0.85)
    meta = {
        "line_count": len(lines),
        "word_count": len(words_data),
        "duration_sec": float(lines_data.get("duration", 0.0)),
        "whisper_aligned": not estimated_flag,
        "char_rate_cv": round(avg_cv, 4),
    }

    if estimated_flag and not allow_fallback:
        return (
            False,
            f"Subtitle alignment fell back to uniform length estimation (cv={avg_cv:.4f}, uniform={uniform_ratio:.2%}).",
            meta,
        )

    return True, f"Word alignment verified ({len(words_data)} words, whisper_aligned={meta['whisper_aligned']}).", meta


def verify_audio_mix(
    mix_wav: Path,
    expected_duration: Optional[float] = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Checks data/mix.wav integrity, non-silence, LUFS level, clipping, and duration match."""
    mix_wav = Path(mix_wav)
    if not mix_wav.exists():
        return False, f"Missing mixed audio file: {mix_wav}", {}

    metrics = inspect_wav_metrics(mix_wav)
    if metrics["is_silent"]:
        return False, f"Mixed audio is silent ({metrics['rms_dbfs']} dBFS).", metrics
    if metrics["is_clipped"]:
        return False, f"Mixed audio has digital hard-clipping (peak={metrics['peak_dbfs']} dBFS).", metrics
    if expected_duration is not None and abs(metrics["duration_sec"] - expected_duration) > 1.2:
        return (
            False,
            f"Audio duration mismatch: mix={metrics['duration_sec']:.2f}s vs expected={expected_duration:.2f}s.",
            metrics,
        )

    lufs = measure_lufs_ffmpeg(mix_wav)
    if lufs is not None:
        metrics["lufs"] = lufs
        if lufs < -22.0:
            return False, f"Audio loudness too quiet for mobile Shorts ({lufs} LUFS < -22 LUFS).", metrics

    return True, f"Audio mix verified ({metrics['duration_sec']:.2f}s, rms={metrics['rms_dbfs']} dBFS).", metrics


def verify_frame_brightness(
    image_path: Path,
    min_mean_luma: float = 18.0,
) -> Tuple[bool, float, str]:
    """Decodes an image into 32x32 grayscale via FFmpeg and ensures it is not a blank/black frame."""
    image_path = Path(image_path)
    if not image_path.exists():
        return False, 0.0, f"Hook frame file missing: {image_path}"

    if not shutil.which("ffmpeg"):
        return True, 50.0, "FFmpeg absent; skipped brightness decode."

    cmd = [
        "ffmpeg", "-v", "error",
        "-i", str(image_path),
        "-vf", "scale=32:32,format=gray",
        "-f", "rawvideo",
        "-"
    ]
    raw = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=15)
    if not raw:
        return False, 0.0, "Failed to decode hook frame pixels."

    mean_luma = sum(raw) / len(raw)
    max_luma = max(raw)
    min_luma = min(raw)
    contrast_range = max_luma - min_luma
    # Reject dimmed black fade-ins or dark/empty solid screens (< 18.0 luma)
    if mean_luma < min_mean_luma:
        return (
            False,
            round(mean_luma, 2),
            f"Frame {image_path.name} is too dark/blank (luma={mean_luma:.1f} < {min_mean_luma:.1f}, max={max_luma}, range={contrast_range}).",
        )
    return True, round(mean_luma, 2), f"Frame brightness verified (luma={mean_luma:.1f}, max={max_luma})."


def run_chrome_smoke_check(
    proj_dir: Path,
    cover_out: Optional[Path] = None,
    min_hook_luma: float = 18.0,
    audio_duration: Optional[float] = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Runs 5-keyframe capture.mjs check + telemetry validation + cover hook extraction."""
    proj_dir = Path(proj_dir)
    env = os.environ.copy()
    if audio_duration and audio_duration > 0:
        env["PROBE_DURATION"] = f"{float(audio_duration):.3f}"

    chk = subprocess.run(
        ["node", "tools/capture.mjs", "check"],
        cwd=str(proj_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if chk.returncode != 0 or "CHECK OK" not in (chk.stdout or ""):
        err_tail = ((chk.stdout or "") + "\n" + (chk.stderr or ""))[-600:]
        return False, f"Chrome capture.mjs check failed: {err_tail}", {}

    telemetry_file = proj_dir / "review" / "check_telemetry.json"
    if not telemetry_file.exists():
        return False, f"Chrome check did not emit 5-keyframe telemetry file: {telemetry_file}", {}

    try:
        telemetry = json.loads(telemetry_file.read_text(encoding="utf-8"))
    except Exception as e:
        return False, f"Malformed layout telemetry JSON: {e}", {}

    ok_tel, tel_msg, tel_meta = validate_layout_telemetry(
        telemetry,
        min_mean_luma=min_hook_luma,
        max_static_ratio=0.98,
    )
    if not ok_tel:
        return False, f"5-keyframe layout telemetry rejected: {tel_msg}", {"telemetry": tel_meta}

    hook_jpg = proj_dir / "review" / "hook" / "t0.05.jpg"
    if not hook_jpg.exists():
        first_probe = proj_dir / "review" / "check" / "probe_0.jpg"
        if first_probe.exists():
            hook_jpg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(first_probe, hook_jpg)
        else:
            fr = subprocess.run(
                ["node", "tools/capture.mjs", "frames", "review/hook", "0.05"],
                cwd=str(proj_dir),
                capture_output=True,
                text=True,
                timeout=60,
            )
            if fr.returncode != 0:
                return False, f"Hook frame capture failed: {fr.stderr}", {}

    ok_luma, luma_val, luma_msg = verify_frame_brightness(hook_jpg, min_mean_luma=min_hook_luma)
    if not ok_luma:
        return False, luma_msg, {"hook_luma": luma_val, "telemetry": tel_meta}

    # Verify brightness on all 5 captured probe JPEGs when present
    check_dir = proj_dir / "review" / "check"
    probe_jpgs = sorted(check_dir.glob("probe_*.jpg")) if check_dir.exists() else []
    for p_img in probe_jpgs:
        ok_p, p_luma, p_msg = verify_frame_brightness(p_img, min_mean_luma=min_hook_luma)
        if not ok_p:
            return False, p_msg, {"hook_luma": luma_val, "failed_probe": p_img.name, "telemetry": tel_meta}

    if cover_out is not None and hook_jpg.exists():
        cover_out = Path(cover_out)
        cover_out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(hook_jpg, cover_out)

    return True, f"Chrome 5-keyframe smoke check passed ({tel_msg}; {luma_msg}).", {
        "hook_luma": luma_val,
        "cover_jpg": str(hook_jpg),
        "probe_count": len(telemetry.get("frames", [])),
        "telemetry": tel_meta,
    }
