#!/usr/bin/env python3
"""Anidoodle-inspired Deterministic Camera, Parallax Depth Planes & Draw-On Vector Craft.

Ports key principles from alexgreensh/anidoodle cleanly into zero-bundler ESM Canvas:
- Log2-interpolated dolly (`zoom`, distance D = 1/zoom) & optical `lens` interpolation
- 3 synchronized depth planes (`far` z=+0.55, `hero` z=0.0, `near` z=-0.18) via `lens / (D + z)`
- Deterministic decaying smooth gradient-noise camera shake (no static per-frame jitter)
- Stroke width compensation `weight(S) = S^0.35` on close-up camera moves
- Progressive draw-on ink callout arcs & procedural medium texture accents
- Cohesive Motion-Grammar NLE cut plan metadata (`whip_slide`, `zoom_push`, `ink_bloom`)
"""
from __future__ import annotations

from typing import Any, Dict, List


STYLE_TEXTURES = ("blueprint", "halftone", "paperCraft", "flatVector")


def select_anidoodle_texture_style(theme_name: str, seed_int: int) -> str:
    """Chooses a cohesive procedural medium accent matching topic theme."""
    mapping = {
        "COSMIC_SPACE": ("blueprint", "halftone"),
        "ATOMIC_PHYSICS": ("blueprint", "paperCraft"),
        "SURVIVAL_TACTICAL": ("halftone", "flatVector"),
        "EARTH_LIFE": ("paperCraft", "flatVector"),
    }
    opts = mapping.get(theme_name, ("flatVector", "paperCraft"))
    return opts[seed_int % len(opts)]


