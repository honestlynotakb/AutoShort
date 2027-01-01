#!/usr/bin/env python3
"""Unit tests for the 5,000-topic sequential queue and TopicQueue manager."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cloud.state_manager import StateManager
from cloud.topic_guard import (
    TopicGuard,
    load_concept_blacklist,
    normalize_concept_key,
    normalize_text,
    validate_concept_metadata,
)
from cloud.topic_queue import (
    DEFAULT_QUEUE_FILE,
    load_queue_state,
    load_topic_queue,
    mark_consumed,
    mark_skipped,
    next_candidate,
    queue_runway,
)


class TestTopicQueue(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test_topic_queue_"))
        self.state_mgr = StateManager(state_dir=self.tmp, published_file=self.tmp / "_published.md")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_queue_file_has_5000_unique_valid_unpublished_topics(self):
        entries = load_topic_queue(DEFAULT_QUEUE_FILE)
        self.assertEqual(len(entries), 5000)

        seen_ids = set()
        seen_topics = set()
        seen_keys = set()
        blacklist = [normalize_text(x) for x in load_concept_blacklist() if normalize_text(x)]

        live_state = StateManager()
        published_topics = {
            normalize_text(rec.get("topic", ""))
            for rec in live_state.topics.get("topics", {}).values()
            if rec.get("topic")
        }

        for row in entries:
            rid = row["id"]
            self.assertNotIn(rid, seen_ids)
            seen_ids.add(rid)

            self.assertIn(str(row["slot_id"]), ("1", "2", "3"))
            ok, msg, norm_ck = validate_concept_metadata(row["concept_key"], row["core_phenomenon"])
            self.assertTrue(ok, f"Row {rid} invalid metadata: {msg}")

            norm_t = normalize_text(row["topic"])
            self.assertNotIn(norm_t, seen_topics, f"Duplicate topic at id={rid}: {row['topic']}")
            seen_topics.add(norm_t)

            self.assertNotIn(norm_ck, seen_keys, f"Duplicate concept_key at id={rid}: {norm_ck}")
            seen_keys.add(norm_ck)

            self.assertNotIn(norm_t, published_topics, f"Topic already published: {row['topic']}")
            for bl in blacklist:
                self.assertNotIn(bl, norm_t, f"Topic hit blacklist '{bl}': {row['topic']}")

    def test_sequential_cursor_advances_and_never_repeats(self):
        tg = TopicGuard(state_mgr=self.state_mgr)

        # Pick first two Slot 1 items sequentially
        first, idx1, skipped1 = next_candidate("1", topic_guard=tg, state_mgr=self.state_mgr, mode="per_slot")
        self.assertIsNotNone(first)
        self.assertEqual(skipped1, [])
        mark_consumed(first["id"], state_mgr=self.state_mgr, slot_id="1", queue_index=idx1, mode="per_slot")

        # Reload state to prove persistence across runs
        reloaded_sm = StateManager(state_dir=self.tmp, published_file=self.tmp / "_published.md")
        reloaded_tg = TopicGuard(state_mgr=reloaded_sm)
        second, idx2, _ = next_candidate("1", topic_guard=reloaded_tg, state_mgr=reloaded_sm, mode="per_slot")
        self.assertIsNotNone(second)
        self.assertGreater(idx2, idx1)
        self.assertNotEqual(first["id"], second["id"])
        self.assertNotEqual(normalize_concept_key(first["concept_key"]), normalize_concept_key(second["concept_key"]))

        mark_skipped(second["id"], "test skip", state_mgr=reloaded_sm, slot_id="1", queue_index=idx2, mode="per_slot")
        third, idx3, _ = next_candidate("1", topic_guard=reloaded_tg, state_mgr=reloaded_sm, mode="per_slot")
        self.assertIsNotNone(third)
        self.assertGreater(idx3, idx2)
        self.assertNotIn(third["id"], (first["id"], second["id"]))

        state = load_queue_state(reloaded_sm)
        self.assertEqual(state["last_consumed_id"], first["id"])
        self.assertIn(second["id"], state["skipped_ids"])

        runway = queue_runway(state_mgr=reloaded_sm)
        self.assertEqual(runway["consumed_count"], 1)
        self.assertEqual(runway["skipped_count"], 1)
        self.assertEqual(runway["remaining_total"], 4998)

    def test_next_candidate_auto_skips_already_registered_topic(self):
        entries = load_topic_queue(DEFAULT_QUEUE_FILE)
        first_slot2 = next(item for item in entries if str(item["slot_id"]) == "2")
        tg = TopicGuard(state_mgr=self.state_mgr)
        ok, _ = tg.reserve_if_unique(
            first_slot2["topic"],
            first_slot2["topic"],
            "2",
            "pre-existing-run",
            concept_key=first_slot2["concept_key"],
            core_phenomenon=first_slot2["core_phenomenon"],
            require_concept_metadata=True,
        )
        self.assertTrue(ok)

        chosen, _, skipped = next_candidate("2", topic_guard=tg, state_mgr=self.state_mgr, mode="per_slot")
        self.assertIsNotNone(chosen)
        self.assertNotEqual(chosen["id"], first_slot2["id"])
        self.assertGreaterEqual(len(skipped), 1)
        self.assertEqual(skipped[0][0], first_slot2["topic"])


if __name__ == "__main__":
    unittest.main()
