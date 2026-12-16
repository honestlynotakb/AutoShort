#!/usr/bin/env python3
"""TED-Ed x Life Noggin Unified Sprite-Composited 2D Engine ('editorial-kit').

Combines:
- Pre-sliced transparent sprites from assets/kit/sprites/*.png (Host, Reactions, FX, Pillar props, Storyboards)
- Locked Style Bible palettes alternating Deep Midnight Navy (#0F172A) & Warm Editorial Parchment (#F5F2EB)
- Subtle 5% matte paper-grain texture overlay + continuous micro-camera drift (100%->105%)
- Fast 1.5-2.2s Shorts cut rhythm via Wd() mid-line sub-cuts + 8-frame snap-pop overshoot entrances
- Strict Shorts safe-zone framing (x<=920, y<=1560) clear of bottom-third word-synced captions (y=1180..1460)
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cloud.asset_guard import check_boilerplate_cards, compute_asset_seed, compute_text_sha256, normalize_card_text
from cloud.anidoodle_canvas import generate_anidoodle_fx_js, select_anidoodle_texture_style
from cloud.kit_library import (
    get_sprite_path,
    resolve_beat_assets,
    select_backdrop_for_topic,
    select_topic_storyboard_set,
)
from cloud.visual_engine_2d import (
    SKILL_DIR,
    _clean_short_phrase,
    _extract_focus_word,
    _extract_line_pill,
    _extract_split_from_line,
    _extract_stat_from_line,
    _select_sfx_cue,
    _vector_draw_call,
    build_music_config,
    detect_topic_focal_vector,
    detect_topic_theme,
    generate_kit2d_js,
    generate_mix_py,
)

# Locked TED-Ed x Life Noggin Color Palettes (alternating dark navy & warm parchment)
EDITORIAL_PALETTES: List[Dict[str, Any]] = [
    {
        "id": "editorial_navy",
        "is_light": False,
        "bg": "#0F172A",
        "card": "#1E293B",
        "primary": "#00D4FF",
        "secondary": "#FFB800",
        "accent": "#10B981",
        "danger": "#FF4D5A",
        "ink": "#FFFFFF",
        "outline": "#1E293B",
        "subtext": "#94A3B8",
        "on_primary": "#0F172A",
    },
    {
        "id": "editorial_parchment",
        "is_light": True,
        "bg": "#F5F2EB",
        "card": "#FFFFFF",
        "primary": "#0F172A",
        "secondary": "#00D4FF",
        "accent": "#FFB800",
        "danger": "#FF4D5A",
        "ink": "#1E293B",
        "outline": "#1E293B",
        "subtext": "#475569",
        "on_primary": "#FFFFFF",
    },
    {
        "id": "editorial_slate",
        "is_light": False,
        "bg": "#131D35",
        "card": "#1E293B",
        "primary": "#00D4FF",
        "secondary": "#10B981",
        "accent": "#FFB800",
        "danger": "#FF4D5A",
        "ink": "#FFFFFF",
        "outline": "#0F172A",
        "subtext": "#CBD5E1",
        "on_primary": "#0F172A",
    },
    {
        "id": "editorial_ivory",
        "is_light": True,
        "bg": "#FAF6EE",
        "card": "#FFFFFF",
        "primary": "#1E293B",
        "secondary": "#FFB800",
        "accent": "#00D4FF",
        "danger": "#FF4D5A",
        "ink": "#0F172A",
        "outline": "#1E293B",
        "subtext": "#475569",
        "on_primary": "#FFFFFF",
    },
]

EDITORIAL_BG_MODES = ["CLEAN_GRID", "BLUEPRINT", "CONTOURS"]


def pick_editorial_palette(
    theme_name: str,
    recent_palette_ids: List[str],
    variant_offset: int = 0,
) -> Dict[str, Any]:
    """Selects a Style Bible palette alternating dark navy and warm parchment, avoiding recent repeats."""
    last_id = recent_palette_ids[-1] if recent_palette_ids else ""
    prefer_dark = theme_name in ("SURVIVAL_TACTICAL", "COSMIC_SPACE")
    if last_id in ("editorial_navy", "editorial_slate"):
        prefer_dark = False
    elif last_id in ("editorial_parchment", "editorial_ivory"):
        prefer_dark = True

    ordered = [p for p in EDITORIAL_PALETTES if (not p["is_light"]) == prefer_dark] + [
        p for p in EDITORIAL_PALETTES if (not p["is_light"]) != prefer_dark
    ]
    available = [p for p in ordered if p["id"] not in recent_palette_ids]
    pool = available if available else ordered
    return pool[variant_offset % len(pool)]


def generate_kit_editorial_js(palette: Dict[str, Any]) -> str:
    """Generates src/core/kit_editorial.js combining kit2d vectors with sprite/paper-grain compositors."""
    base_kit2d = generate_kit2d_js(palette)
    is_light_js = "true" if palette.get("is_light") else "false"

    sprite_addon = f"""
// ═══════════════════════ EDITORIAL KIT SPRITE & GRAIN COMPOSITOR ═══════════════════════
export const SPRITES = Object.create(null);
let _grainPattern = null;

export async function loadEditorialSprites(spriteMap) {{
  if (!spriteMap || typeof Image === 'undefined') return;
  const entries = Object.entries(spriteMap);
  await Promise.all(entries.map(([id, relPath]) => new Promise((resolve) => {{
    const img = new Image();
    img.onload = () => {{ SPRITES[id] = img; resolve(); }};
    img.onerror = () => resolve();
    img.src = relPath;
  }})));
}}

