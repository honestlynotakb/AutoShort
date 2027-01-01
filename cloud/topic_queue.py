#!/usr/bin/env python3
"""Sequential Topic Queue Manager.

Reads unpublished topics strictly in sequential order from config/topics_queue.jsonl
and persists cursor progress in cloud/state/topic_queue_state.json so videos never
repeat across ephemeral GitHub Actions runs.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from cloud.state_manager import StateManager, atomic_save, get_state_manager, load_json_safe

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_QUEUE_FILE = ROOT / "config" / "topics_queue.jsonl"
QUEUE_STATE_FILENAME = "topic_queue_state.json"
QUEUE_STATE_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_queue_state(queue_file: Optional[Path] = None) -> Dict[str, Any]:
    rel = "config/topics_queue.jsonl"
    if queue_file is not None:
        try:
            rel = str(Path(queue_file).resolve().relative_to(ROOT.resolve())).replace("\\", "/")
        except ValueError:
            rel = str(queue_file)
    return {
        "version": QUEUE_STATE_VERSION,
        "queue_file": rel,
        "global_next_index": 0,
        "slot_cursors": {"1": 0, "2": 0, "3": 0},
        "consumed_ids": [],
        "skipped_ids": [],
        "skip_reasons": {},
        "last_consumed_id": None,
        "last_consumed_at": None,
    }


def load_topic_queue(queue_file: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Loads sequential topics from a JSONL file. Returns [] if missing."""
    path = Path(queue_file) if queue_file is not None else DEFAULT_QUEUE_FILE
    if not path.exists():
        return []
    entries: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line_no, raw in enumerate(f, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, dict) and item.get("topic"):
                    entries.append(item)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path}:{line_no}: {exc}") from exc
    return entries


def get_queue_state_path(state_mgr: Optional[StateManager] = None) -> Path:
    mgr = state_mgr or get_state_manager()
    return mgr.state_dir / QUEUE_STATE_FILENAME


