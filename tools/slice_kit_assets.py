#!/usr/bin/env python3
"""Slice and key TED-Ed x Life Noggin sprite sheets from New KIt/ into assets/kit/.

Produces:
  - assets/kit/sprites/<Asset_ID>.png  (transparent RGBA or clean-cropped RGB panels)
  - assets/kit/catalog.json            (metadata, dimensions, SHA-256, keywords, pillar tags)

Uses ffmpeg for JPEG decoding + numpy/scipy for border-seeded flood-fill white keying
with anti-fringe decontamination, and pure stdlib zlib/struct for deterministic PNG output.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import struct
import subprocess
import sys
import zlib
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
NEW_KIT_DIR = ROOT / "New KIt"
CSV_PATH = NEW_KIT_DIR / "720_Asset_Library_Master_Catalog.csv"
OUT_DIR = ROOT / "assets" / "kit"
SPRITES_DIR = OUT_DIR / "sprites"
CATALOG_PATH = OUT_DIR / "catalog.json"

# Exact sheet-to-source-JPEG mapping verified visually against New KIt/
SHEET_SPECS: List[Dict[str, Any]] = [
    {
        "sheet_id": "SHEET-01",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f.jpeg",
        "rows": 3,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 480,
        "ids": [f"UNI-{i:03d}" for i in range(1, 13)],
    },
    {
        "sheet_id": "SHEET-02",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (1).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 300,
        "ids": [f"UNI-{i:03d}" for i in range(17, 33)],
    },
    {
        "sheet_id": "SHEET-03",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (2).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 360,
        "ids": [f"UNI-{i:03d}" for i in range(33, 49)],
        "extra_bg_seeds": {
            "UNI-037": [(0.551, 0.400), (0.663, 0.605), (0.689, 0.647), (0.526, 0.359)],
        },
    },
    {
        "sheet_id": "SHEET-04",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (3).jpeg",
        "rows": 3,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 420,
        "ids": [f"P1-{i:03d}" for i in range(1, 13)],
    },
    {
        "sheet_id": "SHEET-05",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (4).jpeg",
        "rows": 3,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 420,
        "ids": [f"P1-{i:03d}" for i in range(13, 25)],
        "extra_bg_seeds": {
            "P1-013": [(0.333, 0.690), (0.336, 0.419), (0.686, 0.391), (0.671, 0.669)],
        },
    },
    {
        "sheet_id": "SHEET-06",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (5).jpeg",
        "rows": 3,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 420,
        "ids": [f"P2-{i:03d}" for i in range(1, 13)],
        "extra_bg_seeds": {
            "P2-005": [(0.535, 0.274), (0.551, 0.630), (0.666, 0.379), (0.405, 0.575)],
        },
    },
    {
        "sheet_id": "SHEET-07",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (6).jpeg",
        "rows": 3,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 420,
        "ids": [f"P3-{i:03d}" for i in range(1, 13)],
    },
    {
        "sheet_id": "SHEET-08",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (7).jpeg",
        "rows": 3,
        "cols": 4,
        "mode": "panel_pair",
        "max_dim": 500,
        "ids": [f"P3-{i:03d}" for i in range(13, 25)],
    },
    {
        "sheet_id": "SHEET-09",
        "filename": "Gemini_Generated_Image_7f483cdef9a43f26.jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 400,
        "ids": [f"UNI-{i:03d}" for i in range(49, 65)],
        "extra_bg_seeds": {
            "UNI-054": [(0.521, 0.286), (0.617, 0.632), (0.582, 0.825), (0.512, 0.425), (0.372, 0.395)],
            "UNI-055": [(0.387, 0.741), (0.283, 0.606), (0.412, 0.532)],
            "UNI-057": [(0.643, 0.526)],
        },
    },
    {
        "sheet_id": "SHEET-10",
        "filename": "Gemini_Generated_Image_7f483cdef9a43f26 (1).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 380,
        "ids": [f"UNI-{i:03d}" for i in range(65, 81)],
        "extra_bg_seeds": {
            "UNI-073": [(0.339, 0.453), (0.661, 0.453), (0.695, 0.453)],
        },
    },
    {
        "sheet_id": "SHEET-11",
        "filename": "Gemini_Generated_Image_7f483cdef9a43f26 (2).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 380,
        "ids": [f"UNI-{i:03d}" for i in range(81, 97)],
        "extra_bg_seeds": {
            "UNI-092": [(0.543, 0.511), (0.456, 0.511), (0.351, 0.511), (0.256, 0.510)],
        },
    },
    {
        "sheet_id": "SHEET-12",
        "filename": "Gemini_Generated_Image_7f483cdef9a43f26 (3).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "panel_opaque",
        "max_dim": 540,
        "ids": [f"UNI-{i:03d}" for i in range(97, 113)],
    },
    {
        "sheet_id": "SHEET-13",
        "filename": "Gemini_Generated_Image_eacf61df5e7cf181.jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 380,
        "ids": [f"UNI-{i:03d}" for i in range(113, 129)],
    },
    {
        "sheet_id": "SHEET-14",
        "filename": "Gemini_Generated_Image_eacf61df5e7cf181 (1).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 400,
        "ids": [f"UNI-{i:03d}" for i in range(129, 145)],
        "extra_bg_seeds": {
            "UNI-134": [(0.532, 0.142)],
            "UNI-135": [(0.562, 0.458), (0.460, 0.376), (0.530, 0.381), (0.294, 0.338), (0.312, 0.292)],
        },
    },
    {
        "sheet_id": "SHEET-15",
        "filename": "Gemini_Generated_Image_eacf61df5e7cf181 (2).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 400,
        "ids": [f"UNI-{i:03d}" for i in range(145, 161)],
        "extra_bg_seeds": {
            "UNI-145": [(0.208, 0.577)],
            "UNI-156": [(0.380, 0.355), (0.304, 0.237), (0.567, 0.251)],
        },
    },
    {
        "sheet_id": "SHEET-16",
        "filename": "Gemini_Generated_Image_eacf61df5e7cf181 (3).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P1-{i:03d}" for i in range(25, 41)],
        "extra_bg_seeds": {
            "P1-034": [(0.372, 0.340), (0.657, 0.288)],
        },
    },
    {
        "sheet_id": "SHEET-17",
        "filename": "Gemini_Generated_Image_568ecd07df3e6bb4.jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P1-{i:03d}" for i in range(41, 57)],
        "extra_bg_seeds": {
            "P1-049": [(0.396, 0.326), (0.610, 0.329), (0.638, 0.434), (0.605, 0.171), (0.418, 0.213)],
        },
    },
    {
        "sheet_id": "SHEET-18",
        "filename": "Gemini_Generated_Image_568ecd07df3e6bb4 (1).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P1-{i:03d}" for i in range(57, 73)],
        "extra_bg_seeds": {
            "P1-057": [(0.443, 0.588), (0.679, 0.463), (0.453, 0.463), (0.656, 0.629), (0.530, 0.488)],
        },
    },
    {
        "sheet_id": "SHEET-26",
        "filename": "Gemini_Generated_Image_568ecd07df3e6bb4 (2).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P2-{i:03d}" for i in range(13, 29)],
    },
    {
        "sheet_id": "SHEET-27",
        "filename": "Gemini_Generated_Image_568ecd07df3e6bb4 (3).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P2-{i:03d}" for i in range(29, 45)],
        "extra_bg_seeds": {
            "P2-034": [(0.661, 0.390)],
        },
    },
    {
        "sheet_id": "SHEET-29",
        "filename": "Gemini_Generated_Image_568ecd07df3e6bb4 (4).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P2-{i:03d}" for i in range(61, 77)],
        "extra_bg_seeds": {
            "P2-063": [(0.675, 0.363)],
        },
    },
    {
        "sheet_id": "SHEET-36",
        "filename": "Gemini_Generated_Image_568ecd07df3e6bb4 (5).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P3-{i:03d}" for i in range(25, 41)],
    },
    {
        "sheet_id": "SHEET-38",
        "filename": "Gemini_Generated_Image_568ecd07df3e6bb4 (6).jpeg",
        "rows": 4,
        "cols": 4,
        "mode": "cutout",
        "max_dim": 440,
        "ids": [f"P3-{i:03d}" for i in range(57, 73)],
    },
    {
        "sheet_id": "SB-KNUCKLE",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (8).jpeg",
        "rows": 2,
        "cols": 2,
        "mode": "panel_opaque",
        "max_dim": 620,
        "ids": ["SB-KNUCKLE-01", "SB-KNUCKLE-02", "SB-KNUCKLE-03", "SB-KNUCKLE-04"],
        "custom_meta": {
            "SB-KNUCKLE-01": ("Knuckle Storyboard 1 - Cracking Hands Hook", "Pillar 1", "Storyboard", "knuckle crack myth arthritis"),
            "SB-KNUCKLE-02": ("Knuckle Storyboard 2 - X-Ray Fracture Myth X", "Pillar 1", "Storyboard", "knuckle x-ray myth busted fracture"),
            "SB-KNUCKLE-03": ("Knuckle Storyboard 3 - Synovial Fluid Cavitation Bubble", "Pillar 1", "Storyboard", "knuckle joint synovial fluid gas bubble cavitation"),
            "SB-KNUCKLE-04": ("Knuckle Storyboard 4 - Zero Arthritis Verified Check", "Pillar 1", "Storyboard", "knuckle safe healthy check thumbs up"),
        },
    },
    {
        "sheet_id": "SB-METAL",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (9).jpeg",
        "rows": 2,
        "cols": 2,
        "mode": "panel_opaque",
        "max_dim": 620,
        "ids": ["SB-METAL-01", "SB-METAL-02", "SB-METAL-03", "SB-METAL-04"],
        "custom_meta": {
            "SB-METAL-01": ("Thermal Storyboard 1 - Metal vs Wood 20C Touch", "Pillar 2", "Storyboard", "metal spoon wood temperature 20c icy"),
            "SB-METAL-02": ("Thermal Storyboard 2 - Identical 20C Thermometers Paradox", "Pillar 2", "Storyboard", "thermometer metal wood room temperature paradox"),
            "SB-METAL-03": ("Thermal Storyboard 3 - Fast vs Slow Heat Conductivity Cutaway", "Pillar 2", "Storyboard", "thermal conductivity metal electron heat transfer wood insulator"),
            "SB-METAL-04": ("Thermal Storyboard 4 - Brain Thermoreceptor Heat Escape Truth", "Pillar 2", "Storyboard", "brain thermoreceptor heat escape temperature"),
        },
    },
    {
        "sheet_id": "SB-POWERLINE",
        "filename": "Gemini_Generated_Image_692bc6ec0035431f (10).jpeg",
        "rows": 2,
        "cols": 2,
        "mode": "panel_opaque",
        "max_dim": 620,
        "ids": ["SB-POWERLINE-01", "SB-POWERLINE-02", "SB-POWERLINE-03", "SB-POWERLINE-04"],
        "custom_meta": {
            "SB-POWERLINE-01": ("Powerline Storyboard 1 - Running From Snapped Wire Danger", "Pillar 3", "Storyboard", "downed power line wire run spark voltage"),
            "SB-POWERLINE-02": ("Powerline Storyboard 2 - Step Potential Current Across Stride", "Pillar 3", "Storyboard", "step potential stride voltage legs electrocute"),
            "SB-POWERLINE-03": ("Powerline Storyboard 3 - Concentric Ground Voltage Rings", "Pillar 3", "Storyboard", "concentric voltage rings ground potential"),
            "SB-POWERLINE-04": ("Powerline Storyboard 4 - Bunny Hop Feet Together Safe Escape", "Pillar 3", "Storyboard", "bunny hop shuffle feet together safe escape"),
        },
    },
]
# Animated GIF loop sheets mapped to existing Pillar sprites
GIF_SPECS: List[Dict[str, Any]] = [
    {
        "gif_id": "GIF-SHEET-05",
        "filename": "Gemini_Generated_Gif_10bc06cfbc5a7e26.gif",
        "width": 640,
        "height": 360,
        "frames": 30,
        "sample_step": 3,
        "fps": 4.0,
        "rows": 3,
        "cols": 4,
        "ids": [f"P1-{i:03d}" for i in range(13, 25)],
    }
]


def _key_cell_to_rgba(
    cell: np.ndarray,
    extra_seeds: Optional[List[Tuple[float, float]]] = None,
) -> Tuple[np.ndarray, np.ndarray, Tuple[int, int, int, int]]:
    """Keys exterior near-white background and returns full-size (rgb, alpha, tight_bbox)."""
    ch, cw, _ = cell.shape
    cmin = cell.min(axis=2)
    cmax = cell.max(axis=2)
    sat = cmax.astype(np.int16) - cmin.astype(np.int16)
    bg_cand = (cmin >= 222) & (sat <= 30)
    is_bg = _flood_fill_bg(bg_cand, extra_seeds=extra_seeds)

    alpha = np.where(is_bg, 0.0, 255.0).astype(np.float32)
    pad = np.pad(is_bg, 1, mode="constant", constant_values=True)
    edge_ring = (pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]) & (~is_bg)
    luma = cell.mean(axis=2)
    bright_edge = edge_ring & (luma >= 150) & (sat <= 38)
    alpha[bright_edge] = np.clip((242.0 - luma[bright_edge]) / 92.0 * 255.0, 12.0, 225.0)

    rgb = cell.astype(np.float32)
    a_norm = alpha / 255.0
    semi = (alpha > 0) & (alpha < 254) & (luma >= 170)
    if np.any(semi):
        for c in range(3):
            chan = rgb[:, :, c]
            decontam = (chan - 255.0 * (1.0 - a_norm)) / np.maximum(a_norm, 0.15)
            chan[semi] = np.clip(decontam[semi], 0.0, 255.0)

    fg_y, fg_x = np.where(alpha > 12)
    if fg_y.size == 0 or fg_x.size == 0:
        raise ValueError("Empty sprite cutout after background keying.")
    y0 = max(0, int(fg_y.min()) - 6)
    y1 = min(ch, int(fg_y.max()) + 7)
    x0 = max(0, int(fg_x.min()) - 6)
    x1 = min(cw, int(fg_x.max()) + 7)
    return rgb, alpha, (y0, y1, x0, x1)


def decode_gif_frames(path: Path, width: int = 640, height: int = 360) -> np.ndarray:
    """Decodes an animated GIF into an (F, H, W, 3) uint8 numpy array via ffmpeg."""
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        timeout=30,
    )
    frame_bytes = width * height * 3
    if len(raw) % frame_bytes != 0 or len(raw) == 0:
        raise ValueError(f"Unexpected GIF decoded size for {path.name}: {len(raw)}")
    n_frames = len(raw) // frame_bytes
    return np.frombuffer(raw, dtype=np.uint8).reshape((n_frames, height, width, 3))


def decode_jpeg_rgb(path: Path, width: int = 2720, height: int = 1530) -> np.ndarray:
    """Decodes a JPEG file into an (H, W, 3) uint8 numpy array via ffmpeg."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required to decode New KIt JPEGs.")
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        timeout=30,
    )
    arr = np.frombuffer(raw, dtype=np.uint8)
    expected = width * height * 3
    if arr.size != expected:
        raise ValueError(f"Unexpected decoded size for {path.name}: {arr.size} != {expected}")
    return arr.reshape((height, width, 3))