export function drawPaperGrain(alpha = 0.05) {{
  if (!ctx || typeof document === 'undefined') return;
  if (!_grainPattern) {{
    const tc = document.createElement('canvas');
    tc.width = 160; tc.height = 160;
    const gctx = tc.getContext('2d');
    const img = gctx.createImageData(160, 160);
    const d = img.data;
    for (let i = 0; i < d.length; i += 4) {{
      const px = i >> 2;
      const v = Math.floor(110 + rnd(px * 1.37) * 95);
      d[i] = v; d[i + 1] = v - 2; d[i + 2] = v - 6; d[i + 3] = 255;
    }}
    gctx.putImageData(img, 0, 0);
    _grainPattern = ctx.createPattern(tc, 'repeat');
  }}
  if (_grainPattern) {{
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.globalCompositeOperation = { "'multiply'" if palette.get("is_light") else "'screen'" };
    ctx.fillStyle = _grainPattern;
    ctx.fillRect(-300, -300, W + 600, H + 600);
    ctx.restore();
  }}
}}

export function drawEditorialBackdrop(id, t, bgAlpha = { "0.18" if palette.get("is_light") else "0.24" }) {{
  const img = SPRITES[id];
  if (!img || !img.naturalWidth) return;
  ctx.save();
  ctx.globalAlpha = bgAlpha;
  const boxW = 840, boxH = 540, x = 45, y = 340;
  rr(x, y, boxW, boxH, 32);
  ctx.clip();
  const scale = Math.max(boxW / img.naturalWidth, boxH / img.naturalHeight) * (1.03 + 0.02 * Math.sin(t * 0.7));
  const dw = img.naturalWidth * scale, dh = img.naturalHeight * scale;
  ctx.drawImage(img, x + (boxW - dw) / 2, y + (boxH - dh) / 2, dw, dh);
  ctx.restore();
  ctx.save();
  rr(45, 340, 840, 540, 32);
  ctx.strokeStyle = P.primary + '38';
  ctx.lineWidth = 3;
  ctx.stroke();
  ctx.restore();
}}

export function drawSpriteBox(id, cx, cy, maxW, maxH, sc = 1, rot = 0, bobPx = 0, cardFrame = false) {{
  const img = SPRITES[id];
  if (!img || !img.naturalWidth || sc <= 0.01) return false;
  const fit = Math.min(maxW / img.naturalWidth, maxH / img.naturalHeight);
  const dw = img.naturalWidth * fit;
  const dh = img.naturalHeight * fit;
  ctx.save();
  ctx.translate(cx, cy + bobPx);
  ctx.rotate(rot);
  ctx.scale(sc, sc);
  if (cardFrame) {{
    const pad = 12;
    ctx.shadowColor = 'rgba(15, 23, 42, 0.32)';
    ctx.shadowBlur = 22;
    ctx.shadowOffsetY = 10;
    rr(-dw / 2 - pad, -dh / 2 - pad, dw + pad * 2, dh + pad * 2, 24);
    ctx.fillStyle = P.card;
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.lineWidth = 5;
    ctx.strokeStyle = { "'#1E293B'" if palette.get("is_light") else "P.primary" };
    ctx.stroke();
    rr(-dw / 2, -dh / 2, dw, dh, 14);
    ctx.clip();
  }} else {{
    ctx.shadowColor = { "'rgba(15,23,42,0.16)'" if palette.get("is_light") else "'rgba(0,0,0,0.45)'" };
    ctx.shadowBlur = 18;
    ctx.shadowOffsetY = 8;
  }}
  ctx.drawImage(img, -dw / 2, -dh / 2, dw, dh);
  ctx.restore();
  return true;
}}

export function drawAnimatedSpriteBox(animId, fallbackId, frames, fps, t, cx, cy, maxW, maxH, sc = 1, rot = 0, bobPx = 0) {{
  const img = SPRITES[animId];
  if (!img || !img.naturalWidth || !frames || frames <= 1 || sc <= 0.01) {{
    return drawSpriteBox(fallbackId, cx, cy, maxW, maxH, sc, rot, bobPx, false);
  }}
  const fw = img.naturalWidth / frames;
  const fh = img.naturalHeight;
  const fi = Math.floor(Math.max(0, t) * (fps || 4)) % frames;
  const fit = Math.min(maxW / fw, maxH / fh);
  const dw = fw * fit;
  const dh = fh * fit;
  ctx.save();
  ctx.translate(cx, cy + bobPx);
  ctx.rotate(rot);
  ctx.scale(sc, sc);
  ctx.shadowColor = { "'rgba(15,23,42,0.16)'" if palette.get("is_light") else "'rgba(0,0,0,0.45)'" };
  ctx.shadowBlur = 18;
  ctx.shadowOffsetY = 8;
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(img, fi * fw, 0, fw, fh, -dw / 2, -dh / 2, dw, dh);
  ctx.restore();
  return true;
}}

export function drawReactionBadge(id, cx, cy, r = 68, sc = 1, ringColor = P.secondary) {{
  const img = SPRITES[id];
  if (!img || !img.naturalWidth || sc <= 0.01) return;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(sc, sc);
  circle(0, 0, r + 6, P.outline || '#1E293B');
  circle(0, 0, r, { "'#FFFDF8'" if palette.get("is_light") else "'#1E293B'" });
  ctx.save();
  ctx.beginPath();
  ctx.arc(0, 0, r - 6, 0, TAU);
  ctx.clip();
  const fit = Math.min((r * 1.95) / img.naturalWidth, (r * 1.95) / img.naturalHeight);
  const dw = img.naturalWidth * fit, dh = img.naturalHeight * fit;
  ctx.drawImage(img, -dw / 2, -dh / 2 + 4, dw, dh);
  ctx.restore();
  ctx.beginPath();
  ctx.arc(0, 0, r, 0, TAU);
  ctx.strokeStyle = ringColor;
  ctx.lineWidth = 6;
  ctx.stroke();
  ctx.restore();
}}

