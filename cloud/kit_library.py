#!/usr/bin/env python3
"""Catalog Loader & Semantic Sprite Resolver for the TED-Ed x Life Noggin Asset Kit.

Loads pre-sliced sprites from `assets/kit/catalog.json` and resolves per-beat
visual asset bundles (subject sprite, host actor pose, circular reaction badge,
motion FX overlay, UI stamp, and stage backdrop) for both Gemini-selected
`asset_ids` and deterministic offline curriculum topics.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
KIT_DIR = ROOT / "assets" / "kit"
CATALOG_FILE = KIT_DIR / "catalog.json"

_CATALOG_CACHE: Optional[Tuple[int, Dict[str, Any]]] = None

# Keyword-to-Asset_ID table ordered from most specific topic phrases to general concepts.
# Each tuple: (keywords_tuple, candidate_asset_ids_tuple)
SUBJECT_KEYWORD_RULES: List[Tuple[Tuple[str, ...], Tuple[str, ...]]] = [
    # Bespoke 4-panel Storyboard Hero Sets
    (("knuckle", "cavitation", "synovial"), ("SB-KNUCKLE-01", "SB-KNUCKLE-02", "SB-KNUCKLE-03", "SB-KNUCKLE-04", "P1-005")),
    (("metal spoon", "wooden spoon", "conductivity", "feels colder", "feels icy"), ("SB-METAL-01", "SB-METAL-02", "SB-METAL-03", "SB-METAL-04", "P2-012")),
    (("downed power", "power wire", "power line", "step potential", "electrocutes"), ("SB-POWERLINE-01", "SB-POWERLINE-02", "SB-POWERLINE-03", "SB-POWERLINE-04", "P3-007", "P3-015")),

    # Pillar 1: Human Body Mechanics & Everyday Myths
    (("funny bone", "ulnar", "elbow", "pinky"), ("P1-038", "P1-004", "P1-011", "UNI-084", "P1-005")),
    (("brain freeze", "ice cream", "palate", "sphenopalatine"), ("P1-037", "P1-001", "P1-026", "UNI-087")),
    (("coffee", "caffeine", "adenosine", "espresso"), ("P1-013", "P1-015", "P1-030", "P1-001")),
    (("synapse", "neurotransmitter", "receptor", "amygdala", "hippocampus", "prefrontal"), ("P1-031", "P1-030", "P1-026", "P1-027", "P1-025", "P1-029")),
    (("finger", "wrinkle", "prune", "wet-grip", "tread"), ("P1-010", "P1-012", "P1-005", "UNI-085")),
    (("pins and needles", "cross-legged", "tingle", "numb", "compressed nerve"), ("P1-038", "P1-034", "P1-011", "P1-012", "UNI-084")),
    (("recorded voice", "skull bone", "bone conduction", "voice"), ("P2-035", "P1-050", "P1-007", "P2-010", "P1-024")),
    (("ear", "eardrum", "eustachian", "airplane", "swallow", "bell", "cathedral"), ("P1-007", "P2-034", "P2-010", "P1-060")),
    (("spine", "vertebra", "disc", "taller", "shrink", "morning", "bedtime"), ("P1-054", "P1-008", "P1-017", "UNI-064", "P1-015")),
    (("hiccup", "diaphragm", "spasm", "holding your breath"), ("P1-049", "P1-003", "P1-008", "UNI-074")),
    (("stomach", "gastric", "acid", "mucus", "belly", "gum"), ("P1-009", "P1-018", "UNI-063")),
    (("pupil", "iris", "blink", "eyelid", "twitch", "eye", "vision", "strobe"), ("P1-006", "P1-019", "P2-013", "UNI-092", "P1-001")),
    (("dream", "rem", "melatonin", "insomnia", "sleep", "alarm", "circadian"), ("P1-032", "P1-035", "P1-015", "P1-039", "P1-001")),
    (("yawn", "tired", "overheating", "phantom", "buzz"), ("P1-036", "P1-040", "P1-001", "P1-024", "P1-039")),
    (("pain", "reflex", "stove", "stubbed toe", "spinal"), ("P1-034", "P1-033", "P1-038", "UNI-084")),
    (("spicy", "chili", "capsaicin", "tongue", "burn", "heat"), ("P1-024", "P1-023", "P1-011", "UNI-086")),
    (("goosebump", "follicle", "hair", "skin", "arrector", "sweat"), ("P1-051", "P1-071", "P1-010", "UNI-087")),
    (("nose", "nostril", "sneeze", "sinus", "mucus", "trachea", "epiglottis"), ("P1-059", "P1-060", "P1-058")),
    (("virus", "bacteria", "immune", "macrophage", "antibody", "fever", "infection"), ("P1-068", "P1-069", "P1-065", "P1-066", "P1-070", "P1-023")),
    (("muscle", "bicep", "soreness", "dumbbell", "tendon", "cramp", "bone", "knee"), ("P1-047", "P1-048", "P1-042", "P1-041", "P1-021", "P1-004")),
    (("heart", "blood", "artery", "vein", "oxygen", "hemoglobin", "carbon monoxide", "kidney", "liver"), ("P1-057", "P1-052", "P1-061", "P1-062", "P1-067", "P1-002")),

    # Pillar 2: Everyday Sensory & Physics Paradoxes
    (("prism", "refraction", "rainbow", "bent straw", "snell", "raindrop"), ("P2-025", "P2-001", "P2-003", "UNI-092")),
    (("dress", "checker", "optical", "illusion", "color", "contrast", "polarized", "sunglasses"), ("P2-013", "P2-017", "P2-022", "P2-016", "P2-020")),
    (("sky", "sunset", "scattering", "mirage", "highway", "moon", "horizon", "hologram"), ("P2-026", "P2-027", "P2-023", "P2-024", "P2-028")),
    (("mirror", "reflection", "flip", "left-to-right", "spoon", "concave"), ("P2-021", "P2-011", "UNI-092", "UNI-068")),
    (("wagon wheel", "rims", "spin backward", "strobe", "camera", "dancer"), ("P2-015", "P2-014", "P2-002", "P2-005", "UNI-076")),
    (("raw egg", "hard-boiled", "spins", "bicycle", "balances", "gyroscope"), ("P2-005", "P1-028", "UNI-135", "UNI-136")),
    (("blowing", "bernoulli", "shower curtain", "paper strip", "airfoil", "lift", "wide lips", "pursed lips", "straw"), ("P2-061", "P2-062", "P2-006", "P1-024", "UNI-082")),
    (("teapot", "coanda", "oobleck", "cornstarch", "ketchup", "siphon", "vortex", "capillary"), ("P2-063", "P2-064", "P2-065", "P2-067", "P2-069", "P2-070")),
    (("pouring", "hot water", "cold water", "viscosity", "mpemba", "ice cube", "regelation", "leidenfrost", "skillet", "bubble", "coffee ring"), ("P2-066", "P2-074", "P2-075", "P2-004", "P2-076", "UNI-085")),
    (("surface tension", "buoyancy", "steel ship", "laminar", "turbulent"), ("P2-068", "P2-072", "P2-071", "P2-073")),
    (("metal", "wooden", "subzero", "thermal", "thermometer"), ("P2-012", "UNI-126", "UNI-046", "UNI-087")),
    (("elevator", "weight", "freefall", "vacuum", "feather"), ("P2-008", "P2-007", "P3-004", "P3-014", "UNI-135")),
    (("tuning fork", "sonic boom", "whip", "breaking glass", "resonance", "echo", "reverb", "acoustic", "sound", "pitch", "anechoic", "cricket"), ("P2-033", "P2-031", "P2-042", "P2-037", "P2-034", "P2-044", "P2-010")),
    (("sand", "beach", "dilatancy", "halo"), ("P3-003", "P3-017", "UNI-083")),
    (("tea", "teacup", "stirring", "leaves"), ("P2-004", "P2-063", "P2-075", "UNI-085")),
    (("phone", "vibration", "pocket"), ("P1-019", "UNI-123", "P1-011", "UNI-088")),

    # Pillar 3: Counterintuitive Survival Physics
    (("seawater", "osmosis", "dehydrates"), ("P3-035", "P3-001", "P1-022", "P3-027")),
    (("rip current", "undertow", "ocean", "swimmer", "treading", "float", "life jacket", "iceberg", "whirlpool", "dam", "river"), ("P3-025", "P3-027", "P3-026", "P3-030", "P3-031", "P3-036", "P3-040", "P3-001")),
    (("quicksand", "grain silo", "wheat", "silo", "bridging"), ("P3-003", "P3-017", "UNI-083")),
    (("avalanche", "snow", "air pocket", "cupping", "igloo"), ("P3-071", "P3-006", "P3-022", "P3-064", "UNI-087")),
    (("grease fire", "cooking oil", "oil fire", "pan lid", "fire triangle"), ("P3-057", "P3-058", "P3-059", "P3-005")),
    (("smoke", "house fire", "burning", "crawl", "ceiling", "bedroom door", "doorknob", "backdraft", "stop drop"), ("P3-060", "P3-061", "P3-062", "P3-005", "P3-018", "UNI-093")),
    (("sinking car", "submerged", "flash flood", "canyon", "hydrostatic", "parked car", "car window", "tempered glass", "car exhaust"), ("P3-029", "P3-038", "P3-028", "P3-072", "P3-008", "P3-020")),
    (("tornado", "overpass", "windows", "roof", "venturi"), ("P3-011", "P3-023", "UNI-082", "UNI-045")),
    (("frostbite", "hypothermia", "alcohol", "whiskey", "winter", "freezing", "cold", "cotton", "wool", "mylar", "heatstroke", "wind chill"), ("P3-069", "P3-065", "P3-067", "P3-068", "P3-066", "P3-070", "P3-010", "P3-021")),
    (("lightning", "thunder", "faraday"), ("P3-002", "P3-019", "P2-041", "UNI-084")),
    (("snakebite", "venom", "desert", "ration", "water", "shade"), ("P3-063", "P1-012", "P1-022", "UNI-057")),
    (("crowd crush", "crowd", "surge", "breathing"), ("UNI-062", "UNI-061", "P1-049", "P1-003")),
    (("wildfire", "ember", "forest fire"), ("P3-012", "P3-059", "UNI-086", "UNI-093")),
]

# Backdrop Scene Plate rules (SHEET-12: UNI-097..112)
BACKDROP_KEYWORD_RULES: List[Tuple[Tuple[str, ...], str]] = [
    (("brain", "nerve", "synapse", "yawn", "dream", "blink", "phantom", "ulnar", "funny bone"), "UNI-109"),
    (("blood", "heart", "artery", "vein", "hemoglobin", "carbon monoxide", "alcohol", "venom"), "UNI-108"),
    (("ice", "spoon", "mug", "water", "tea", "egg", "boiling", "chili", "spicy", "stomach", "gum"), "UNI-102"),
    (("bedroom", "morning", "night", "bedtime", "sleep", "alarm"), "UNI-103"),
    (("voice", "mirror", "eyelid", "knuckle", "living"), "UNI-101"),
    (("elevator", "shaft"), "UNI-111"),
    (("car", "highway", "power line", "wire", "wagon", "bicycle", "overpass"), "UNI-105"),
    (("rip current", "ocean", "seawater", "sand", "beach"), "UNI-106"),
    (("avalanche", "mountain", "canyon", "desert", "wildfire", "hiker", "frostbite"), "UNI-107"),
    (("lightning", "tornado", "storm", "smoke", "fire"), "UNI-110"),
    (("crowd", "city", "street"), "UNI-104"),
    (("prism", "thermometer", "metal", "wood", "gravity", "bernoulli", "gyroscope"), "UNI-100"),
]

# Motion FX overlays (SHEET-11: UNI-081..096)
FX_KEYWORD_RULES: List[Tuple[Tuple[str, ...], str]] = [
    (("nerve", "electric", "spark", "lightning", "wire", "shock", "voltage", "synapse"), "UNI-084"),
    (("water", "liquid", "ocean", "flood", "sweat", "pour", "wet", "splash", "fluid"), "UNI-085"),
    (("hot", "burn", "heat", "fire", "flame", "spicy", "chili", "acid", "sauna"), "UNI-086"),
    (("cold", "ice", "freeze", "frost", "snow", "avalanche", "winter", "subzero"), "UNI-087"),
    (("sound", "voice", "ear", "echo", "pop", "ring", "bell", "pitch", "frequency"), "UNI-088"),
    (("smoke", "gas", "steam", "vapor", "carbon monoxide"), "UNI-093"),
    (("shatter", "crack", "myth", "break", "snap"), "UNI-094"),
    (("mirror", "eye", "light", "pupil", "optic", "prism"), "UNI-092"),
    (("spin", "gravity", "magnetic", "orbit", "bubble", "pressure"), "UNI-095"),
]


def load_kit_catalog(catalog_path: Optional[Path] = None) -> Dict[str, Any]:
    """Loads and caches assets/kit/catalog.json."""
    global _CATALOG_CACHE
    target = Path(catalog_path) if catalog_path else CATALOG_FILE
    if not target.exists():
        return {"version": 1, "total_assets": 0, "assets": {}}
    mtime = target.stat().st_mtime_ns
    if _CATALOG_CACHE and _CATALOG_CACHE[0] == mtime:
        return _CATALOG_CACHE[1]
    data = json.loads(target.read_text(encoding="utf-8"))
    _CATALOG_CACHE = (mtime, data)
    return data


def get_kit_assets(catalog_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    return load_kit_catalog(catalog_path).get("assets", {})


def get_sprite_path(asset_id: str, catalog_path: Optional[Path] = None) -> Optional[Path]:
    assets = get_kit_assets(catalog_path)
    info = assets.get(str(asset_id or "").strip())
    if not info:
        return None
    base = Path(catalog_path).parent if catalog_path else KIT_DIR
    fp = base / info["file"]
    return fp if fp.exists() else None


def _pick_first_matching(
    text_l: str,
    rules: List[Tuple[Tuple[str, ...], Any]],
    assets: Dict[str, Dict[str, Any]],
    exclude: Optional[set] = None,
) -> Optional[str]:
    excl = exclude or set()
    best_score = 0
    best_cands: List[str] = []
    for kws, cands in rules:
        score = sum(1 for kw in kws if kw in text_l)
        if score > best_score:
            cand_list = [cands] if isinstance(cands, str) else list(cands)
            valid = [c for c in cand_list if c in assets and c not in excl]
            if valid:
                best_score = score
                best_cands = valid
    if best_cands:
        return best_cands[0]
    return None


def select_topic_storyboard_set(topic: str, lines: List[Dict[str, Any]], assets: Dict[str, Dict[str, Any]]) -> List[str]:
    """Returns 4-panel SB-* storyboard IDs if the topic directly matches one of the bespoke storyboards."""
    full_l = (topic + " " + " ".join(str(l.get("text", "")) for l in lines)).lower()
    if any(k in full_l for k in ("knuckle", "cavitation", "synovial")):
        ids = ["SB-KNUCKLE-01", "SB-KNUCKLE-02", "SB-KNUCKLE-03", "SB-KNUCKLE-04"]
        if all(i in assets for i in ids):
            return ids
    if ("metal" in full_l and "wood" in full_l) or "thermal conductivity" in full_l:
        ids = ["SB-METAL-01", "SB-METAL-02", "SB-METAL-03", "SB-METAL-04"]
        if all(i in assets for i in ids):
            return ids
    if any(k in full_l for k in ("downed power", "power wire", "power line", "step potential")):
        ids = ["SB-POWERLINE-01", "SB-POWERLINE-02", "SB-POWERLINE-03", "SB-POWERLINE-04"]
        if all(i in assets for i in ids):
            return ids
    return []


def select_backdrop_for_topic(topic: str, lines: List[Dict[str, Any]], is_dark: bool, assets: Dict[str, Dict[str, Any]]) -> str:
    """Selects an atmospheric stage backdrop plate (UNI-097..112) matching topic setting."""
    full_l = (topic + " " + " ".join(str(l.get("text", "")) for l in lines)).lower()
    matched = _pick_first_matching(full_l, BACKDROP_KEYWORD_RULES, assets)
    if matched:
        return matched
    return "UNI-097" if (is_dark and "UNI-097" in assets) else ("UNI-098" if "UNI-098" in assets else "")


def resolve_beat_assets(
    topic: str,
    title: str,
    line_text: str,
    beat_idx: int,
    total_beats: int,
    theme: str = "",
    visual_dict: Optional[Dict[str, Any]] = None,
    used_primary_ids: Optional[List[str]] = None,
    storyboard_set: Optional[List[str]] = None,
    seed_int: int = 0,
) -> Dict[str, Any]:
    """Resolves a complete set of New KIt Asset_IDs for one script beat."""
    assets = get_kit_assets()
    vis = visual_dict or {}
    used_list = used_primary_ids if used_primary_ids is not None else []
    text_l = f"{topic} {title} {line_text} {vis.get('visual_action', '')}".lower()
    line_l = line_text.lower()

    # 1. Explicit asset_ids from Gemini / config if valid
    explicit_ids = [str(a).strip().upper() for a in (vis.get("asset_ids") or []) if str(a).strip().upper() in assets]

    primary_id = ""
    # Prefer storyboard panel when topic matches a bespoke 4-panel storyboard
    if storyboard_set and total_beats > 0:
        sb_idx = min(len(storyboard_set) - 1, int(beat_idx * len(storyboard_set) / max(1, total_beats)))
        cand_sb = storyboard_set[sb_idx]
        if cand_sb in assets and (cand_sb not in used_list or len(used_list) >= len(storyboard_set)):
            primary_id = cand_sb

    if not primary_id:
        for eid in explicit_ids:
            if eid.endswith("_ANIM"):
                eid = eid[:-5]
            if eid not in assets or assets[eid].get("is_anim_strip"):
                continue
            if eid.startswith(("P1-", "P2-", "P3-", "SB-")) or eid in {
                f"UNI-{k:03d}" for k in list(range(49, 81)) + list(range(113, 161))
            }:
                if eid not in used_list:
                    primary_id = eid
                    break

    if not primary_id:
        # Try line-specific match first, then topic-level match
        primary_id = _pick_first_matching(line_l, SUBJECT_KEYWORD_RULES, assets, exclude=set(used_list)) or ""
    if not primary_id:
        primary_id = _pick_first_matching(text_l, SUBJECT_KEYWORD_RULES, assets, exclude=set(used_list)) or ""
    if not primary_id:
        # Allow repeating topic's best subject only if all matching sprites already appeared once
        primary_id = _pick_first_matching(text_l, SUBJECT_KEYWORD_RULES, assets) or ""

    # On chart / data / UI beats, supplement with Kinetic UI modules (UNI-065..080)
    if not primary_id or (beat_idx > 0 and beat_idx < total_beats - 1 and beat_idx % 2 == 1 and any(k in line_l for k in ("percent", "times", "seconds", "minutes", "pressure", "rate", "speed", "degree", "instead", "actually"))):
        ui_pool = [
            uid for uid in ("UNI-068", "UNI-070", "UNI-069", "UNI-071", "UNI-073", "UNI-074", "UNI-076", "UNI-065", "UNI-067")
            if uid in assets and uid not in used_list
        ]
        if not primary_id and ui_pool:
            primary_id = ui_pool[(seed_int + beat_idx) % len(ui_pool)]

    if primary_id:
        used_list.append(primary_id)

    # 2. Host Pose (SHEET-01: UNI-001..012)
    danger_words = ("myth", "never", "kill", "kills", "fatal", "trap", "deadly", "lethal", "wrong", "hurt", "pain", "shock", "drown", "burn", "crush")
    is_danger = any(w in line_l for w in danger_words)
    is_cold = any(w in line_l for w in ("cold", "ice", "freeze", "freezing", "snow", "hypothermia", "winter"))
    is_hot = any(w in line_l for w in ("hot", "heat", "burn", "chili", "spicy", "boil", "fire", "sweat"))
    is_vertigo = any(w in line_l for w in ("spin", "dizzy", "confus", "paradox", "illusion", "trick", "weird"))

    explicit_pose = str(vis.get("host_pose") or "").strip().upper()
    if explicit_pose in assets and explicit_pose.startswith("UNI-0") and int(explicit_pose.split("-")[1]) <= 12:
        host_pose = explicit_pose
    elif beat_idx == 0:
        host_pose = "UNI-007" if is_danger else "UNI-011"
    elif beat_idx == total_beats - 1:
        host_pose = "UNI-012"
    elif any(k in line_l for k in ("run", "sprint", "escape", "swim", "fast", "rush")):
        host_pose = "UNI-008"
    elif any(k in line_l for k in ("crouch", "crawl", "brace", "impact", "drop", "squeeze")):
        host_pose = "UNI-009"
    elif any(k in line_l for k in ("micro", "tiny", "cell", "scan", "nerve", "look", "inside")):
        host_pose = "UNI-010"
    elif "?" in line_text or any(k in line_l for k in ("why", "how", "think", "assume")):
        host_pose = "UNI-006"
    else:
        host_pose = "UNI-005" if beat_idx % 2 == 1 else "UNI-002"
    if host_pose not in assets:
        host_pose = "UNI-002" if "UNI-002" in assets else ""

    # 3. Circular Reaction PIP Expression (SHEET-02: UNI-017..032)
    explicit_expr = str(vis.get("expression") or "").strip().upper()
    if explicit_expr in assets and explicit_expr.startswith("UNI-0") and 17 <= int(explicit_expr.split("-")[1]) <= 32:
        expression_id = explicit_expr
    elif beat_idx == 0:
        expression_id = "UNI-018" if is_danger else "UNI-017"
    elif beat_idx == total_beats - 1:
        expression_id = "UNI-032"
    elif is_cold:
        expression_id = "UNI-028"
    elif is_hot:
        expression_id = "UNI-029"
    elif is_vertigo:
        expression_id = "UNI-022"
    elif is_danger:
        expression_id = "UNI-025" if "kill" in line_l or "dead" in line_l else "UNI-020"
    elif any(k in line_l for k in ("myth", "wrong", "never", "instead", "actually")):
        expression_id = "UNI-019" if beat_idx <= 2 else "UNI-026"
    else:
        expression_id = "UNI-021" if beat_idx >= total_beats - 2 else "UNI-023"
    if expression_id not in assets:
        expression_id = "UNI-017" if "UNI-017" in assets else ""

    # 4. Overlay Stamp / Vector + Motion FX (SHEET-03 + SHEET-11 + SHEET-13..15 Props/Hands)
    stamp_id = ""
    if beat_idx == total_beats - 1:
        stamp_id = "UNI-036"
    elif is_danger and ("myth" in line_l or "never" in line_l or "not " in line_l or "wrong" in line_l):
        stamp_id = "UNI-114" if ("UNI-114" in assets and beat_idx == 1) else "UNI-037"
    elif is_danger:
        stamp_id = "UNI-035"
    elif any(k in line_l for k in ("minute", "second", "year", "hour", "fast", "instant", "millisecond")):
        stamp_id = "UNI-143" if ("UNI-143" in assets and beat_idx % 2 == 0) else "UNI-039"
    elif any(k in line_l for k in ("decibel", "loud", "sound", "whisper", "echo", "ear")):
        stamp_id = "UNI-120" if ("UNI-120" in assets and "ear" in line_l) else ("UNI-139" if "UNI-139" in assets else "UNI-047")
    elif any(k in line_l for k in ("microscop", "cell", "bacteria", "tiny", "virus", "capillary")):
        stamp_id = "UNI-131" if "UNI-131" in assets else "UNI-034"
    elif any(k in line_l for k in ("pressure", "barometer", "gauge", "drop", "force")):
        stamp_id = "UNI-045"
    elif any(k in line_l for k in ("temperature", "degree", "hot", "cold", "boil", "freeze")):
        stamp_id = "UNI-126" if ("UNI-126" in assets and beat_idx == 1) else "UNI-046"
    elif any(k in line_l for k in ("brain", "nerve", "signal", "pulse", "receptor")):
        stamp_id = "UNI-156" if ("UNI-156" in assets and "receptor" in line_l) else "UNI-047"
    elif any(k in line_l for k in ("chain", "domino", "cascade", "trigger")):
        stamp_id = "UNI-158" if "UNI-158" in assets else "UNI-033"
    elif any(k in line_l for k in ("actually", "instead", "solution", "save", "protect")):
        stamp_id = "UNI-036"
    else:
        stamp_id = "UNI-113" if ("UNI-113" in assets and beat_idx == 0) else ("UNI-033" if beat_idx % 2 == 0 else "UNI-034")
    if stamp_id not in assets:
        stamp_id = ""

    fx_id = _pick_first_matching(line_l, FX_KEYWORD_RULES, assets) or ""
    if not fx_id:
        if beat_idx == 0:
            fx_id = "UNI-081"
        elif "?" in line_text:
            fx_id = "UNI-090"
        elif is_danger:
            fx_id = "UNI-091"
        else:
            fx_id = "UNI-082"
    if fx_id not in assets:
        fx_id = ""

    anim_id = assets.get(primary_id, {}).get("anim_id", "") if primary_id else ""
    anim_info = assets.get(anim_id, {}) if anim_id else {}
    return {
        "primary_id": primary_id,
        "anim_id": anim_id if anim_info else "",
        "anim_frames": int(anim_info.get("anim_frames", 0)),
        "anim_fps": float(anim_info.get("anim_fps", 4.0)),
        "host_pose": host_pose,
        "expression_id": expression_id,
        "stamp_id": stamp_id,
        "fx_id": fx_id,
        "is_storyboard_panel": primary_id.startswith("SB-"),
        "is_pair_card": primary_id.startswith("P3-") and 13 <= int(primary_id.split("-")[1]) <= 24 if primary_id.startswith("P3-") else False,
    }


def format_gemini_kit_prompt(slot_id: str = "1") -> str:
    """Returns a compact Phase-1/2/3/4 Asset_ID summary for Gemini script generation."""
    assets = get_kit_assets()
    if not assets:
        return ""

    pillar_prefix = {"1": "P1-", "2": "P3-", "3": "P2-"}.get(str(slot_id), "P1-")
    pillar_items = [
        f"{aid}({info['name']})"
        for aid, info in assets.items()
        if aid.startswith(pillar_prefix) and not info.get("is_anim_strip")
    ]
    uni_items = [
        f"{aid}({info['name']})"
        for aid, info in assets.items()
        if aid.startswith("UNI-") and not info.get("is_anim_strip") and (
            int(aid.split("-")[1]) <= 12
            or 33 <= int(aid.split("-")[1]) <= 48
            or 65 <= int(aid.split("-")[1]) <= 80
            or 113 <= int(aid.split("-")[1]) <= 160
        )
    ]
    return (
        "\nTED-ED x LIFE NOGGIN VISUAL KIT CATALOG (select matching `asset_ids` per beat when relevant):\n"
        f"- Primary Pillar Sprites ({len(pillar_items)} available): {', '.join(pillar_items[:48])}\n"
        f"- Host Poses (UNI-001..012), Hands (113..128), Lab Props (129..144) & UI/Vectors: {', '.join(uni_items[:44])}\n"
        "- Facial Reactions (expression): UNI-017(Curious), UNI-018(Mind-Blown), UNI-019(Skeptical), "
        "UNI-020(Panic), UNI-021(Eureka), UNI-022(Dizzy), UNI-025(Gasp), UNI-026(Smug), "
        "UNI-028(Cold), UNI-029(Hot), UNI-032(Awestruck).\n"
    )