def load_queue_state(
    state_mgr: Optional[StateManager] = None,
    queue_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Loads persisted queue cursor state, initializing defaults when absent."""
    path = get_queue_state_path(state_mgr)
    default = _default_queue_state(queue_file)
    data = load_json_safe(path, None)
    if not isinstance(data, dict):
        return default
    merged = dict(default)
    merged.update(data)
    if not isinstance(merged.get("slot_cursors"), dict):
        merged["slot_cursors"] = {"1": 0, "2": 0, "3": 0}
    if not isinstance(merged.get("consumed_ids"), list):
        merged["consumed_ids"] = []
    if not isinstance(merged.get("skipped_ids"), list):
        merged["skipped_ids"] = []
    if not isinstance(merged.get("skip_reasons"), dict):
        merged["skip_reasons"] = {}
    return merged


def save_queue_state(state_mgr: Optional[StateManager], state: Dict[str, Any]) -> None:
    """Atomically persists queue cursor state."""
    path = get_queue_state_path(state_mgr)
    atomic_save(path, state)


def _advance_cursor_for_index(state: Dict[str, Any], slot_id: str, idx: int, mode: str) -> None:
    next_idx = idx + 1
    if mode == "global":
        if next_idx > int(state.get("global_next_index", 0)):
            state["global_next_index"] = next_idx
    else:
        cursors = state.setdefault("slot_cursors", {})
        cur = int(cursors.get(str(slot_id), 0))
        if next_idx > cur:
            cursors[str(slot_id)] = next_idx


def mark_consumed(
    topic_id: Any,
    state_mgr: Optional[StateManager] = None,
    slot_id: Optional[str] = None,
    queue_index: Optional[int] = None,
    mode: str = "per_slot",
    queue_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Marks a queued topic ID as consumed and advances its sequential cursor."""
    state = load_queue_state(state_mgr, queue_file=queue_file)
    tid = int(topic_id) if isinstance(topic_id, (int, str)) and str(topic_id).isdigit() else topic_id
    if tid not in state["consumed_ids"]:
        state["consumed_ids"].append(tid)
    state["last_consumed_id"] = tid
    state["last_consumed_at"] = _now_iso()
    if queue_index is not None:
        _advance_cursor_for_index(state, str(slot_id or "1"), int(queue_index), mode)
    save_queue_state(state_mgr, state)
    return state


def mark_skipped(
    topic_id: Any,
    reason: str,
    state_mgr: Optional[StateManager] = None,
    slot_id: Optional[str] = None,
    queue_index: Optional[int] = None,
    mode: str = "per_slot",
    queue_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Marks a queued topic ID as skipped so the pipeline advances cleanly."""
    state = load_queue_state(state_mgr, queue_file=queue_file)
    tid = int(topic_id) if isinstance(topic_id, (int, str)) and str(topic_id).isdigit() else topic_id
    if tid not in state["skipped_ids"]:
        state["skipped_ids"].append(tid)
    if reason:
        state["skip_reasons"][str(tid)] = str(reason)[:240]
    if queue_index is not None:
        _advance_cursor_for_index(state, str(slot_id or "1"), int(queue_index), mode)
    save_queue_state(state_mgr, state)
    return state


def next_candidate(
    slot_id: str,
    topic_guard: Any = None,
    state_mgr: Optional[StateManager] = None,
    mode: str = "per_slot",
    queue_file: Optional[Path] = None,
    auto_skip_rejected: bool = True,
    max_scan: int = 200,
) -> Tuple[Optional[Dict[str, Any]], int, List[Tuple[str, str]]]:
    """Finds the next sequential unused topic passing TopicGuard.

    Returns:
        (candidate_dict_or_None, queue_index, skipped_pairs)
    """
    entries = load_topic_queue(queue_file=queue_file)
    if not entries:
        return None, -1, []

    state = load_queue_state(state_mgr, queue_file=queue_file)
    used_ids: Set[Any] = set(state.get("consumed_ids", [])) | set(state.get("skipped_ids", []))
    target_slot = str(slot_id)
    start_idx = (
        int(state.get("global_next_index", 0))
        if mode == "global"
        else int(state.get("slot_cursors", {}).get(target_slot, 0))
    )

    skipped: List[Tuple[str, str]] = []
    scanned = 0
    state_dirty = False

    for idx in range(max(0, start_idx), len(entries)):
        item = entries[idx]
        if mode != "global" and str(item.get("slot_id", "1")) != target_slot:
            continue

        item_id = item.get("id", idx + 1)
        if item_id in used_ids:
            continue

        scanned += 1
        topic = str(item.get("topic", "")).strip()
        title_hint = str(item.get("title", topic)).strip()
        concept_key = str(item.get("concept_key", "")).strip()
        core_phenomenon = str(item.get("core_phenomenon", "")).strip()

        if topic_guard is not None:
            is_unique, reason, _ = topic_guard.evaluate_topic_uniqueness(
                candidate_topic=topic,
                candidate_title=title_hint,
                concept_key=concept_key,
                core_phenomenon=core_phenomenon,
                require_concept_metadata=bool(concept_key and core_phenomenon),
            )
            if not is_unique:
                skipped.append((topic, reason))
                if auto_skip_rejected:
                    if item_id not in state["skipped_ids"]:
                        state["skipped_ids"].append(item_id)
                    state["skip_reasons"][str(item_id)] = str(reason)[:240]
                    _advance_cursor_for_index(state, target_slot, idx, mode)
                    used_ids.add(item_id)
                    state_dirty = True
                if scanned >= max_scan:
                    break
                continue

        if state_dirty:
            save_queue_state(state_mgr, state)

        candidate = dict(item)
        candidate["_queue_index"] = idx
        candidate["_queue_mode"] = mode
        return candidate, idx, skipped

    if state_dirty:
        save_queue_state(state_mgr, state)
    return None, -1, skipped


def queue_runway(
    state_mgr: Optional[StateManager] = None,
    queue_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Returns remaining sequential topics total and per slot."""
    entries = load_topic_queue(queue_file=queue_file)
    state = load_queue_state(state_mgr, queue_file=queue_file)
    used_ids: Set[Any] = set(state.get("consumed_ids", [])) | set(state.get("skipped_ids", []))
    per_slot: Dict[str, int] = {"1": 0, "2": 0, "3": 0}
    total = 0
    for idx, item in enumerate(entries):
        item_id = item.get("id", idx + 1)
        if item_id in used_ids:
            continue
        sid = str(item.get("slot_id", "1"))
        per_slot[sid] = per_slot.get(sid, 0) + 1
        total += 1
    return {
        "total_loaded": len(entries),
        "remaining_total": total,
        "remaining_by_slot": per_slot,
        "consumed_count": len(state.get("consumed_ids", [])),
        "skipped_count": len(state.get("skipped_ids", [])),
    }