export function drawEditorialFooterCard(titleText, subText, cx, cy, sc = 1, accentColor = P.primary) {{
  if (sc <= 0.01) return;
  const mainTxt = requireText(titleText, 'editorial_footer');
  const sub = String(subText || '').trim();
  const boxW = 740, boxH = sub ? 94 : 66;
  const wrap = fitAndWrapText(mainTxt, boxW - 60, 1, 30, 18, 900);
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(sc, sc);
  recordLayout('card', sub ? `${{mainTxt}} ${{sub}}` : mainTxt, -boxW / 2, -boxH / 2, boxW, boxH, false);
  ctx.shadowColor = 'rgba(15, 23, 42, 0.24)';
  ctx.shadowBlur = 16;
  ctx.shadowOffsetY = 6;
  rr(-boxW / 2, -boxH / 2, boxW, boxH, 20);
  ctx.fillStyle = { "'#FFFFFF'" if palette.get("is_light") else "'#1E293B'" };
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.lineWidth = 4;
  ctx.strokeStyle = { "'#1E293B'" if palette.get("is_light") else "accentColor" };
  ctx.stroke();
  rr(-boxW / 2 + 12, -boxH / 2 + 12, 10, boxH - 24, 5);
  ctx.fillStyle = accentColor;
  ctx.fill();
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = P.ink;
  ctx.font = `900 ${{wrap.fs}}px Inter`;
  ctx.fillText(wrap.lines[0], -boxW / 2 + 38, sub ? -14 : 0);
  if (sub) {{
    const sw = fitAndWrapText(sub, boxW - 64, 1, 21, 15, 800);
    ctx.fillStyle = accentColor;
    ctx.font = `800 ${{sw.fs}}px Inter`;
    ctx.fillText(sw.lines[0], -boxW / 2 + 38, 22);
  }}
  ctx.restore();
}}

export const IS_LIGHT_EDITORIAL = {is_light_js};

export function drawEditorialProgress(t, dur) {{
  const ratio = clamp(t / Math.max(0.1, dur));
  ctx.save();
  rr(85, 214, 760, 10, 5);
  ctx.fillStyle = P.card;
  ctx.fill();
  ctx.strokeStyle = P.primary + '30';
  ctx.lineWidth = 2;
  ctx.stroke();
  const fillW = Math.max(12, 760 * ratio);
  rr(85, 214, fillW, 10, 5);
  ctx.fillStyle = P.accent;
  ctx.fill();
  ctx.restore();
}}
"""
    return base_kit2d + "\n" + sprite_addon


def _build_editorial_main_js(bg_color: str, sprite_manifest_json: str) -> str:
    """Writes window.OP-compatible main.js with sprite preload, 3-plane Anidoodle parallax camera, and NLE cut export."""
    return f"""// Auto-generated TED-Ed x Life Noggin + Anidoodle Main Boot (Parallax Camera + Preload + Overlapping Cut Hooks)
import {{ W, H, setCtx, ctx, clamp }} from './core/lib.js';
import {{ T, loadTiming }} from './core/timing.js';
import {{ buildCaptions, drawCaption, captionList }} from './core/captions.js';
import {{ loadEditorialSprites, drawPaperGrain }} from './core/kit_editorial.js';
import {{ evalCamera, withDepthPlane, buildCutPlan }} from './core/anidoodle_fx.js';
import {{ buildShots }} from './shots.js';

const SPRITE_FILES = {sprite_manifest_json};
const cv = document.getElementById('cv');
setCtx(cv.getContext('2d'));
const OP = (window.OP = {{ ready: false }});

function drawShot(idx, t, headHandle = false) {{
  if (globalThis.__OP_COLLECT_TELEMETRY) globalThis.__OP_TELEMETRY = {{ textBoxes: [], captionBoxes: [], cardBoxes: [] }};
  t = clamp(t, 0, T.dur - 1e-4);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1; ctx.letterSpacing = '0px';
  ctx.fillStyle = '{bg_color}'; ctx.fillRect(0, 0, W, H);
  const S = OP._shots;
  const i = clamp(idx, 0, S.length - 1) | 0;
  const sh = S[i], end = i < S.length - 1 ? S[i + 1].at : T.dur, d = Math.max(0.05, end - sh.at);
  const rawLt = t - sh.at;
  const lt = headHandle ? Math.max(0.12, rawLt) : clamp(rawLt, 0, d);
  const cam = evalCamera(sh, lt, d);

  if (sh.drawHero) {{
    if (sh.drawFar) withDepthPlane(cam, +0.55, () => sh.drawFar(lt, d, t));
    withDepthPlane(cam, 0.0, (sc) => sh.drawHero(lt, d, t, sc));
    if (sh.drawNear) withDepthPlane(cam, -0.18, () => sh.drawNear(lt, d, t));
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    if (sh.drawHud) sh.drawHud(lt, d, t);
  }} else if (sh.draw) {{
    withDepthPlane(cam, 0.0, () => sh.draw(lt, d, t));
  }}

  ctx.setTransform(1, 0, 0, 1, 0, 0);
  drawPaperGrain(0.05);
  ctx.globalAlpha = 1; ctx.letterSpacing = '0px';
  if (!headHandle && i > 0 && rawLt >= 0 && rawLt < 0.045) {{
    ctx.fillStyle = '#FFFFFF'; ctx.globalAlpha = 0.055 * (1 - rawLt / 0.045);
    ctx.fillRect(0, 0, W, H); ctx.globalAlpha = 1;
  }}
  drawCaption(t);
}}