def encode_png(rgba_or_rgb: np.ndarray) -> bytes:
    """Encodes an (H, W, 3) or (H, W, 4) uint8 numpy array as a compressed PNG."""
    h, w, ch = rgba_or_rgb.shape
    if ch not in (3, 4):
        raise ValueError(f"Expected 3 or 4 channels, got {ch}")
    color_type = 2 if ch == 3 else 6

    # Use PNG filter type 1 (Sub) per scanline for crisp lossless compression of flat-vector art
    arr = np.ascontiguousarray(rgba_or_rgb, dtype=np.uint8)
    sub = np.empty_like(arr)
    sub[:, 0, :] = arr[:, 0, :]
    sub[:, 1:, :] = (arr[:, 1:, :].astype(np.int16) - arr[:, :-1, :].astype(np.int16)) & 0xFF
    raw_rows = b"".join(b"\x01" + sub[y].tobytes() for y in range(h))
    compressed = zlib.compress(raw_rows, level=9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )


def resize_area_or_bilinear(arr: np.ndarray, max_dim: int) -> np.ndarray:
    """Downscales image cleanly with box-area averaging + bilinear sampling if larger than max_dim."""
    h, w = arr.shape[:2]
    longest = max(h, w)
    if longest <= max_dim:
        return arr

    scale = max_dim / float(longest)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    # Premultiply alpha if RGBA so transparent edges don't bleed black/white during resampling
    ch = arr.shape[2]
    work = arr.astype(np.float32)
    if ch == 4:
        alpha = work[:, :, 3:4] / 255.0
        work[:, :, :3] *= alpha

    # Fast bilinear interpolation in numpy
    ys = (np.arange(new_h, dtype=np.float32) + 0.5) * (h / float(new_h)) - 0.5
    xs = (np.arange(new_w, dtype=np.float32) + 0.5) * (w / float(new_w)) - 0.5
    ys = np.clip(ys, 0, h - 1)
    xs = np.clip(xs, 0, w - 1)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    wy = (ys - y0)[:, None, None]
    wx = (xs - x0)[None, :, None]

    top = work[y0][:, x0] * (1.0 - wx) + work[y0][:, x1] * wx
    bot = work[y1][:, x0] * (1.0 - wx) + work[y1][:, x1] * wx
    out = top * (1.0 - wy) + bot * wy

    if ch == 4:
        a = np.clip(out[:, :, 3:4], 0.0, 255.0)
        nz = a > 1.0
        rgb = np.zeros_like(out[:, :, :3])
        np.divide(out[:, :, :3] * 255.0, np.where(nz, a, 1.0), out=rgb)
        out[:, :, :3] = np.where(nz, rgb, 0.0)
        out[:, :, 3:4] = a

    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def find_grid_cuts(arr: np.ndarray, rows: int, cols: int) -> Tuple[List[int], List[int]]:
    """Finds whitespace valley boundaries dividing a sheet into rows x cols cells."""
    h, w, _ = arr.shape
    # Ink/foreground density per row & col
    fg = np.any(arr < 240, axis=2)
    row_dens = fg.sum(axis=1)
    col_dens = fg.sum(axis=0)

    def _cuts(dens: np.ndarray, total: int, parts: int) -> List[int]:
        cuts = [0]
        for k in range(1, parts):
            approx = int(round(total * k / parts))
            win = max(25, total // (parts * 6))
            lo = max(1, approx - win)
            hi = min(total - 1, approx + win)
            sub = dens[lo:hi]
            min_v = sub.min()
            # Take center of minimal-density gutter
            cands = np.where(sub <= min_v + 2)[0]
            mid = int(round(float(cands.mean()))) + lo
            cuts.append(mid)
        cuts.append(total)
        return cuts

    return _cuts(row_dens, h, rows), _cuts(col_dens, w, cols)


def _flood_fill_bg(bg_cand: np.ndarray, extra_seeds: Optional[List[Tuple[float, float]]] = None) -> np.ndarray:
    """Fast scanline flood-fill of near-white exterior regions seeded from cell borders."""
    ch, cw = bg_cand.shape
    cand = bg_cand.tolist()
    visited = [[False] * cw for _ in range(ch)]
    q = deque()

    def seed(y: int, x: int) -> None:
        if 0 <= y < ch and 0 <= x < cw and cand[y][x] and not visited[y][x]:
            visited[y][x] = True
            q.append((y, x))

    for x in range(cw):
        seed(0, x)
        seed(ch - 1, x)
    for y in range(ch):
        seed(y, 0)
        seed(y, cw - 1)
    if extra_seeds:
        for sx, sy in extra_seeds:
            seed(min(ch - 1, max(0, int(round(sy * ch)))), min(cw - 1, max(0, int(round(sx * cw)))))

    while q:
        y, x = q.popleft()
        row_c = cand[y]
        row_v = visited[y]
        # Scan left & right along row
        xl = x
        while xl > 0 and row_c[xl - 1] and not row_v[xl - 1]:
            xl -= 1
            row_v[xl] = True
        xr = x
        while xr + 1 < cw and row_c[xr + 1] and not row_v[xr + 1]:
            xr += 1
            row_v[xr] = True
        for ny in (y - 1, y + 1):
            if 0 <= ny < ch:
                nc = cand[ny]
                nv = visited[ny]
                for nx in range(xl, xr + 1):
                    if nc[nx] and not nv[nx]:
                        nv[nx] = True
                        q.append((ny, nx))

    return np.array(visited, dtype=bool)


def cutout_transparent_sprite(
    cell: np.ndarray,
    extra_seeds: Optional[List[Tuple[float, float]]] = None,
    max_dim: int = 520,
) -> np.ndarray:
    """Keys exterior near-white background to transparent RGBA using border flood-fill."""
    rgb, alpha, (y0, y1, x0, x1) = _key_cell_to_rgba(cell, extra_seeds=extra_seeds)
    rgba = np.dstack([
        np.clip(np.rint(rgb[y0:y1, x0:x1]), 0, 255).astype(np.uint8),
        np.clip(np.rint(alpha[y0:y1, x0:x1]), 0, 255).astype(np.uint8),
    ])
    return resize_area_or_bilinear(rgba, max_dim=max_dim)


def extract_gif_loops(assets: Dict[str, Dict[str, Any]], csv_meta: Dict[str, Dict[str, str]]) -> None:
    """Extracts 12 animated sprite-strip PNGs (<Asset_ID>_anim.png) from GIF_SPECS."""
    for spec in GIF_SPECS:
        src_path = NEW_KIT_DIR / spec["filename"]
        if not src_path.exists():
            continue
        frames = decode_gif_frames(src_path, width=spec["width"], height=spec["height"])
        step = max(1, int(spec.get("sample_step", 3)))
        sampled = frames[::step]
        n_samp = len(sampled)
        r_cuts, c_cuts = find_grid_cuts(sampled[0], spec["rows"], spec["cols"])
        ids = spec["ids"]
        extra_seeds_map = spec.get("extra_bg_seeds", {})

        idx = 0
        for r in range(spec["rows"]):
            for c in range(spec["cols"]):
                aid = ids[idx]
                idx += 1
                anim_id = f"{aid}_anim"
                keyed_frames = []
                min_y0, max_y1 = 10**9, 0
                min_x0, max_x1 = 10**9, 0
                for f_idx in range(n_samp):
                    cell = sampled[f_idx][r_cuts[r]:r_cuts[r + 1], c_cuts[c]:c_cuts[c + 1]]
                    rgb, alpha, (y0, y1, x0, x1) = _key_cell_to_rgba(cell, extra_seeds=extra_seeds_map.get(aid))
                    min_y0 = min(min_y0, y0)
                    max_y1 = max(max_y1, y1)
                    min_x0 = min(min_x0, x0)
                    max_x1 = max(max_x1, x1)
                    keyed_frames.append((rgb, alpha))

                tile_h = max_y1 - min_y0
                tile_w = max_x1 - min_x0
                # Upscale each animated tile cleanly (2x up to ~280px max dim per frame) for sharp canvas compositing
                scale_factor = min(2.2, 280.0 / max(tile_h, tile_w))
                out_tiles = []
                for rgb, alpha in keyed_frames:
                    crop_rgba = np.dstack([
                        np.clip(np.rint(rgb[min_y0:max_y1, min_x0:max_x1]), 0, 255).astype(np.uint8),
                        np.clip(np.rint(alpha[min_y0:max_y1, min_x0:max_x1]), 0, 255).astype(np.uint8),
                    ])
                    target_dim = max(32, int(round(max(tile_h, tile_w) * scale_factor)))
                    out_tiles.append(resize_area_or_bilinear(crop_rgba, max_dim=target_dim))

                th, tw, _ = out_tiles[0].shape
                strip = np.concatenate(out_tiles, axis=1)
                png_bytes = encode_png(strip)
                out_file = SPRITES_DIR / f"{anim_id}.png"
                out_file.write_bytes(png_bytes)

                parent_info = assets.get(aid, {})
                row_meta = csv_meta.get(aid, {})
                pillar = parent_info.get("pillar") or row_meta.get("Pillar", "")
                cat = parent_info.get("category") or row_meta.get("Category", "")
                name = parent_info.get("name") or row_meta.get("Asset_Name", aid)
                kw = parent_info.get("keywords") or f"{name} {cat}".lower()

                assets[anim_id] = {
                    "asset_id": anim_id,
                    "sheet_id": spec["gif_id"],
                    "file": f"sprites/{anim_id}.png",
                    "name": f"{name} (Animated Loop)",
                    "pillar": pillar,
                    "category": cat,
                    "variants": "Animated loop strip",
                    "keywords": kw,
                    "mode": "anim_strip",
                    "is_anim_strip": True,
                    "anim_parent": aid,
                    "anim_frames": n_samp,
                    "anim_fps": float(spec.get("fps", 4.0)),
                    "frame_width": int(tw),
                    "frame_height": int(th),
                    "width": int(strip.shape[1]),
                    "height": int(strip.shape[0]),
                    "channels": 4,
                    "bytes": len(png_bytes),
                    "sha256": hashlib.sha256(png_bytes).hexdigest(),
                }
                if aid in assets:
                    assets[aid]["anim_id"] = anim_id
        print(f"[slice_kit_assets] Extracted {len(ids):2d} animated strips from {spec['gif_id']} ({spec['filename']})")


def crop_opaque_panel(cell: np.ndarray, max_dim: int = 720, round_corners: bool = False) -> np.ndarray:
    """Crops outer white margin off a bordered card/panel while preserving interior whites."""
    ch, cw, _ = cell.shape
    non_white = np.any(cell < 240, axis=2)
    row_hit = np.where(non_white.sum(axis=1) >= max(8, int(cw * 0.04)))[0]
    col_hit = np.where(non_white.sum(axis=0) >= max(8, int(ch * 0.04)))[0]
    if row_hit.size == 0 or col_hit.size == 0:
        raise ValueError("Empty opaque panel cell.")

    # Trim 4px inward from detected outer anti-aliased edge to remove white scanner fringe
    y0 = min(ch - 2, int(row_hit.min()) + 4)
    y1 = max(y0 + 2, int(row_hit.max()) - 3)
    x0 = min(cw - 2, int(col_hit.min()) + 4)
    x1 = max(x0 + 2, int(col_hit.max()) - 3)

    cropped = cell[y0:y1, x0:x1]
    if not round_corners:
        return resize_area_or_bilinear(cropped, max_dim=max_dim)

    # For SHEET-08 comparison cards, give clean 14px rounded alpha corners
    resized = resize_area_or_bilinear(cropped, max_dim=max_dim)
    rh, rw, _ = resized.shape
    rad = min(18, max(8, int(min(rh, rw) * 0.04)))
    alpha = np.full((rh, rw), 255, dtype=np.uint8)
    yy, xx = np.ogrid[:rh, :rw]
    for cy, cx in [(rad, rad), (rad, rw - 1 - rad), (rh - 1 - rad, rad), (rh - 1 - rad, rw - 1 - rad)]:
        corner_y = (yy < rad) if cy == rad else (yy > rh - 1 - rad)
        corner_x = (xx < rad) if cx == rad else (xx > rw - 1 - rad)
        mask = corner_y & corner_x & (((yy - cy) ** 2 + (xx - cx) ** 2) > rad ** 2)
        alpha[mask] = 0
    return np.dstack([resized, alpha])


def load_csv_catalog() -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    if not CSV_PATH.exists():
        return out
    with open(CSV_PATH, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            aid = str(row.get("Asset_ID") or "").strip()
            if aid:
                out[aid] = row
    return out


def extract_all() -> Dict[str, Any]:
    """Slices all New KIt sheets into assets/kit/sprites/*.png and writes catalog.json."""
    csv_meta = load_csv_catalog()
    SPRITES_DIR.mkdir(parents=True, exist_ok=True)
    # Clean stale PNGs before re-extracting
    for old_png in SPRITES_DIR.glob("*.png"):
        old_png.unlink()

    assets: Dict[str, Dict[str, Any]] = {}
    for spec in SHEET_SPECS:
        src_path = NEW_KIT_DIR / spec["filename"]
        if not src_path.exists():
            raise FileNotFoundError(f"Missing New KIt sheet: {src_path}")

        img = decode_jpeg_rgb(src_path)
        r_cuts, c_cuts = find_grid_cuts(img, spec["rows"], spec["cols"])
        ids = spec["ids"]
        mode = spec["mode"]
        max_dim = spec["max_dim"]
        extra_seeds_map = spec.get("extra_bg_seeds", {})
        custom_meta = spec.get("custom_meta", {})

        idx = 0
        for r in range(spec["rows"]):
            for c in range(spec["cols"]):
                aid = ids[idx]
                idx += 1
                cell = img[r_cuts[r]:r_cuts[r + 1], c_cuts[c]:c_cuts[c + 1]]

                if mode == "cutout":
                    out_arr = cutout_transparent_sprite(
                        cell,
                        extra_seeds=extra_seeds_map.get(aid),
                        max_dim=max_dim,
                    )
                elif mode == "panel_pair":
                    out_arr = crop_opaque_panel(cell, max_dim=max_dim, round_corners=True)
                else:
                    out_arr = crop_opaque_panel(cell, max_dim=max_dim, round_corners=False)

                png_bytes = encode_png(out_arr)
                out_file = SPRITES_DIR / f"{aid}.png"
                out_file.write_bytes(png_bytes)

                row_meta = csv_meta.get(aid, {})
                if aid in custom_meta:
                    name, pillar, cat, kw = custom_meta[aid]
                    variants = "Storyboard panel"
                else:
                    name = row_meta.get("Asset_Name", aid)
                    pillar = row_meta.get("Pillar", "")
                    cat = row_meta.get("Category", "")
                    variants = row_meta.get("Pose_State_Variants", "")
                    kw = f"{name} {cat} {variants}".lower()

                oh, ow, och = out_arr.shape
                assets[aid] = {
                    "asset_id": aid,
                    "sheet_id": spec["sheet_id"],
                    "file": f"sprites/{aid}.png",
                    "name": name,
                    "pillar": pillar,
                    "category": cat,
                    "variants": variants,
                    "keywords": kw,
                    "mode": mode,
                    "width": int(ow),
                    "height": int(oh),
                    "channels": int(och),
                    "bytes": len(png_bytes),
                    "sha256": hashlib.sha256(png_bytes).hexdigest(),
                }
        print(f"[slice_kit_assets] Extracted {len(ids):2d} assets from {spec['sheet_id']} ({spec['filename']})")

    extract_gif_loops(assets, csv_meta)

    catalog = {
        "version": 1,
        "source": "TED-Ed x Life Noggin New KIt",
        "total_assets": len(assets),
        "assets": assets,
    }
    CATALOG_PATH.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    total_mb = sum(a["bytes"] for a in assets.values()) / (1024 * 1024)
    print(f"[slice_kit_assets] Wrote {len(assets)} sprites ({total_mb:.2f} MB) -> {CATALOG_PATH}")
    return catalog


def verify_catalog() -> bool:
    """Verifies assets/kit/catalog.json and every referenced PNG file & SHA-256."""
    if not CATALOG_PATH.exists():
        print(f"ERROR: Missing {CATALOG_PATH}")
        return False
    cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    assets = cat.get("assets", {})
    if not assets:
        print("ERROR: Catalog has 0 assets.")
        return False

    for aid, info in assets.items():
        fp = OUT_DIR / info["file"]
        if not fp.exists():
            print(f"ERROR: Missing sprite file {fp}")
            return False
        raw = fp.read_bytes()
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            print(f"ERROR: Invalid PNG signature in {fp}")
            return False
        digest = hashlib.sha256(raw).hexdigest()
        if digest != info.get("sha256"):
            print(f"ERROR: SHA-256 mismatch for {aid}")
            return False
        if info.get("width", 0) < 32 or info.get("height", 0) < 32:
            print(f"ERROR: Suspiciously tiny dimensions for {aid}: {info.get('width')}x{info.get('height')}")
            return False

    print(f"[verify_catalog] OK: {len(assets)} PNG sprites verified with intact SHA-256 hashes.")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Slice and verify New KIt sprites.")
    ap.add_argument("--verify", action="store_true", help="Verify committed assets/kit/sprites/*.png against catalog.json")
    args = ap.parse_args()
    if args.verify:
        return 0 if verify_catalog() else 1
    extract_all()
    return 0 if verify_catalog() else 1


if __name__ == "__main__":
    sys.exit(main())