def generate_anidoodle_fx_js(palette: Dict[str, Any]) -> str:
    """Generates standalone ES module src/core/anidoodle_fx.js."""
    is_light = bool(palette.get("is_light", False))
    primary = str(palette.get("primary", "#00D4FF"))
    secondary = str(palette.get("secondary", "#FFB800"))
    accent = str(palette.get("accent", "#10B981"))
    ink = str(palette.get("ink", "#FFFFFF"))
    subtext = str(palette.get("subtext", "#94A3B8"))
    halftone_alpha = "0.06" if is_light else "0.09"
    blueprint_alpha = "0.08" if is_light else "0.11"

    return f"""// Auto-generated Anidoodle Deterministic Camera, Depth Planes & Vector Craft Module
import {{ ctx, W, H, clamp, lerp, seg }} from './lib.js';

export const ANIDOODLE_PALETTE = {{
  primary: '{primary}',
  secondary: '{secondary}',
  accent: '{accent}',
  ink: '{ink}',
  subtext: '{subtext}',
  isLight: {'true' if is_light else 'false'},
}};

export const EASE = {{
  linear: (u) => u,
  in: (u) => u * u * u,
  out: (u) => 1 - Math.pow(1 - u, 3),
  inout: (u) => (u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2),
}};

function _hash1(i, seed) {{
  const x = Math.sin(i * 127.1 + seed * 311.7) * 43758.5453123;
  return (x - Math.floor(x)) * 2 - 1;
}}

function _smoothNoise1(x, seed) {{
  const i0 = Math.floor(x);
  const f = x - i0;
  const u = f * f * (3 - 2 * f);
  return lerp(_hash1(i0, seed), _hash1(i0 + 1, seed), u);
}}

/** Deterministic decaying smooth impact shake (attack + squared decay). */
export function decayingShake(lt, fromT = 0.0, toT = 0.42, amp = 12, rotAmp = 0.005, seed = 7) {{
  if (lt < fromT || lt > toT || toT <= fromT) return {{ dx: 0, dy: 0, rot: 0 }};
  const u = clamp((lt - fromT) / (toT - fromT));
  const attack = clamp(u / 0.12);
  const decay = (1 - u) * (1 - u);
  const env = attack * decay;
  const dx = _smoothNoise1(lt * 16.0, seed) * amp * env;
  const dy = _smoothNoise1(lt * 16.0 + 19.3, seed + 3) * amp * env;
  const rot = _smoothNoise1(lt * 11.5 + 41.7, seed + 11) * rotAmp * env;
  return {{ dx, dy, rot }};
}}

/** Stroke-width compensation on zoom (weight(S) = S^0.35) so close-ups keep crisp nib weight. */
export function strokeWeight(baseWidth, camScale = 1.0) {{
  return baseWidth / Math.pow(Math.max(0.25, camScale), 0.35);
}}

/** Evaluates log2-eased dolly (zoom) + optical lens camera at shot local time `lt`. */
export function evalCamera(sh, lt, d) {{
  const dur = Math.max(0.08, d);
  const u = clamp(lt / dur);
  const easeU = EASE.inout(u);

  const look0 = sh.camFrom || sh.cam || [465, 650];
  const look1 = sh.camTo || sh.cam || [465, 650];
  const lx = lerp(look0[0], look1[0], easeU);
  const ly = lerp(look0[1], look1[1], easeU);

  const z0 = Math.max(0.5, sh.zoomFrom || 1.0);
  const z1 = Math.max(0.5, sh.zoomTo || (1.0 + (sh.zoom ?? 0.06)));
  const dolly = Math.pow(2, lerp(Math.log2(z0), Math.log2(z1), easeU));

  const l0 = Math.max(0.5, sh.lensFrom || 1.0);
  const l1 = Math.max(0.5, sh.lensTo || 1.0);
  const lens = Math.pow(2, lerp(Math.log2(l0), Math.log2(l1), easeU));

  const entryPop = 1 + 0.032 * (1 - EASE.out(clamp(lt / 0.22)));
  const shk = sh.shake
    ? decayingShake(lt, sh.shake.from ?? 0.04, sh.shake.to ?? 0.45, sh.shake.amp ?? 11, sh.shake.rot ?? 0.004, sh.shake.seed ?? 7)
    : {{ dx: 0, dy: 0, rot: 0 }};

  return {{ lx, ly, dolly, lens: lens * entryPop, shk }};
}}

/** Applies camera transform for a depth plane `z` (far > 0, hero = 0, near < 0). */
export function withDepthPlane(camState, planeZ, drawFn) {{
  const D = 1.0 / Math.max(0.25, camState.dolly);
  const denom = Math.max(0.18, D + planeZ);
  const scale = camState.lens / denom;
  const parFactor = planeZ === 0 ? 1.0 : clamp(1.0 - planeZ * 0.42, 0.35, 1.35);
  const pxOffsetX = (camState.lx - 465) * parFactor;
  const pxOffsetY = (camState.ly - 650) * parFactor;
  const shFactor = planeZ > 0.2 ? 0.35 : (planeZ < 0 ? 1.15 : 1.0);

  ctx.save();
  ctx.translate(465 + camState.shk.dx * shFactor, 650 + camState.shk.dy * shFactor);
  ctx.rotate(camState.shk.rot * shFactor);
  ctx.scale(scale, scale);
  ctx.translate(-(465 + pxOffsetX), -(650 + pxOffsetY));
  drawFn(scale);
  ctx.restore();
}}

/** Draws procedural medium textures inspired by Anidoodle style recipes (far depth layer). */
export function drawProceduralTextureLayer(texStyle, t) {{
  ctx.save();
  if (texStyle === 'blueprint') {{
    ctx.globalAlpha = {blueprint_alpha};
    ctx.strokeStyle = ANIDOODLE_PALETTE.primary;
    ctx.lineWidth = 2;
    const ox = (t * 8) % 80;
    for (let x = 40; x < 920; x += 160) {{
      for (let y = 260; y < 980; y += 160) {{
        ctx.beginPath();
        ctx.moveTo(x - 10, y); ctx.lineTo(x + 10, y);
        ctx.moveTo(x, y - 10); ctx.lineTo(x, y + 10);
        ctx.stroke();
      }}
    }}
    ctx.beginPath();
    ctx.moveTo(35, 330); ctx.lineTo(35, 375); ctx.moveTo(35, 330); ctx.lineTo(80, 330);
    ctx.moveTo(895 - ox * 0.1, 890); ctx.lineTo(895 - ox * 0.1, 845); ctx.moveTo(895 - ox * 0.1, 890); ctx.lineTo(850 - ox * 0.1, 890);
    ctx.stroke();
  }} else if (texStyle === 'halftone') {{
    ctx.globalAlpha = {halftone_alpha};
    ctx.fillStyle = ANIDOODLE_PALETTE.secondary;
    for (let y = 320; y <= 920; y += 36) {{
      const shift = ((y / 36) % 2) * 18;
      for (let x = 45 + shift; x <= 885; x += 36) {{
        const edgeBoost = Math.abs(x - 465) / 420;
        const r = 1.4 + 2.4 * edgeBoost;
        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fill();
      }}
    }}
  }} else if (texStyle === 'paperCraft') {{
    ctx.globalAlpha = {blueprint_alpha};
    ctx.fillStyle = ANIDOODLE_PALETTE.primary;
    ctx.beginPath();
    ctx.moveTo(35, 890);
    for (let x = 35; x <= 895; x += 65) {{
      const dy = Math.sin(x * 0.03 + t * 0.7) * 10;
      ctx.lineTo(x, 875 + dy);
    }}
    ctx.lineTo(895, 920);
    ctx.lineTo(35, 920);
    ctx.closePath();
    ctx.fill();
  }} else {{
    // flatVector warm/cool sweeping diagonal editorial beam
    ctx.globalAlpha = {halftone_alpha};
    ctx.fillStyle = ANIDOODLE_PALETTE.primary;
    ctx.beginPath();
    ctx.moveTo(140, 290);
    ctx.lineTo(420, 290);
    ctx.lineTo(790, 920);
    ctx.lineTo(490, 920);
    ctx.closePath();
    ctx.fill();
  }}
  ctx.restore();
}}

/** Draws a progressive ink quadratic pointer arc + arrowhead (craft-bar: marks drawn in motion). */
export function drawAnimatedArc(x0, y0, cx, cy, x1, y1, progress, color, baseWidth = 5, camScale = 1.0) {{
  const p = EASE.out(clamp(progress));
  if (p <= 0.02) return;
  const steps = 18;
  const maxStep = Math.max(1, Math.round(steps * p));
  ctx.save();
  ctx.strokeStyle = color || ANIDOODLE_PALETTE.secondary;
  ctx.fillStyle = color || ANIDOODLE_PALETTE.secondary;
  ctx.lineWidth = strokeWeight(baseWidth, camScale);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.beginPath();
  let lx = x0, ly = y0, px = x0, py = y0;
  ctx.moveTo(x0, y0);
  for (let i = 1; i <= maxStep; i++) {{
    const u = (i / steps) * (p * steps / maxStep);
    const inv = 1 - u;
    px = lx; py = ly;
    lx = inv * inv * x0 + 2 * inv * u * cx + u * u * x1;
    ly = inv * inv * y0 + 2 * inv * u * cy + u * u * y1;
    ctx.lineTo(lx, ly);
  }}
  ctx.stroke();

  if (p > 0.78) {{
    const ang = Math.atan2(ly - py, lx - px);
    const sz = strokeWeight(13, camScale) * clamp((p - 0.78) / 0.22);
    ctx.beginPath();
    ctx.moveTo(lx, ly);
    ctx.lineTo(lx - sz * Math.cos(ang - 0.48), ly - sz * Math.sin(ang - 0.48));
    ctx.lineTo(lx - sz * Math.cos(ang + 0.48), ly - sz * Math.sin(ang + 0.48));
    ctx.closePath();
    ctx.fill();
  }}
  ctx.restore();
}}

/** Builds cohesive Motion-Grammar NLE cut manifest (whip_slide / zoom_push / ink_bloom). */
export function buildCutPlan(shots, cues, totalDur) {{
  const dirs = ['left', 'right'];
  return shots.map((sh, idx) => {{
    const start = +sh.at.toFixed(4);
    const end = +(idx < shots.length - 1 ? shots[idx + 1].at : totalDur).toFixed(4);
    const isSub = /b$/i.test(sh.id) || (sh.note || '').toLowerCase().includes('sub-cut');
    const defaultType = isSub ? 'zoom_push' : (idx % 3 === 2 ? 'ink_bloom' : 'whip_slide');
    const cutType = sh.cutType || defaultType;
    const handlePre = idx === 0 ? 0.0 : (cutType === 'ink_bloom' ? 0.20 : 0.16);
    const handlePost = idx === shots.length - 1 ? 0.0 : 0.20;
    return {{
      index: idx,
      id: sh.id,
      start,
      end,
      duration: +(end - start).toFixed(4),
      cut_type: idx === 0 ? 'hook_open' : cutType,
      direction: sh.cutDir || dirs[idx % dirs.length],
      handle_pre: handlePre,
      handle_post: handlePost,
      render_start: +Math.max(0, start - handlePre).toFixed(4),
      render_end: +Math.min(totalDur, end + handlePost).toFixed(4),
    }};
  }});
}}
"""


def _validate_module_syntax() -> Dict[str, Any]:
    return {"textures": STYLE_TEXTURES}