function draw(t) {{
  t = clamp(t, 0, T.dur - 1e-4);
  const S = OP._shots; let i = S.length - 1; while (i > 0 && S[i].at > t) i--;
  drawShot(i, t, false);
}}

(async () => {{
  try {{
    await Promise.all([
      document.fonts.load('900 100px Inter'),
      loadEditorialSprites(SPRITE_FILES),
    ]);
    const script = await (await fetch('script.json', {{ cache: 'no-store' }})).json();
    await loadTiming();
    OP.script = script;
    buildCaptions(script);
    const {{ shots, cues }} = buildShots();
    shots.sort((a, b) => a.at - b.at);
    OP._shots = shots;
    OP._cues = cues;
    OP.duration = () => T.dur;
    OP.draw = draw;
    OP.drawShot = drawShot;
    OP.frame = (t, q = 0.92) => {{ draw(t); return cv.toDataURL('image/jpeg', q); }};
    OP.frameShot = (idx, t, q = 0.92) => {{ drawShot(idx, t, true); return cv.toDataURL('image/jpeg', q); }};
    OP.shots = () => shots.map((s, i) => ({{ id: s.id, at: +s.at.toFixed(3), end: +(i < shots.length - 1 ? shots[i + 1].at : T.dur).toFixed(3), note: s.note || '' }}));
    OP.cutPlan = () => buildCutPlan(shots, cues, T.dur);
    OP.captions = () => captionList().map((c) => ({{ s: +c.s.toFixed(3), e: +c.e.toFixed(3), text: c.words.map((w) => (w.hi ? '*' : '') + w.txt).join(' ') }}));
    OP.cues = () => cues.slice().sort((a, b) => a.t - b.t);
    OP.ready = true;
    const q = new URLSearchParams(location.search);
    if (!q.has('capture')) {{
      if (q.has('t')) draw(+q.get('t'));
      else {{
        const audio = new Audio('data/mix.wav'); let t0 = null;
        const btn = document.getElementById('play'); btn.hidden = false;
        btn.onclick = () => {{ btn.hidden = true; t0 = performance.now(); audio.currentTime = 0; audio.play().catch(() => {{}}); }};
        const loop = (now) => {{ const t = t0 == null ? 0 : (now - t0) / 1000; draw(t0 == null ? 0 : t); if (t0 != null && t > T.dur) {{ t0 = null; btn.hidden = false; }} requestAnimationFrame(loop); }};
        requestAnimationFrame(loop);
      }}
    }}
  }} catch (e) {{ OP.bootError = String(e && e.stack || e); console.error(e); }}
}})();
"""


def _bg_draw_call(bg_mode: str, t_expr: str = "t") -> str:
    if bg_mode == "BLUEPRINT":
        return f"K.bgBlueprint({t_expr});"
    if bg_mode == "CONTOURS":
        return f"K.bgContours({t_expr});"
    return f"K.bgGrid({t_expr});"


def scaffold_editorial_project(
    proj_dir: Path,
    title: str,
    topic: str,
    lines: List[Dict[str, Any]],
    recent_palette_ids: List[str],
    run_id: str = "auto",
    asset_seed: Optional[str] = None,
    recent_assets: Optional[List[Dict[str, Any]]] = None,
    music_config: Optional[Dict[str, Any]] = None,
    visual_plan: Optional[List[Dict[str, Any]]] = None,
    variant_offset: int = 0,
) -> Tuple[str, str, List[str]]:
    """Scaffolds a complete TED-Ed x Life Noggin sprite-composited Shorts project."""
    proj_dir = Path(proj_dir)
    proj_dir.mkdir(parents=True, exist_ok=True)
    clean_title = re.sub(r'#shorts', '', title, flags=re.IGNORECASE).strip()
    if not clean_title:
        raise ValueError("Cannot scaffold editorial-kit with an empty title.")

    theme_name = detect_topic_theme(topic, lines)
    palette = pick_editorial_palette(theme_name, recent_palette_ids, variant_offset=variant_offset)
    seed = asset_seed or compute_asset_seed(run_id, topic, variant=variant_offset)
    seed_int = int(hashlib.sha256((seed or topic).encode("utf-8")).hexdigest()[:8], 16)
    m_cfg = music_config or build_music_config(theme_name, seed, recent_assets=recent_assets)
    topic_anchor = _clean_short_phrase(clean_title or topic, 24)
    vector_name, _, _ = detect_topic_focal_vector(topic, lines)

    inside_out_example = SKILL_DIR / "styles" / "inside-out" / "example"
    repo_root = Path(__file__).resolve().parent.parent
    tex_style = select_anidoodle_texture_style(theme_name, seed_int)
    tex_js = json.dumps(tex_style)

    # Copy font, capture tool, overlapping cut exporter, core JS
    fonts_dir = proj_dir / "fonts"
    fonts_dir.mkdir(exist_ok=True)
    src_font = inside_out_example / "fonts" / "Inter-Black.otf"
    if src_font.exists():
        shutil.copy2(src_font, fonts_dir / "Inter-Black.otf")

    tools_dir = proj_dir / "tools"
    tools_dir.mkdir(exist_ok=True)
    src_cap = inside_out_example / "tools" / "capture.mjs"
    if src_cap.exists():
        shutil.copy2(src_cap, tools_dir / "capture.mjs")
    render_cuts_src = repo_root / "tools" / "render_cuts.mjs"
    render_cuts_code = render_cuts_src.read_text(encoding="utf-8") if render_cuts_src.exists() else ""
    if render_cuts_code:
        (tools_dir / "render_cuts.mjs").write_text(render_cuts_code, encoding="utf-8", newline="\n")

    mix_code = generate_mix_py(m_cfg)
    (tools_dir / "mix.py").write_text(mix_code, encoding="utf-8", newline="\n")

    src_dir = proj_dir / "src"
    core_dir = src_dir / "core"
    core_dir.mkdir(parents=True, exist_ok=True)
    for core_file in ("lib.js", "timing.js", "captions.js"):
        csrc = inside_out_example / "src" / "core" / core_file
        if csrc.exists():
            shutil.copy2(csrc, core_dir / core_file)

    kit_code = generate_kit_editorial_js(palette)
    (core_dir / "kit_editorial.js").write_text(kit_code, encoding="utf-8", newline="\n")
    anidoodle_code = generate_anidoodle_fx_js(palette)
    (core_dir / "anidoodle_fx.js").write_text(anidoodle_code, encoding="utf-8", newline="\n")

    # Resolve per-beat sprites + backdrop from catalog
    from cloud.kit_library import get_kit_assets
    catalog_assets = get_kit_assets()
    storyboard_set = select_topic_storyboard_set(topic, lines, catalog_assets)
    backdrop_id = select_backdrop_for_topic(topic, lines, is_dark=(not palette["is_light"]), assets=catalog_assets)

    used_pills: set = set()
    used_primary_ids: List[str] = []
    referenced_sprites: Dict[str, str] = {}
    if backdrop_id:
        referenced_sprites[backdrop_id] = f"assets/sprites/{backdrop_id}.png"

    card_texts: List[str] = []
    scene_sequence: List[str] = []
    background_sequence: List[str] = []
    shot_blocks: List[str] = []
    has_subcuts = False

    num_lines = len(lines)
    bg_offset = seed_int % len(EDITORIAL_BG_MODES)

    for i, ln in enumerate(lines):
        lt_txt = str(ln.get("text", "")).strip()
        if not lt_txt:
            raise ValueError(f"Line {i} has empty narration text in editorial-kit.")
        custom_vis = ln.get("visual") if isinstance(ln.get("visual"), dict) else None
        if not custom_vis and visual_plan and i < len(visual_plan) and isinstance(visual_plan[i], dict):
            custom_vis = visual_plan[i]

        focus_word = (custom_vis.get("focus_word") if custom_vis else None) or _extract_focus_word(ln)
        pill = ""
        if custom_vis and custom_vis.get("pill"):
            cand = _clean_short_phrase(custom_vis["pill"], 24)
            ok, _ = check_boilerplate_cards([cand], topic=topic, title=clean_title, script_text=lt_txt)
            if ok and normalize_card_text(cand) not in used_pills:
                pill = cand
                used_pills.add(normalize_card_text(cand))
        if not pill:
            pill = _extract_line_pill(ln, used_pills, topic_anchor)
        if not pill:
            raise ValueError(f"Line {i} failed to bind a pill label in editorial-kit.")

        resolved = resolve_beat_assets(
            topic=topic,
            title=clean_title,
            line_text=lt_txt,
            beat_idx=i,
            total_beats=num_lines,
            theme=theme_name,
            visual_dict=custom_vis,
            used_primary_ids=used_primary_ids,
            storyboard_set=storyboard_set,
            seed_int=seed_int,
        )

        for key in ("primary_id", "anim_id", "host_pose", "expression_id", "stamp_id", "fx_id"):
            aid = resolved.get(key, "")
            if aid:
                referenced_sprites[aid] = f"assets/sprites/{aid}.png"

        bg_mode = EDITORIAL_BG_MODES[(bg_offset + i) % len(EDITORIAL_BG_MODES)]
        background_sequence.append(bg_mode)

        word_count = len(lt_txt.split())
        # Target 1.5-2.2s visual rhythm: sub-cut any middle/long beat >= 7 words
        do_subcut = (0 < i < num_lines - 1) and (word_count >= 7)
        if do_subcut:
            has_subcuts = True

        val_str, lbl_str = _extract_stat_from_line(lt_txt, topic_anchor)
        _, ta, _, tb = _extract_split_from_line(lt_txt, topic_anchor)
        footer_title = clean_title.upper() if i in (0, num_lines - 1) else (_clean_short_phrase(lbl_str, 26) or pill)
        footer_sub = _clean_short_phrase(val_str if any(c.isdigit() for c in val_str) else pill, 26)
        if i == num_lines - 1 and custom_vis and isinstance(custom_vis.get("card_data"), dict):
            footer_sub = _clean_short_phrase(custom_vis["card_data"].get("takeaway", footer_sub), 28) or footer_sub

        card_texts.extend([pill, footer_title, footer_sub])

        p_id = resolved["primary_id"]
        anim_id = resolved.get("anim_id", "")
        anim_frames = int(resolved.get("anim_frames", 0))
        anim_fps = float(resolved.get("anim_fps", 4.0))
        h_id = resolved["host_pose"]
        e_id = resolved["expression_id"]
        s_id = resolved["stamp_id"]
        fx_id = resolved["fx_id"]
        is_sb = resolved["is_storyboard_panel"]
        is_pair = resolved["is_pair_card"]

        beat_action = str(custom_vis.get("visual_action", "") if custom_vis else "")
        beat_vec, _, _ = detect_topic_focal_vector(f"{beat_action} {lt_txt}", [ln])
        if beat_vec == "AIRFLOW_PRESSURE" and not any(k in f"{beat_action} {lt_txt}".lower() for k in ("tornado", "roof", "overpass", "venturi", "bernoulli", "paper", "elevator", "bicycle", "smoke", "airflow", "wind")):
            beat_vec = vector_name
        hybrid_vec_call = _vector_draw_call(beat_vec, is_hook=(i == 0))

        scene_tag = f"ED_{p_id or beat_vec}_{h_id or 'NOHOST'}"
        scene_sequence.append(scene_tag)
        if do_subcut:
            scene_sequence.append(f"ED_ZOOM_{e_id or s_id or beat_vec}")

        sfx = _select_sfx_cue(lt_txt, "BIG_STAT_METRIC", i == 0, i == num_lines - 1)
        if custom_vis and custom_vis.get("sfx_cue"):
            sfx = str(custom_vis["sfx_cue"]).strip().lower()

        pill_js = json.dumps(pill)
        ft_js = json.dumps(footer_title)
        fs_js = json.dumps(footer_sub)
        focus_js = json.dumps(focus_word)
        sfx_js = json.dumps(sfx)
        bd_js = json.dumps(backdrop_id)
        p_js = json.dumps(p_id)
        anim_js = json.dumps(anim_id)
        h_js = json.dumps(h_id)
        e_js = json.dumps(e_id)
        s_js = json.dumps(s_id)
        fx_js = json.dumps(fx_id)
        bg_call = _bg_draw_call(bg_mode)
        sub_bg_call = _bg_draw_call(EDITORIAL_BG_MODES[(bg_offset + i + 1) % len(EDITORIAL_BG_MODES)])

        pill_sc_expr = "0.94 + 0.06 * eob(seg(lt, 0, 0.22))" if i == 0 else "0.82 + 0.18 * eob(seg(lt, 0.0, 0.22))"
        card_sc_expr = "0.92 + 0.08 * eob(seg(lt, 0.02, 0.26))" if i == 0 else "0.82 + 0.18 * eob(seg(lt, 0.0, 0.24))"
        pop_expr = "eob(seg(lt, 0.0, 0.27))"
        sub_pop_expr = "(0.84 + 0.16 * eob(seg(lt, 0.0, 0.22)))"
        stamp_expr = "lt > hit ? eob(seg(lt, hit, hit + 0.25)) : 0"

        def _compose_stage_layers(is_zoom_subcut: bool) -> Tuple[str, str, str, str]:
            far_lines: List[str] = [
                sub_bg_call if is_zoom_subcut else bg_call,
                f"A.drawProceduralTextureLayer({tex_js}, t);",
                "K.bgParticles(t, 28);",
            ]
            if backdrop_id:
                far_lines.append(f"K.drawEditorialBackdrop({bd_js}, t, {0.26 if is_zoom_subcut else 0.18});")

            hero_lines: List[str] = []
            near_lines: List[str] = []
            active_pop = sub_pop_expr if is_zoom_subcut else pop_expr
            if fx_id:
                hero_lines.append(f"K.drawSpriteBox({fx_js}, 465, 640, 560, 440, (0.85 + 0.15 * {active_pop}) * (1 + 0.04 * Math.sin(lt * 3.2)), Math.sin(lt * 1.4) * 0.05, 0, false);")

            if is_sb or is_pair:
                sb_sc = f"{sub_pop_expr} * (1.03 + 0.04 * eio(seg(lt, 0, d)))" if is_zoom_subcut else pop_expr
                hero_lines.append(f"K.drawSpriteBox({p_js}, 465, 650, 780, 510, {sb_sc}, 0, Math.sin(lt * 2.1) * 5, true);")
                if not is_zoom_subcut and h_id:
                    hero_lines.append(f"K.drawSpriteBox({h_js}, 155, 800, 230, 320, {pop_expr}, 0, Math.sin(lt * 2.8) * 6, false);")
                if is_zoom_subcut and e_id:
                    near_lines.append(f"K.drawReactionBadge({e_js}, 765, 435, 70, {pop_expr}, K.P.secondary);")
            elif is_zoom_subcut:
                if anim_id and anim_frames > 1:
                    hero_lines.append(f"K.drawAnimatedSpriteBox({anim_js}, {p_js}, {anim_frames}, {anim_fps}, t, 450, 645, 520, 420, {sub_pop_expr} * (1 + 0.06 * eio(seg(lt, 0, d))), 0, Math.sin(lt * 3.0) * 8);")
                elif p_id:
                    hero_lines.append(f"K.drawSpriteBox({p_js}, 450, 645, 580, 460, {sub_pop_expr} * (1 + 0.06 * eio(seg(lt, 0, d))), 0, Math.sin(lt * 3.0) * 8, false);")
                else:
                    hero_lines.append(hybrid_vec_call)
                hero_lines.append(f"A.drawAnimatedArc(190, 495, 295, 425, 365, 520, seg(lt, 0.06, 0.38), K.P.secondary, 5, sc);")
                if e_id:
                    near_lines.append(f"K.drawReactionBadge({e_js}, 765, 435, 74, {pop_expr}, K.P.secondary);")
                if s_id:
                    near_lines.append(f"K.drawSpriteBox({s_js}, 755, 835, 165, 165, {pop_expr}, -0.06, Math.sin(lt * 4.0) * 5, false);")
            else:
                if p_id:
                    if anim_id and anim_frames > 1:
                        if h_id:
                            hero_lines.append(f"K.drawSpriteBox({h_js}, 215, 725, 290, 420, {pop_expr}, 0, Math.sin(lt * 2.6) * 6, false);")
                            hero_lines.append(f"K.drawAnimatedSpriteBox({anim_js}, {p_js}, {anim_frames}, {anim_fps}, t, 595, 645, 420, 390, {pop_expr}, 0, Math.cos(lt * 2.8) * 7);")
                            hero_lines.append(f"A.drawAnimatedArc(310, 610, 395, 515, 465, 575, seg(lt, 0.12, 0.46), K.P.secondary, 5, sc);")
                        else:
                            hero_lines.append(f"K.drawAnimatedSpriteBox({anim_js}, {p_js}, {anim_frames}, {anim_fps}, t, 465, 650, 500, 420, {pop_expr}, 0, Math.sin(lt * 2.6) * 7);")
                    elif h_id:
                        hero_lines.append(f"K.drawSpriteBox({h_js}, 215, 725, 290, 420, {pop_expr}, 0, Math.sin(lt * 2.6) * 6, false);")
                        hero_lines.append(f"K.drawSpriteBox({p_js}, 595, 645, 445, 415, {pop_expr}, 0, Math.cos(lt * 2.8) * 7, false);")
                        hero_lines.append(f"A.drawAnimatedArc(310, 610, 395, 515, 465, 575, seg(lt, 0.12, 0.46), K.P.secondary, 5, sc);")
                    else:
                        hero_lines.append(f"K.drawSpriteBox({p_js}, 465, 650, 560, 450, {pop_expr}, 0, Math.sin(lt * 2.6) * 7, false);")
                else:
                    hero_lines.append(hybrid_vec_call)
                    if h_id:
                        hero_lines.append(f"K.drawSpriteBox({h_js}, 185, 770, 235, 340, {pop_expr}, 0, Math.sin(lt * 2.6) * 6, false);")
                if e_id and (i == 0 or i == num_lines - 1 or not h_id):
                    near_lines.append(f"K.drawReactionBadge({e_js}, 765, 435, 68, {pop_expr}, K.P.primary);")
                if s_id:
                    near_lines.append(f"K.drawSpriteBox({s_js}, 755, 845, 150, 150, {stamp_expr if not do_subcut else pop_expr}, 0.05, 0, false);")

            active_pill_sc = "1" if is_zoom_subcut else pill_sc_expr
            active_card_sc = "1" if is_zoom_subcut else card_sc_expr
            hud_lines: List[str] = [
                "K.drawEditorialProgress(t, T.dur);",
                f"K.drawTopicPill({pill_js}, 465, 282, {active_pill_sc});",
                f"K.drawEditorialFooterCard({ft_js}, {fs_js}, 465, 1062, {active_card_sc}, {'K.P.danger' if i == 1 else 'K.P.primary'});",
            ]
            return ("\n      ".join(far_lines), "\n      ".join(hero_lines) or "/* hero */", "\n      ".join(near_lines) or "/* near */", "\n      ".join(hud_lines))

        is_impact = (i == 1) or any(w in lt_txt.lower() for w in ("shock", "crush", "burn", "explode", "crack", "fatal", "trap", "snapped", "drop"))
        shake_js = f"{{ from: 0.04, to: 0.42, amp: 8, rot: 0.0032, seed: {11 + i} }}" if is_impact else "null"
        primary_cut_type = "ink_bloom" if (i == num_lines - 2 and num_lines >= 4) else "whip_slide"
        primary_cut_dir = ("left", "right")[i % 2]

        if do_subcut:
            far_a, hero_a, near_a, hud_a = _compose_stage_layers(False)
            far_b, hero_b, near_b, hud_b = _compose_stage_layers(True)
            block = f"""
  {{ const st = cut({i});
    const fw = {focus_js};
    const rawSplit = fw ? Wd(fw, {i}) - 0.06 : st + 1.65;
    const nextSt = ({i} + 1 < T.lines.length) ? cut({i} + 1) : T.dur;
    const splitAt = (rawSplit > st + 1.15 && rawSplit < nextSt - 0.85) ? rawSplit : (st + (nextSt - st) * 0.50);
    const hit = splitAt - st;
    add({{ id: 'S{i+1:02d}a', at: st, camFrom: [458, 654], camTo: [472, 646], zoomFrom: 1.0, zoomTo: 1.06, cutType: '{primary_cut_type}', cutDir: '{primary_cut_dir}', shake: {shake_js}, note: 'Editorial beat A',
      drawFar(lt, d, t) {{ {far_a} }},
      drawHero(lt, d, t, sc) {{ {hero_a} }},
      drawNear(lt, d, t) {{ {near_a} }},
      drawHud(lt, d, t) {{ {hud_a} }}
    }});
    add({{ id: 'S{i+1:02d}b', at: splitAt, camFrom: [472, 646], camTo: [465, 650], zoomFrom: 1.03, zoomTo: 1.11, lensFrom: 1.01, lensTo: 1.05, cutType: 'zoom_push', cutDir: 'in', note: 'Editorial beat B (scale-through sub-cut)',
      drawFar(lt, d, t) {{ {far_b} }},
      drawHero(lt, d, t, sc) {{ {hero_b} }},
      drawNear(lt, d, t) {{ {near_b} }},
      drawHud(lt, d, t) {{ {hud_b} }}
    }});
    cue(st, 'paper_swoosh', {{ gain: 0.50 }}); cue(splitAt, 'woodblock', {{ gain: 0.55 }}); cue(splitAt + 0.10, {sfx_js}, {{ gain: 0.55 }}); }}"""
        else:
            far_s, hero_s, near_s, hud_s = _compose_stage_layers(i > 1 and i < num_lines - 1)
            cue_prefix = "" if i == 0 else "cue(st, 'paper_swoosh', { gain: 0.45 }); "
            block = f"""
  {{ const st = cut({i});
    const fw = {focus_js};
    const hit = fw ? Math.max(0.14, Wd(fw, {i}) - st) : 0.28;
    add({{ id: 'S{i+1:02d}', at: st, camFrom: [460, 653], camTo: [470, 647], zoomFrom: 1.0, zoomTo: 1.07, cutType: '{primary_cut_type}', cutDir: '{primary_cut_dir}', shake: {shake_js}, note: 'Editorial stage',
      drawFar(lt, d, t) {{ {far_s} }},
      drawHero(lt, d, t, sc) {{ {hero_s} }},
      drawNear(lt, d, t) {{ {near_s} }},
      drawHud(lt, d, t) {{ {hud_s} }}
    }});
    {cue_prefix}cue(st + 0.08, 'woodblock', {{ gain: 0.45 }}); cue(st + hit, {sfx_js}, {{ gain: 0.58 }}); }}"""
        shot_blocks.append(block)

    # Copy only referenced sprites into proj_dir/assets/sprites/ and hash each for AssetGuard
    proj_sprites_dir = proj_dir / "assets" / "sprites"
    proj_sprites_dir.mkdir(parents=True, exist_ok=True)
    sprite_hashes: Dict[str, str] = {}
    for aid, rel_path in sorted(referenced_sprites.items()):
        sp = get_sprite_path(aid)
        if sp and sp.exists():
            dst = proj_dir / rel_path
            shutil.copy2(sp, dst)
            sprite_hashes[rel_path] = hashlib.sha256(dst.read_bytes()).hexdigest()

    shots_body = "\n".join(shot_blocks)
    shots_code = f"""// Auto-generated TED-Ed x Life Noggin + Anidoodle Shots (3-Plane Parallax + Draw-On + 1.5-2.2s Sub-Cuts)
