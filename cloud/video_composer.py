#!/usr/bin/env python3
"""MoviePy v2 NLE Cut Composer & Finishing Pipeline for AutoShort.

Combines overlapping Anidoodle-choreographed shot clips from `tools/render_cuts.mjs`
into a broadcast-grade 9:16 MP4 with optical directional whip-slides, scale-through
zoom push-ins, Anidoodle-style ink bloom wipes, subtle center-focus vignette,
and frame-locked mastered audio (`data/mix.wav`).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image


def _cubic_inout(u: float) -> float:
    u = max(0.0, min(1.0, float(u)))
    return 4.0 * u * u * u if u < 0.5 else 1.0 - math.pow(-2.0 * u + 2.0, 3) / 2.0


def plan_nle_timeline(
    cuts: List[Dict[str, Any]],
    total_dur: float,
    fps: int = 30,
) -> Dict[str, Any]:
    """Computes zero-drift body segments and overlapping transition windows.

    Every timestamp `t` in `[0, total_dur]` is covered consecutively:
      body_0 -> trans_0 -> body_1 -> trans_1 -> ... -> body_{N-1}
    Because `t` never resets across transitions, audio/lip sync and captions keep 0ms drift.
    """
    if not cuts:
        raise ValueError("Cannot plan NLE timeline with empty cuts list.")

    total_frames = max(1, int(round(total_dur * fps)))
    aligned_dur = round(total_frames / fps, 5)
    n = len(cuts)

    transitions: List[Optional[Dict[str, Any]]] = []
    for idx in range(n - 1):
        cur = cuts[idx]
        nxt = cuts[idx + 1]
        cut_t = float(cur["end"])
        cur_start = float(cur["start"])
        nxt_end = float(nxt["end"])

        cur_render_end = float(cur.get("actual_render_end", cur.get("render_end", cut_t)))
        nxt_render_start = float(nxt.get("actual_render_start", nxt.get("render_start", cut_t)))

        avail_post = max(0.0, cur_render_end - cut_t)
        avail_pre = max(0.0, cut_t - nxt_render_start)
        # Do not consume more than 35% of either adjacent shot's canonical body
        max_pre = min(avail_pre, max(0.0, (cut_t - cur_start) * 0.35))
        max_post = min(avail_post, max(0.0, (nxt_end - cut_t) * 0.35))

        ctype = str(nxt.get("cut_type") or "whip_slide")
        target_half = 0.10 if ctype == "ink_bloom" else 0.08
        pre_w = min(target_half, max_pre)
        post_w = min(target_half, max_post)
        t0 = round(int(round(max(0.0, cut_t - pre_w) * fps)) / fps, 5)
        t1 = round(int(round(min(aligned_dur, cut_t + post_w) * fps)) / fps, 5)

        if t1 - t0 >= (2.0 / fps):
            transitions.append({
                "seam_index": idx,
                "t_start": t0,
                "t_end": t1,
                "duration": round(t1 - t0, 5),
                "cut_type": ctype,
                "direction": str(nxt.get("direction") or ("left" if idx % 2 == 0 else "right")),
                "out_idx": idx,
                "in_idx": idx + 1,
            })
        else:
            transitions.append(None)

    segments: List[Dict[str, Any]] = []
    cursor = 0.0
    for idx in range(n):
        tr_out = transitions[idx] if idx < len(transitions) else None
        body_end = tr_out["t_start"] if tr_out is not None else aligned_dur
        if body_end > cursor + (0.5 / fps):
            segments.append({
                "kind": "body",
                "clip_idx": idx,
                "t_start": round(cursor, 5),
                "t_end": round(body_end, 5),
                "duration": round(body_end - cursor, 5),
            })
            cursor = body_end
        if tr_out is not None:
            tr_start = max(cursor, tr_out["t_start"])
            tr_end = max(tr_start, tr_out["t_end"])
            if tr_end > tr_start + (0.5 / fps):
                seg = dict(tr_out)
                seg["kind"] = "transition"
                seg["t_start"] = round(tr_start, 5)
                seg["t_end"] = round(tr_end, 5)
                seg["duration"] = round(tr_end - tr_start, 5)
                segments.append(seg)
                cursor = tr_end

    if cursor < aligned_dur - (0.5 / fps):
        segments.append({
            "kind": "body",
            "clip_idx": n - 1,
            "t_start": round(cursor, 5),
            "t_end": round(aligned_dur, 5),
            "duration": round(aligned_dur - cursor, 5),
        })

    return {
        "fps": fps,
        "total_duration": aligned_dur,
        "segments": segments,
    }


def _directional_blur(arr: np.ndarray, direction: str, strength: int) -> np.ndarray:
    """Fast 3-tap directional motion blur kernel along slide axis."""
    if strength < 2:
        return arr
    axis = 1 if direction in ("left", "right") else 0
    s1 = np.roll(arr, strength, axis=axis)
    s2 = np.roll(arr, -strength, axis=axis)
    return ((arr.astype(np.uint16) * 2 + s1.astype(np.uint16) + s2.astype(np.uint16)) >> 2).astype(np.uint8)


def _transition_whip_slide(
    frame_out: np.ndarray,
    frame_in: np.ndarray,
    u: float,
    direction: str = "left",
) -> np.ndarray:
    """Cubic whip-pan push transition with directional velocity motion blur."""
    h, w, _ = frame_out.shape
    e = _cubic_inout(u)
    vel = math.sin(math.pi * max(0.0, min(1.0, u)))
    blur_px = int(round(6.0 * vel))
    fo = _directional_blur(frame_out, direction, blur_px)
    fi = _directional_blur(frame_in, direction, blur_px)

    out = np.empty_like(fo)
    if direction == "left":
        dx = int(round(e * w))
        if dx <= 0:
            return fo
        if dx >= w:
            return fi
        out[:, :w - dx] = fo[:, dx:]
        out[:, w - dx:] = fi[:, :dx]
    elif direction == "right":
        dx = int(round(e * w))
        if dx <= 0:
            return fo
        if dx >= w:
            return fi
        out[:, :dx] = fi[:, w - dx:]
        out[:, dx:] = fo[:, :w - dx]
    elif direction == "up":
        dy = int(round(e * h))
        if dy <= 0:
            return fo
        if dy >= h:
            return fi
        out[:h - dy, :] = fo[dy:, :]
        out[h - dy:, :] = fi[:dy, :]
    else:  # down
        dy = int(round(e * h))
        if dy <= 0:
            return fo
        if dy >= h:
            return fi
        out[:dy, :] = fi[h - dy:, :]
        out[dy:, :] = fo[:h - dy, :]
    return out


def _zoom_crop(frame: np.ndarray, zoom_factor: float, cx_frac: float = 0.44, cy_frac: float = 0.42) -> np.ndarray:
    """Fast Pillow crop-and-scale zoom centered near the editorial visual anchor."""
    if abs(zoom_factor - 1.0) < 1e-3:
        return frame
    h, w, _ = frame.shape
    cw = max(16, int(round(w / zoom_factor)))
    ch = max(16, int(round(h / zoom_factor)))
    cx = int(round(w * cx_frac))
    cy = int(round(h * cy_frac))
    x0 = max(0, min(w - cw, cx - cw // 2))
    y0 = max(0, min(h - ch, cy - ch // 2))
    pil_crop = Image.fromarray(frame[y0:y0 + ch, x0:x0 + cw])
    return np.asarray(pil_crop.resize((w, h), Image.Resampling.BILINEAR))


def _transition_zoom_push(frame_out: np.ndarray, frame_in: np.ndarray, u: float) -> np.ndarray:
    """Registered scale-through push-in cross-zoom confined to stage band so HUD/captions stay locked."""
    h, w, _ = frame_out.shape
    e = _cubic_inout(u)
    y0 = int(round(h * (326.0 / 1920.0)))
    y1 = int(round(h * (960.0 / 1920.0)))
    if y1 - y0 < 64:
        z_out = _zoom_crop(frame_out, 1.0 + 0.13 * e)
        z_in = _zoom_crop(frame_in, 1.0 + 0.06 * (1.0 - e))
        return ((z_out.astype(np.float32) * (1.0 - e)) + (z_in.astype(np.float32) * e)).astype(np.uint8)

    out_stage = _zoom_crop(frame_out[y0:y1], 1.0 + 0.14 * e, cx_frac=0.44, cy_frac=0.48)
    in_stage = _zoom_crop(frame_in[y0:y1], 1.0 + 0.06 * (1.0 - e), cx_frac=0.44, cy_frac=0.48)
    comp = frame_in.copy()
    comp[y0:y1] = ((out_stage.astype(np.float32) * (1.0 - e)) + (in_stage.astype(np.float32) * e)).astype(np.uint8)
    return comp


_BLOOM_GRID_CACHE: Dict[Tuple[int, int], np.ndarray] = {}


def _get_bloom_dist_grid(h: int, w: int) -> np.ndarray:
    gh, gw = max(32, h // 4), max(32, w // 4)
    key = (gh, gw)
    if key not in _BLOOM_GRID_CACHE:
        yy, xx = np.mgrid[0:gh, 0:gw]
        # Normalized elliptical distance centered on stage visual anchor (0.44 W, 0.36 H)
        nx = (xx / max(1, gw - 1)) - 0.44
        ny = ((yy / max(1, gh - 1)) - 0.36) * (h / max(1.0, float(w)))
        _BLOOM_GRID_CACHE[key] = np.sqrt(nx * nx + ny * ny).astype(np.float32)
    return _BLOOM_GRID_CACHE[key]


def _transition_ink_bloom(frame_out: np.ndarray, frame_in: np.ndarray, u: float) -> np.ndarray:
    """Anidoodle morph-style expanding soft-feathered aperture bloom with subtle accent rim."""
    h, w, _ = frame_out.shape
    e = _cubic_inout(u)
    dist = _get_bloom_dist_grid(h, w)
    max_r = 1.48
    rad = 0.03 + e * max_r
    feather = 0.075
    mask_small = np.clip((rad - dist) / feather + 0.5, 0.0, 1.0)
    mask_full = np.asarray(
        Image.fromarray((mask_small * 255.0).astype(np.uint8)).resize((w, h), Image.Resampling.BILINEAR)
    ).astype(np.float32)[:, :, None] / 255.0

    # Subtle glowing ring accent along active expansion edge
    edge_band = np.clip(1.0 - np.abs(mask_full - 0.5) * 4.5, 0.0, 1.0) * math.sin(math.pi * max(0.0, min(1.0, u)))
    blended = frame_out.astype(np.float32) * (1.0 - mask_full) + frame_in.astype(np.float32) * mask_full
    rim_color = np.array([0.0, 212.0, 255.0], dtype=np.float32)  # Cyan #00D4FF
    blended = blended * (1.0 - 0.28 * edge_band) + rim_color * (0.28 * edge_band)
    return np.clip(blended, 0, 255).astype(np.uint8)


_VIGNETTE_CACHE: Dict[Tuple[int, int], np.ndarray] = {}


def _get_vignette_mask(h: int, w: int, edge_strength: float = 0.08) -> np.ndarray:
    key = (h, w)
    if key not in _VIGNETTE_CACHE:
        y = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
        x = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
        r2 = np.clip((x * x + y * y) * 0.5, 0.0, 1.0)
        mult = (1.0 - edge_strength * (r2 ** 1.6))[:, :, None]
        _VIGNETTE_CACHE[key] = mult
    return _VIGNETTE_CACHE[key]


def compose_short_with_moviepy(
    proj_dir: Path,
    out_mp4: Path,
    manifest_path: Optional[Path] = None,
    vignette_strength: float = 0.07,
) -> Dict[str, Any]:
    """Stitches overlapping Chrome cut clips into a mastered MP4 via MoviePy v2."""
    from moviepy import AudioFileClip, VideoClip, VideoFileClip, concatenate_videoclips

    proj_dir = Path(proj_dir)
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    m_path = Path(manifest_path) if manifest_path else (proj_dir / "renders" / "cuts" / "manifest.json")
    if not m_path.exists():
        raise FileNotFoundError(f"Missing cut manifest: {m_path}")

    manifest = json.loads(m_path.read_text(encoding="utf-8"))
    cuts = manifest.get("cuts", [])
    fps = int(manifest.get("fps", 30))
    total_dur = float(manifest.get("total_duration", 0.0))
    if not cuts or total_dur <= 0.0:
        raise ValueError("Invalid manifest cuts or total_duration.")

    timeline = plan_nle_timeline(cuts, total_dur=total_dur, fps=fps)
    opened_clips: List[VideoFileClip] = []
    audio_clip: Optional[AudioFileClip] = None
    final_clip = None

    try:
        for cut in cuts:
            cp = proj_dir / cut["clip_file"]
            if not cp.exists():
                raise FileNotFoundError(f"Missing Chrome cut clip: {cp}")
            opened_clips.append(VideoFileClip(str(cp), audio=False))

        w, h = opened_clips[0].size
        vig = _get_vignette_mask(h, w, edge_strength=vignette_strength) if vignette_strength > 0 else None

        def _sample_clip(clip_idx: int, global_t: float) -> np.ndarray:
            cmeta = cuts[clip_idx]
            rs = float(cmeta.get("actual_render_start", cmeta.get("render_start", 0.0)))
            clip = opened_clips[clip_idx]
            max_local = max(0.0, float(clip.duration or 0.0) - (1.0 / (fps * 2.0)))
            lt = max(0.0, min(max_local, global_t - rs))
            return clip.get_frame(lt)

        subclips: List[VideoClip] = []
        transition_counts: Dict[str, int] = {}

        for seg in timeline["segments"]:
            t0 = float(seg["t_start"])
            dur = float(seg["duration"])
            if seg["kind"] == "body":
                cidx = int(seg["clip_idx"])

                def _make_body(local_t: float, _cidx: int = cidx, _t0: float = t0) -> np.ndarray:
                    fr = _sample_clip(_cidx, _t0 + local_t)
                    if vig is not None:
                        return np.clip(fr.astype(np.float32) * vig, 0, 255).astype(np.uint8)
                    return fr

                subclips.append(VideoClip(frame_function=_make_body, duration=dur).with_fps(fps))
            else:
                out_i = int(seg["out_idx"])
                in_i = int(seg["in_idx"])
                ctype = str(seg["cut_type"])
                cdir = str(seg["direction"])
                transition_counts[ctype] = transition_counts.get(ctype, 0) + 1

                def _make_trans(
                    local_t: float,
                    _out_i: int = out_i,
                    _in_i: int = in_i,
                    _t0: float = t0,
                    _d: float = dur,
                    _ct: str = ctype,
                    _cd: str = cdir,
                ) -> np.ndarray:
                    gt = _t0 + local_t
                    u = max(0.0, min(1.0, local_t / max(1e-5, _d)))
                    fo = _sample_clip(_out_i, gt)
                    fi = _sample_clip(_in_i, gt)
                    if _ct == "zoom_push":
                        comp = _transition_zoom_push(fo, fi, u)
                    elif _ct == "ink_bloom":
                        comp = _transition_ink_bloom(fo, fi, u)
                    else:
                        comp = _transition_whip_slide(fo, fi, u, direction=_cd)
                    if vig is not None:
                        return np.clip(comp.astype(np.float32) * vig, 0, 255).astype(np.uint8)
                    return comp

                subclips.append(VideoClip(frame_function=_make_trans, duration=dur).with_fps(fps))

        final_clip = concatenate_videoclips(subclips, method="chain")
        mix_path = proj_dir / "data" / "mix.wav"
        if mix_path.exists():
            audio_clip = AudioFileClip(str(mix_path))
            if audio_clip.duration and audio_clip.duration > final_clip.duration:
                audio_clip = audio_clip.subclipped(0, final_clip.duration)
            final_clip = final_clip.with_audio(audio_clip)

        final_clip.write_videofile(
            str(out_mp4),
            fps=fps,
            codec="libx264",
            audio_codec="aac" if audio_clip is not None else None,
            audio_bitrate="192k" if audio_clip is not None else None,
            preset="veryfast",
            ffmpeg_params=["-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
            logger=None,
        )

        return {
            "output_mp4": str(out_mp4),
            "duration_sec": round(float(final_clip.duration), 3),
            "clips_composed": len(cuts),
            "transitions": transition_counts,
            "has_audio": audio_clip is not None,
        }
    finally:
        if final_clip is not None:
            try:
                final_clip.close()
            except Exception:
                pass
        if audio_clip is not None:
            try:
                audio_clip.close()
            except Exception:
                pass
        for oc in opened_clips:
            try:
                oc.close()
            except Exception:
                pass