import {{ ctx, W, H, clamp, lerp, seg, eo, eio, eob, rnd }} from './core/lib.js';
import {{ L, Le, Wd, T }} from './core/timing.js';
import * as K from './core/kit_editorial.js';
import * as A from './core/anidoodle_fx.js';

export function buildShots() {{
  const S = [], CUES = [];
  const add = (o) => (S.push(o), o);
  const cue = (t, type, o = {{}}) => CUES.push({{ t: +t.toFixed(3), type, ...o }});
  const cut = (i) => (i === 0 ? 0 : L(i) - 0.06);
{shots_body}
  return {{ shots: S, cues: CUES }};
}}
"""
    (src_dir / "shots.js").write_text(shots_code, encoding="utf-8", newline="\n")

    main_code = _build_editorial_main_js(palette["bg"], json.dumps(referenced_sprites, sort_keys=True))
    (src_dir / "main.js").write_text(main_code, encoding="utf-8", newline="\n")

    safe_title_html = json.dumps(clean_title)[1:-1].replace("<", "&lt;").replace(">", "&gt;")
    play_bg = palette["secondary"] if not palette["is_light"] else "#FFB800"
    html_code = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{safe_title_html}</title>
<style>
@font-face {{ font-family: 'Inter'; font-weight: 900; src: url('fonts/Inter-Black.otf') format('opentype'); }}
html, body {{ margin: 0; background: {palette['bg']}; height: 100%; }}
body {{ display: flex; align-items: center; justify-content: center; }}
canvas {{ display: block; height: 100vh; width: auto; max-width: 100vw; object-fit: contain; }}
body.capture canvas {{ height: auto; width: auto; }}
#play {{ position: fixed; font: 900 28px Inter, sans-serif; padding: 18px 36px; border: 0; border-radius: 40px; background: {play_bg}; color: #0F172A; cursor: pointer; }}
</style></head>
<body>
<canvas id="cv" width="1080" height="1920"></canvas>
<button id="play" hidden>▶ PLAY</button>
<script>if (location.search.includes('capture')) document.body.className = 'capture';</script>
<script type="module" src="src/main.js"></script>
</body></html>
"""
    (proj_dir / "index.html").write_text(html_code, encoding="utf-8", newline="\n")

    unique_cards = list(dict.fromkeys(c for c in card_texts if c))
    file_hashes: Dict[str, str] = {
        "src/core/kit_editorial.js": compute_text_sha256(kit_code),
        "src/core/anidoodle_fx.js": compute_text_sha256(anidoodle_code),
        "src/shots.js": compute_text_sha256(shots_code),
        "src/main.js": compute_text_sha256(main_code),
        "tools/mix.py": compute_text_sha256(mix_code),
        "index.html": compute_text_sha256(html_code),
    }
    if render_cuts_code:
        file_hashes["tools/render_cuts.mjs"] = compute_text_sha256(render_cuts_code)
    file_hashes.update(sprite_hashes)

    manifest = {
        "run_id": str(run_id),
        "asset_seed": seed,
        "project_dir_name": proj_dir.name,
        "title": title,
        "topic": topic,
        "theme": theme_name,
        "style": "editorial-kit",
        "palette_id": palette["id"],
        "anidoodle_texture": tex_style,
        "focal_vector": vector_name,
        "backdrop_id": backdrop_id,
        "sprite_ids": sorted(referenced_sprites.keys()),
        "has_subcuts": has_subcuts,
        "scene_sequence": scene_sequence,
        "background_sequence": background_sequence,
        "card_texts": unique_cards,
        "music_config": m_cfg,
        "shots_sha256": compute_text_sha256(shots_code),
        "file_hashes": file_hashes,
    }
    (proj_dir / "asset_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
        newline="\n",
    )
    return theme_name, palette["id"], scene_sequence
