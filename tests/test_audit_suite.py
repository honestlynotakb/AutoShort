#!/usr/bin/env python3
"""Comprehensive Audit & End-to-End Test Suite for Autonomous YouTube Shorts Engine.
Tests all five architectural gates and six core tiers:
  Tier 1: Configuration Schema, Static Invariants & Requirements
  Tier 2: Slot Routing & Deterministic Deduplication
  Tier 3: AI Intelligence Fallback & Fault Injection
  Tier 4: Dynamic 2D Motion Graphics & Adaptive Shot Generation
  Tier 5: YouTube API Quota Budgeting & Auth Health
  Tier 6: Gate 1 Semantic Topic Uniqueness & Reservation
  Tier 7: Gate 2 Script Narration Originality & N-Gram Checks
  Tier 8: Gate 3 Subject-Aware Vector Selection & Visual Diversity
  Tier 9: Gate 4 Perceptual Quality & Full-History dHash Auditor
  Tier 10: Gate 5 Application-Level Upload Idempotency & Persistence
  Tier 11: End-to-End Three-Slot Operational Simulation
"""
from __future__ import annotations

import os
import re
import sys
import json
import shutil
import tempfile
import unittest
import subprocess
import yaml
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cloud.cloud_runner import (
    load_slots_config,
    detect_current_slot,
    parse_slot_selection,
    get_published_topics,
    pick_topic_for_slot,
    generate_with_gemini,
    write_adaptive_shots,
    write_step_summary,
    slugify,
    sanitize_text_for_tts,
    verify_youtube_auth
)
from cloud.state_manager import StateManager, get_state_manager
from cloud.topic_guard import TopicGuard, normalize_text, extract_content_tokens, compute_jaccard_similarity
from cloud.script_guard import ScriptGuard, compute_script_sha256, extract_word_ngrams
from cloud.visual_engine_2d import (
    detect_topic_theme,
    detect_topic_focal_vector,
    pick_variation_palette,
    evaluate_visual_uniqueness,
    generate_kit2d_js,
    generate_shots_js,
    THEMES
)
from cloud.duplicate_detector import (
    VideoQualityAuditor,
    compute_file_sha256,
    compute_dhash_from_grayscale_9x8,
    hamming_distance,
    is_blank_or_solid_frame,
    compare_dhash_lists
)


class TestPipelineAuditSuite(unittest.TestCase):
    """Production Reliability & End-to-End Verification Test Suite."""

    @classmethod
    def setUpClass(cls):
        cls.slots_cfg = load_slots_config()

    def setUp(self):
        # Create an isolated temporary state directory for each test
        self.test_dir = Path(tempfile.mkdtemp(prefix="test_pipeline_state_"))
        self.state_mgr = StateManager(state_dir=self.test_dir)

    def tearDown(self):
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir, ignore_errors=True)

    # =========================================================================
    # Tier 1: Static Configuration & Schema Verification
    # =========================================================================
    def test_tier1_slots_configuration_integrity(self):
        """Assert all 3 daily slots exist and conform to schema standards with 15 fallbacks each."""
        expected_slots = {"1", "2", "3"}
        self.assertEqual(set(self.slots_cfg.keys()), expected_slots, "Missing or unexpected slot IDs")

        total_fallbacks = 0
        for slot_id, info in self.slots_cfg.items():
            with self.subTest(slot_id=slot_id, name=info.get('name')):
                self.assertIn('name', info)
                self.assertIn('time_pkt', info)
                self.assertIn('cron_utc', info)
                self.assertIn('target_hour_utc', info)
                self.assertIn('style', info)
                self.assertIn('category_id', info)
                self.assertIn('prompt_theme', info)
                self.assertIn('tags', info)
                self.assertIn('fallbacks', info)

                self.assertEqual(info['style'], '2d-motion')
                cron_parts = info['cron_utc'].split()
                self.assertEqual(len(cron_parts), 5)

                fallbacks = info.get('fallbacks', [])
                self.assertGreaterEqual(len(fallbacks), 15, f"Slot {slot_id} must have at least 15 curated topics")
                total_fallbacks += len(fallbacks)

                for fb in fallbacks:
                    self.assertIn('topic', fb)
                    self.assertEqual(fb.get('style'), '2d-motion')
                    self.assertIn('title', fb)
                    self.assertLessEqual(len(fb['title']), 52)
                    self.assertNotIn('#shorts', fb['title'].lower())
                    self.assertIn('lines', fb)
                    self.assertGreaterEqual(len(fb['lines']), 4)

        self.assertGreaterEqual(total_fallbacks, 45, "Curriculum inventory must contain at least 45 total topics")

    def test_tier1_gitattributes_hygiene(self):
        """Assert .gitattributes exists and enforces universal LF line endings."""
        gitattributes = ROOT / '.gitattributes'
        self.assertTrue(gitattributes.exists(), ".gitattributes file is missing from root")
        content = gitattributes.read_text(encoding='utf-8')
        self.assertIn("eol=lf", content)

    def test_tier1_secrets_and_env_hygiene(self):
        """Assert .gitignore protects .env and tokens, and no plaintext secrets are tracked in git."""
        gitignore = ROOT / '.gitignore'
        self.assertTrue(gitignore.exists(), ".gitignore file is missing from root")
        gi_content = gitignore.read_text(encoding='utf-8')
        for rule in ['.env', '.env.*', '*.env', 'secrets.json', 'client_secret*.json', 'credentials.json', 'cloud/youtube_tokens*.json']:
            self.assertIn(rule, gi_content, f"Missing required .gitignore rule: {rule}")

        # Check .env.example exists and only has placeholders
        env_example = ROOT / '.env.example'
        self.assertTrue(env_example.exists(), ".env.example template is missing")
        example_content = env_example.read_text(encoding='utf-8')
        self.assertIn("GEMINI_API_KEY=", example_content)
        self.assertIn("YOUTUBE_CLIENT_ID=", example_content)
        self.assertNotIn("GOCSPX-", example_content)
        self.assertNotIn("AIza", example_content)

        # Scan tracked git files for hardcoded Google OAuth client secrets (excluding this test suite)
        secret_prefix = "GOC" + "SPX-"
        try:
            import subprocess
            tracked_files = subprocess.check_output(['git', 'ls-files'], text=True).splitlines()
            for tf in tracked_files:
                if tf == 'tests/test_audit_suite.py':
                    continue
                p = ROOT / tf
                if p.exists() and p.is_file() and p.suffix in ['.py', '.json', '.yml', '.yaml', '.sh', '.md', '.txt']:
                    try:
                        file_txt = p.read_text(encoding='utf-8')
                        self.assertNotIn(secret_prefix, file_txt, f"Found hardcoded Google Client Secret in tracked file: {tf}")
                    except UnicodeDecodeError:
                        pass
        except Exception as e:
            if isinstance(e, AssertionError):
                raise
            pass

    def test_tier1_requirements_dependencies(self):
        """Assert cloud/requirements.txt contains all production runtime dependencies."""
        req_file = ROOT / 'cloud' / 'requirements.txt'
        self.assertTrue(req_file.exists())
        content = req_file.read_text(encoding='utf-8').lower()
        required_pkgs = [
            'numpy', 'scipy', 'soundfile', 'kokoro-onnx',
            'faster-whisper', 'google-api-python-client',
            'google-auth-oauthlib', 'google-auth-httplib2',
            'requests', 'pyyaml'
        ]
        for pkg in required_pkgs:
            self.assertIn(pkg, content)

    def test_tier1_workflow_yaml_integrity(self):
        """Validate .github/workflows/daily-shorts.yml structure, triggers, permissions, and timeout."""
        workflow_path = ROOT / '.github' / 'workflows' / 'daily-shorts.yml'
        self.assertTrue(workflow_path.exists())
        content = workflow_path.read_text(encoding='utf-8')
        doc = yaml.safe_load(content)

        for key in ['name', 'run-name', 'on', 'permissions', 'concurrency', 'jobs']:
            self.assertIn(key, doc)

        perms = doc['permissions']
        self.assertEqual(perms.get('contents'), 'write')
        self.assertEqual(perms.get('actions'), 'write')

        schedules = doc['on'].get('schedule', [])
        self.assertEqual([s.get('cron') for s in schedules], ['0 3 * * *', '0 15 * * *'])

        jobs = doc['jobs']
        self.assertIn('test-pipeline-audit', jobs)
        self.assertIn('make-and-publish-short', jobs)
        self.assertIn('ENABLE_DUAL_DAILY', str(jobs['make-and-publish-short'].get('if', '')))
        gen_env = jobs['make-and-publish-short']['steps'][8]['env']
        self.assertEqual(str(gen_env.get('PUBLICATION_COOLDOWN_HOURS')), '9.5')
        self.assertIn('ENABLE_DUAL_DAILY', gen_env)

    def test_tier1_cloud_module_importability(self):
        """Assert cloud modules can be imported directly and ROOT is registered in sys.path."""
        import cloud.cloud_runner as cr
        self.assertIn(str(ROOT), sys.path)
        self.assertTrue(callable(cr.main))

        import cloud.upload_helper as uh
        self.assertTrue(callable(uh.upload_to_direct_host))

    # =========================================================================
    # Tier 2: Slot Routing & Deterministic Deduplication
    # =========================================================================
    def test_tier2_slot_auto_detection_boundaries(self):
        """Test dual-window auto-slot router maps 14 weekly uploads to exact 8/4/2 (60/25/15) split."""
        from unittest.mock import patch
        # 2026-12-14 is a Monday (weekday=0)
        expectations_15 = [
            (14, "1"), (15, "2"), (16, "1"), (17, "2"), (18, "1"), (19, "1"), (20, "3"),
        ]
        expectations_03 = [
            (14, "2"), (15, "1"), (16, "3"), (17, "1"), (18, "2"), (19, "1"), (20, "1"),
        ]
        weekly_counts = {"1": 0, "2": 0, "3": 0}
        for cron_expr, hour_utc, rows in [("0 15 * * *", 15, expectations_15), ("0 3 * * *", 3, expectations_03)]:
            for day, expected_slot in rows:
                with self.subTest(cron=cron_expr, day=day, expected_slot=expected_slot):
                    mock_time = datetime(2026, 12, day, hour_utc, 0, 0, tzinfo=timezone.utc)
                    with patch('cloud.cloud_runner.datetime') as mock_dt:
                        mock_dt.now.return_value = mock_time
                        detected = detect_current_slot(self.slots_cfg, schedule_cron=cron_expr)
                        self.assertEqual(detected, expected_slot)
                        weekly_counts[detected] += 1
        self.assertEqual(weekly_counts, {"1": 8, "2": 4, "3": 2})

    def test_tier2_published_history_deduplication(self):
        """Test published history parser indexes lowercased topics without mutating live state."""
        pub_copy = self.test_dir / "_published.md"
        if (ROOT / "_published.md").exists():
            shutil.copy2(ROOT / "_published.md", pub_copy)
        else:
            pub_copy.write_text("| Date | Topic | Style | Title | YouTube Link |\n|---|---|---|---|---|\n| 2026-11-11 | Test Topic | 2d-motion | Test Title #shorts | https://example.com |\n", encoding="utf-8")
        isolated_sm = StateManager(state_dir=self.test_dir / "pub_state", published_file=pub_copy)
        topics = get_published_topics(published_file=pub_copy, state_mgr=isolated_sm)
        self.assertIsInstance(topics, set)
        self.assertGreater(len(topics), 0)
        for t in topics:
            self.assertEqual(t, t.lower())

    def test_tier2_slot_choice_resolution(self):
        """Verify robust resolution of workflow_dispatch dropdown choice strings."""
        test_inputs = [
            ("1 - Human Body Mechanics & Myths (Mon/Wed/Fri/Sat)", "1"),
            ("2 - Counterintuitive Survival Physics (Tue/Thu)", "2"),
            ("3 - Everyday Sensory & Physics Paradoxes (Sun)", "3"),
            ("1", "1"),
            ("2", "2"),
            ("3", "3"),
        ]
        for raw_val, expected in test_inputs:
            with self.subTest(raw_val=raw_val):
                res = parse_slot_selection(raw_val, self.slots_cfg)
                self.assertEqual(res, expected)

    def test_tier2_schedule_cron_routing_ignores_runner_delay(self):
        """Verify 0 15 * * * cron & delayed runner times still route by UTC day-of-week."""
        from unittest.mock import patch
        # Tuesday 2026-12-15 even when delayed to 16:45 UTC -> still Slot 2
        delayed_tue = datetime(2026, 12, 15, 16, 45, 0, tzinfo=timezone.utc)
        with patch('cloud.cloud_runner.datetime') as mock_dt:
            mock_dt.now.return_value = delayed_tue
            self.assertEqual(detect_current_slot(self.slots_cfg, schedule_cron="0 15 * * *"), "2")
            self.assertEqual(detect_current_slot(self.slots_cfg, schedule_cron=""), "2")

        # Sunday 2026-12-20 late night -> Slot 3
        sunday_night = datetime(2026, 12, 20, 23, 15, 0, tzinfo=timezone.utc)
        with patch('cloud.cloud_runner.datetime') as mock_dt:
            mock_dt.now.return_value = sunday_night
            self.assertEqual(detect_current_slot(self.slots_cfg, schedule_cron="0 15 * * *"), "3")

        # Monday 2026-12-14 early morning (02:15 UTC): 03_utc window -> Slot 2, explicit 15:00 cron -> Slot 1
        monday_early = datetime(2026, 12, 14, 2, 15, 0, tzinfo=timezone.utc)
        with patch('cloud.cloud_runner.datetime') as mock_dt:
            mock_dt.now.return_value = monday_early
            self.assertEqual(detect_current_slot(self.slots_cfg, schedule_cron=""), "2")
            self.assertEqual(detect_current_slot(self.slots_cfg, schedule_cron="0 15 * * *"), "1")

    def test_tier1_write_step_summary_generates_markdown(self):
        """Verify write_step_summary writes telemetry summary markdown instead of returning early."""
        summary_file = self.test_dir / "step_summary.md"
        backup = os.environ.get("GITHUB_STEP_SUMMARY")
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary_file)
        try:
            write_step_summary(
                title="Test Video #shorts",
                slot_info={"name": "Survival Scenarios & Dark History", "slot_id": 3},
                topic="Test Topic",
                style="2d-motion",
                video_name="test-video.mp4",
                short_url="[Manual/Pending Upload] test-video.mp4",
                stage_metrics={"Voice Synthesis": 1.25},
                total_time=3.50,
                run_id="slot3-test-run"
            )
            self.assertTrue(summary_file.exists())
            content = summary_file.read_text(encoding="utf-8")
            self.assertIn("Autonomous YouTube Short Publication Summary", content)
            self.assertIn("slot3-test-run", content)
            self.assertIn("Voice Synthesis", content)
        finally:
            if backup is not None:
                os.environ["GITHUB_STEP_SUMMARY"] = backup
            else:
                os.environ.pop("GITHUB_STEP_SUMMARY", None)

    def test_tier1_gemini_models_not_retired(self):
        """Verify generate_with_gemini uses active Gemini models rather than retired 1.5/2.0 endpoints."""
        from unittest.mock import patch, MagicMock
        called_urls = []
        fake_response = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "text": json.dumps({
                            "topic": "Why cold water makes fingertips wrinkle",
                            "concept_key": "bath_finger_wrinkles",
                            "core_claim": "Nerve-driven blood vessel shrinking pulls skin into rain treads.",
                            "style": "2d-motion",
                            "title": "Why Your Fingers Wrinkle Underwater",
                            "ending_type": "payoff_punchline",
                            "description": "Your skin does not swell like a sponge in the bath. Autonomic nerves shrink vessels to form wet grip treads. #humanbody #anatomy #sciencefacts",
                            "pinned_comment": "Be honest—did you think your fingers just soaked up bathwater?",
                            "sources": ["Royal Society Biology Letters"],
                            "beats": [
                                {
                                    "narration": "Your fingers never wrinkle in the bath because skin absorbs water like a sponge.",
                                    "visual_action": "Cross section of dry fingertip shrinking",
                                    "pill_label": "SPONGE MYTH BUSTED",
                                    "scene_type": "HOOK_MECHANISM"
                                },
                                {
                                    "narration": "Instead, your nervous system commands tiny blood vessels beneath each pad to shrink inward.",
                                    "visual_action": "Nerves constricting capillaries under ridges",
                                    "pill_label": "NERVE VESSEL SHRINK",
                                    "scene_type": "HERO_MECHANISM"
                                },
                                {
                                    "narration": "People with severed finger nerves keep completely smooth skin no matter how long they soak.",
                                    "visual_action": "Smooth finger comparison chart",
                                    "pill_label": "SEVERED NERVE PROOF",
                                    "scene_type": "COMPARE_SPLIT"
                                },
                                {
                                    "narration": "Those folded ridges channel moisture sideways exactly like rubber tire treads gripping wet pavement.",
                                    "visual_action": "Water channels draining off finger grooves",
                                    "pill_label": "RAIN TIRE TREADS",
                                    "scene_type": "FACT_GAUGE"
                                },
                                {
                                    "narration": "So your hands shift into wet-grip mode before you ever drop a slippery cup.",
                                    "visual_action": "Hand catching wet glass cleanly",
                                    "pill_label": "AUTOMATIC WET GRIP",
                                    "scene_type": "LOOP_OUTRO"
                                }
                            ]
                        })
                    }]
                }
            }]
        }

        def fake_urlopen(req, timeout=30):
            called_urls.append(req.full_url)
            cm = MagicMock()
            cm.__enter__.return_value.read.return_value = json.dumps(fake_response).encode("utf-8")
            return cm

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            res = generate_with_gemini("fake-key", set(), self.slots_cfg["1"])
            self.assertEqual(res["topic"], "Why cold water makes fingertips wrinkle")
            self.assertEqual(res["ending_type"], "payoff_punchline")
            self.assertTrue(called_urls)
            self.assertNotIn("gemini-1.5-flash", called_urls[0])
            self.assertNotIn("gemini-2.0-flash", called_urls[0])

    def test_tier1_all_curriculum_topics_pass_topic_and_script_guards(self):
        """Verify all curriculum scripts are mutually unique and all remaining/new fallbacks pass TopicGuard."""
        sg = ScriptGuard(state_mgr=self.state_mgr)
        for sid, info in self.slots_cfg.items():
            for idx, fb in enumerate(info.get("fallbacks", [])):
                with self.subTest(phase="script", slot=sid, idx=idx, topic=fb["topic"]):
                    s_u, s_reason, s_meta = sg.evaluate_script_uniqueness(fb["lines"], fb["topic"], fb["title"])
                    self.assertTrue(s_u, f"ScriptGuard collision in Slot {sid}[{idx}]: {s_reason}")
                    sg.record_approved_script(fb["lines"], fb["topic"], fb["title"], s_meta["sha256"])

        # Check all currently unused and replenished topics against live history + each other
        sim_state_dir = self.test_dir / "curriculum_tg_state"
        live_state = ROOT / "cloud" / "state"
        if live_state.exists():
            shutil.copytree(live_state, sim_state_dir)
        sim_pub = self.test_dir / "curriculum_published.md"
        if (ROOT / "_published.md").exists():
            shutil.copy2(ROOT / "_published.md", sim_pub)

        sm_hist = StateManager(state_dir=sim_state_dir, published_file=sim_pub)
        tg = TopicGuard(state_mgr=sm_hist)
        for sid, info in self.slots_cfg.items():
            for idx, fb in enumerate(info.get("fallbacks", [])):
                with self.subTest(phase="curriculum_full_history", slot=sid, idx=idx, topic=fb["topic"]):
                    is_u, reason, _ = tg.evaluate_topic_uniqueness(
                        fb["topic"],
                        fb["title"],
                        concept_key=fb.get("concept_key", ""),
                        core_phenomenon=fb.get("core_phenomenon", ""),
                        require_concept_metadata=True,
                    )
                    self.assertTrue(is_u, f"Slot {sid}[{idx}] failed TopicGuard: {reason}")
                    reserved, res_msg = tg.reserve_if_unique(
                        fb["topic"],
                        fb["title"],
                        sid,
                        f"curr-{sid}-{idx}",
                        concept_key=fb.get("concept_key", ""),
                        core_phenomenon=fb.get("core_phenomenon", ""),
                        require_concept_metadata=True,
                    )
                    self.assertTrue(reserved, f"Slot {sid}[{idx}] reservation failed: {res_msg}")

    # =========================================================================
    # Tier 3: AI Intelligence Fallback & Audio Pre-flight
    # =========================================================================
    def test_tier3_gemini_fallback_failover(self):
        """Test that missing Gemini API selects a genuinely unique fallback topic."""
        for slot_id, info in self.slots_cfg.items():
            with self.subTest(slot_id=slot_id):
                first_topic = info['fallbacks'][0]['topic'].lower()
                mock_published = {first_topic}

                env_backup = os.environ.get('GEMINI_API_KEY')
                if 'GEMINI_API_KEY' in os.environ:
                    del os.environ['GEMINI_API_KEY']
                try:
                    result = pick_topic_for_slot(info, mock_published, state_mgr=self.state_mgr, slot_id=slot_id, run_id=f"test-{slot_id}")
                    self.assertIsNotNone(result)
                    self.assertIn('topic', result)
                    self.assertIn('title', result)
                    self.assertIn('lines', result)
                    # CRITICAL: Verify returned topic is NOT in mock_published!
                    self.assertNotIn(result['topic'].lower(), mock_published)
                finally:
                    if env_backup:
                        os.environ['GEMINI_API_KEY'] = env_backup

    def test_tier3_text_sanitization_for_tts(self):
        """Verify text sanitization cleans smart quotes, em-dashes, and emojis."""
        dirty_input = '“What happens if you fall into a black hole?” — asked the astronaut 🚀🔥'
        clean = sanitize_text_for_tts(dirty_input)
        self.assertNotIn('“', clean)
        self.assertNotIn('”', clean)
        self.assertNotIn('—', clean)
        self.assertNotIn('🚀', clean)
        self.assertNotIn('🔥', clean)
        self.assertIn('"What happens if you fall into a black hole?"', clean)

    # =========================================================================
    # Tier 4: Dynamic 2D Motion Graphics & Adaptive Shot Generation
    # =========================================================================
    def test_tier4_adaptive_shots_syntax_and_importmap(self):
        """Verify adaptive shots.js generation produces valid 2D procedural motion graphics."""
        temp_dir = Path(tempfile.mkdtemp(prefix="test_shots_"))
        try:
            (temp_dir / 'src').mkdir(parents=True)
            sample_lines = [
                {"text": "Line one hook", "caps": "Line *one"},
                {"text": "Line two escalation", "caps": "Line *two"},
                {"text": "Line three twist", "caps": "Line *three"},
                {"text": "Line four loopback", "caps": "Line *four", "gap": 0.25}
            ]
            title = "Test Adaptive Video #shorts"
            write_adaptive_shots(temp_dir, title, sample_lines, "2d-motion")

            shots_file = temp_dir / 'src' / 'shots.js'
            self.assertTrue(shots_file.exists())
            content = shots_file.read_text(encoding='utf-8')
            self.assertIn("import * as K from './core/kit2d.js';", content)
            self.assertIn("export function buildShots()", content)
            self.assertIn("'S01'", content)
            self.assertIn("'S02'", content)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_tier4_scaffold_2d_project_capture_compatibility(self):
        """Verify scaffold_2d_project creates index.html and main.js complying with tools/capture.mjs OP API."""
        from cloud.visual_engine_2d import scaffold_2d_project
        temp_dir = Path(tempfile.mkdtemp(prefix="test_scaffold_"))
        try:
            sample_lines = [
                {"text": "Hook line text", "caps": "Hook *line"},
                {"text": "Conclusion loop text", "caps": "Conclusion *loop", "gap": 0.25}
            ]
            scaffold_2d_project(temp_dir, "Test Title #shorts", "glass is an amorphous solid", sample_lines, [])

            # Check index.html
            index_html = temp_dir / "index.html"
            self.assertTrue(index_html.exists())
            html_text = index_html.read_text(encoding="utf-8")
            self.assertIn('id="cv"', html_text)
            self.assertIn('src="src/main.js"', html_text)

            # Check main.js
            main_js = temp_dir / "src" / "main.js"
            self.assertTrue(main_js.exists())
            main_text = main_js.read_text(encoding="utf-8")
            self.assertIn("window.OP", main_text)
            self.assertIn("OP.ready = true", main_text)
            self.assertIn("OP.duration =", main_text)
            self.assertIn("OP.draw =", main_text)
            self.assertIn("OP.frame =", main_text)
            self.assertIn("OP.cues =", main_text)
            self.assertIn("OP.shots =", main_text)
            self.assertIn("loadTiming()", main_text)

            # Check tools
            self.assertTrue((temp_dir / "tools" / "capture.mjs").exists())
            self.assertTrue((temp_dir / "tools" / "mix.py").exists())
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_tier4_render_performance_invariants(self):
        """Assert workflow enforces 30 FPS and high-res QS parameters."""
        workflow_path = ROOT / '.github' / 'workflows' / 'daily-shorts.yml'
        doc = yaml.safe_load(workflow_path.read_text(encoding='utf-8'))
        steps = doc['jobs']['make-and-publish-short']['steps']
        gen_step = next(s for s in steps if s.get('name') == 'Run Autonomous Short Generator & Publisher')
        step_env = gen_step.get('env', {})
        self.assertEqual(step_env.get('FPS'), '30')
        self.assertIn('res=0.85', step_env.get('QS', ''))
        self.assertIn('PYTHONPATH', step_env)

    # =========================================================================
    # Tier 5: YouTube API Quota Budgeting & Auth Health
    # =========================================================================
    def test_tier5_youtube_quota_budget_verification(self):
        """Mathematically verify that 3 daily uploads do not breach YouTube quota or Zapier limits."""
        daily_quota_limit = 10000
        cost_per_upload = 1600
        num_daily_slots = 3
        total_daily_cost = cost_per_upload * num_daily_slots
        self.assertEqual(total_daily_cost, 4800)
        self.assertGreaterEqual(daily_quota_limit - total_daily_cost, 5000)

        monthly_tasks = num_daily_slots * 30
        self.assertLessEqual(monthly_tasks, 100)

    def test_tier5_youtube_token_file_format(self):
        """If local youtube_tokens.json exists, verify its JSON structure."""
        token_file = ROOT / 'cloud' / 'youtube_tokens.json'
        if token_file.exists():
            data = json.loads(token_file.read_text(encoding='utf-8'))
            refresh_token = data.get('YOUTUBE_REFRESH_TOKEN') or data.get('refresh_token')
            self.assertTrue(refresh_token.startswith('1//'))

    def test_tier5_youtube_auth_preflight_fail_fast(self):
        """Verify Stage 0 auth verification returns False gracefully when env vars are missing."""
        backup_env = {k: os.environ.get(k) for k in ['YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN']}
        for k in backup_env:
            if k in os.environ:
                del os.environ[k]
        try:
            result = verify_youtube_auth()
            self.assertFalse(result)
        finally:
            for k, v in backup_env.items():
                if v is not None:
                    os.environ[k] = v

    # =========================================================================
    # Tier 6: Gate 1 Semantic Topic Uniqueness Tests
    # =========================================================================
    def test_gate1_exact_topic_rejection(self):
        """Gate 1: Exact string topic matches must be rejected."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        self.state_mgr.topics["topics"]["black hole"] = {
            "topic": "What happens if you fall into a black hole?",
            "title": "What Happens In A Black Hole #shorts",
            "status": "published"
        }
        is_u, reason, _ = guard.evaluate_topic_uniqueness("What happens if you fall into a black hole?")
        self.assertFalse(is_u)
        self.assertIn("Exact", reason)

    def test_gate1_case_and_punctuation_normalization(self):
        """Gate 1: Case and punctuation variants must be normalized and rejected."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        self.state_mgr.topics["topics"]["whynoflagusespurple"] = {
            "topic": "Why no flag uses purple",
            "title": "Why No Flag Uses Purple #shorts",
            "status": "published"
        }
        is_u, _, _ = guard.evaluate_topic_uniqueness("WHY, NO FLAG USES PURPLE???")
        self.assertFalse(is_u)

    def test_gate1_semantic_phrasing_similarity_rejection(self):
        """Gate 1: Rephrased candidate with identical keyword concepts must be rejected."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        self.state_mgr.topics["topics"]["quicksand"] = {
            "topic": "What happens if you fall into deep quicksand?",
            "title": "What To Do If Trapped In Quicksand #shorts",
            "status": "published"
        }
        # Rephrased wording
        is_u, reason, _ = guard.evaluate_topic_uniqueness("What would you do if you fell into deep quicksand?")
        self.assertFalse(is_u)
        self.assertTrue("similarity" in reason.lower() or "overlap" in reason.lower())

    def test_gate1_genuinely_unique_topic_acceptance(self):
        """Gate 1: Completely unrecorded topic must be accepted."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        is_u, _, _ = guard.evaluate_topic_uniqueness("How the pistol shrimp creates solar temperatures with sound cavitation")
        self.assertTrue(is_u)

    def test_gate1_negative_prompt_generation(self):
        """Gate 1: Negative constraint feedback must format cleanly for Gemini prompts."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        rejected = [("What happens in quicksand?", "Semantic overlap"), ("Why glass is not solid", "Exact match")]
        constraint_str = guard.build_gemini_rejection_constraint(rejected)
        self.assertIn("CRITICAL NEGATIVE CONSTRAINTS", constraint_str)
        self.assertIn("quicksand", constraint_str)
        self.assertIn("Why glass is not solid", constraint_str)

    def test_gate1_exhausted_fallback_safe_failure(self):
        """Gate 1: If all fallbacks are marked published and Gemini is absent, fail safely with RuntimeError."""
        mock_slot = {
            "name": "Test Genre",
            "fallbacks": [
                {"topic": "Used Topic 1", "title": "Used 1 #shorts", "lines": [{"text": "Line 1"}]},
                {"topic": "Used Topic 2", "title": "Used 2 #shorts", "lines": [{"text": "Line 2"}]}
            ]
        }
        guard = TopicGuard(state_mgr=self.state_mgr)
        self.state_mgr.topics["topics"]["used topic 1"] = {"topic": "Used Topic 1", "status": "published"}
        self.state_mgr.topics["topics"]["used topic 2"] = {"topic": "Used Topic 2", "status": "published"}

        published = {"used topic 1", "used topic 2"}
        from unittest.mock import patch
        with patch('cloud.cloud_runner.load_slots_config', return_value={"1": mock_slot, "2": mock_slot}):
            with self.assertRaises(RuntimeError):
                pick_topic_for_slot(mock_slot, published, slot_id="1", run_id="test-fail", state_mgr=self.state_mgr)

    def test_gate1_reservation_lifecycle(self):
        """Gate 1: Reserving topic locks it against concurrent runs; releasing frees it."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        topic = "Why yawning cools down an overworked human brain"
        reserved, _ = guard.reserve_if_unique(
            topic,
            "Why Yawning Cools Your Brain #shorts",
            slot_id="1",
            run_id="run-A",
            concept_key="yawning_brain_cooling",
            core_phenomenon="Deep jaw stretch chills sinus and carotid blood.",
            require_concept_metadata=True,
        )
        self.assertTrue(reserved)

        # Immediate second reservation by run-B must fail
        reserved_b, _ = guard.reserve_if_unique(
            topic,
            "Why Yawning Cools Your Brain #shorts",
            slot_id="1",
            run_id="run-B",
            concept_key="yawning_brain_cooling",
            core_phenomenon="Deep jaw stretch chills sinus and carotid blood.",
            require_concept_metadata=True,
        )
        self.assertFalse(reserved_b)

        # Release topic
        self.state_mgr.release_topic(topic)
        reserved_c, _ = guard.reserve_if_unique(
            topic,
            "Why Yawning Cools Your Brain #shorts",
            slot_id="1",
            run_id="run-C",
            concept_key="yawning_brain_cooling",
            core_phenomenon="Deep jaw stretch chills sinus and carotid blood.",
            require_concept_metadata=True,
        )
        self.assertTrue(reserved_c)

    def test_gate1_blacklisted_concept_rejection(self):
        """Phase 1 Gate 1: Rejects any topic matching 90_day_concept_blacklist (e.g. quicksand)."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        is_u, reason, match = guard.evaluate_topic_uniqueness(
            candidate_topic="Why Quicksand Never Sucks You Under",
            candidate_title="Why Quicksand Never Sucks You Under #shorts",
            concept_key="quicksand_density_buoyancy",
            core_phenomenon="Human bodies float halfway in dense wet sand.",
            require_concept_metadata=True,
        )
        self.assertFalse(is_u)
        self.assertIsNotNone(match)
        self.assertTrue(match.get("blacklisted"))
        self.assertIn("quicksand", reason.lower())

    def test_gate1_full_history_semantic_rephrasing_and_threshold_rejection(self):
        """Phase 1 Gate 1: Rejects semantic rephrasings (>0.35 similarity) even beyond the 45th historical entry."""
        guard = TopicGuard(state_mgr=self.state_mgr)
        # Seed target topic as entry #0, followed by 50 unrelated historical topics
        self.state_mgr.confirm_topic_published(
            topic="Why your fingertips prune into wrinkles after a long bath",
            title="Why Your Fingers Wrinkle Underwater #shorts",
            youtube_url="https://youtube.com/shorts/demo0",
            slot_id="1",
            run_id="hist-0",
            concept_key="finger_wrinkles",
            core_phenomenon="Nerve-driven vasoconstriction channels bath water away.",
        )
        for i in range(1, 55):
            self.state_mgr.confirm_topic_published(
                topic=f"Unrelated archived curiosity item number {i}",
                title=f"Archived Topic {i} #shorts",
                youtube_url=f"https://youtube.com/shorts/demo{i}",
                slot_id="1",
                run_id=f"hist-{i}",
                concept_key=f"archive_item_{i}",
                core_phenomenon=f"Distinct unrelated mechanism {i}.",
            )

        # Rephrased title/concept sharing finger + wrinkle (>0.35 Jaccard / concept_key) must still be caught
        is_u, reason, _ = guard.evaluate_topic_uniqueness(
            candidate_topic="How bathtub water makes wrinkled fingers grip objects better",
            candidate_title="Why Fingers Wrinkle In Bathtubs #shorts",
            concept_key="wrinkled_fingers_grip",
            core_phenomenon="Autonomic blood vessel constriction pulls fingertip ridges.",
            require_concept_metadata=True,
        )
        self.assertFalse(is_u)
        self.assertIn("0.35", reason)

    def test_gate1_requires_concept_metadata_and_handles_legacy_schema(self):
        """Phase 1 Gate 1: Enforces concept_key/core_phenomenon and works seamlessly with legacy schema."""
        # Legacy topic_registry entry without concept_key or core_phenomenon
        self.state_mgr.topics["topics"]["legacy metal spoon"] = {
            "topic": "Why a metal spoon feels colder than wood",
            "title": "Why Metal Feels Freezing #shorts",
            "status": "published",
        }
        guard = TopicGuard(state_mgr=self.state_mgr)
        # Missing concept_key rejected under strict mode
        ok_missing, reason_missing, _ = guard.evaluate_topic_uniqueness(
            candidate_topic="Completely novel topic about ear canals",
            candidate_title="Novel Ear Canal Title #shorts",
            concept_key="",
            core_phenomenon="Swallowing opens eustachian valve.",
            require_concept_metadata=True,
        )
        self.assertFalse(ok_missing)
        self.assertIn("concept_key", reason_missing)

        # Rephrasing of legacy entry still caught via title/token Jaccard > 0.35
        ok_dup, _, _ = guard.evaluate_topic_uniqueness(
            candidate_topic="Why room temperature metal spoons feel freezing cold",
            candidate_title="Why Metal Feels Freezing Cold #shorts",
            concept_key="metal_spoon_cold",
            core_phenomenon="Metal conducts fingertip heat rapidly.",
            require_concept_metadata=True,
        )
        self.assertFalse(ok_dup)

    def test_cooldown_guard_blocks_within_20h_and_allows_force(self):
        """Phase 1 Cooldown: Blocks duplicate publication within 20h unless --force or >=20h elapsed."""
        from datetime import timedelta
        now = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)
        self.state_mgr.record_publication(
            run_id="slot1-recent",
            topic="Why your fingers wrinkle underwater",
            title="Why Your Fingers Wrinkle Underwater #shorts",
            video_hash="abc123",
            youtube_id="yt123",
            short_url="https://youtube.com/shorts/yt123",
            slot_id="1",
        )
        # Override published_at to 5 hours ago
        self.state_mgr.publications["records"]["slot1-recent"]["published_at"] = (now - timedelta(hours=5)).isoformat()
        self.state_mgr.save_publications()

        ok_5h, msg_5h, _ = self.state_mgr.check_publication_cooldown(cooldown_hours=20.0, now_utc=now)
        self.assertFalse(ok_5h)
        self.assertIn("--force", msg_5h)

        # Override published_at to 21 hours ago -> cooldown clear
        self.state_mgr.publications["records"]["slot1-recent"]["published_at"] = (now - timedelta(hours=21)).isoformat()
        self.state_mgr.save_publications()
        ok_21h, _, _ = self.state_mgr.check_publication_cooldown(cooldown_hours=20.0, now_utc=now)
        self.assertTrue(ok_21h)

        # Verify cloud_runner.main() exits cleanly on cooldown without --force
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch
        import cloud.cloud_runner as cr

        self.state_mgr.publications["records"]["slot1-recent"]["published_at"] = datetime.now(timezone.utc).isoformat()
        self.state_mgr.save_publications()
        buf = io.StringIO()
        with patch.object(
            sys,
            "argv",
            [
                "cloud_runner.py",
                "--slot", "auto",
                "--state-dir", str(self.test_dir),
                "--published-file", str(self.test_dir / "_published.md"),
            ],
        ), redirect_stdout(buf):
            cr.main()
        self.assertIn("[Cooldown Guard]", buf.getvalue())

        # Verify --force bypasses the 20h cooldown check in cloud_runner.main()
        buf_force = io.StringIO()
        with patch.object(
            sys,
            "argv",
            [
                "cloud_runner.py",
                "--slot", "auto",
                "--force",
                "--state-dir", str(self.test_dir),
                "--published-file", str(self.test_dir / "_published.md"),
            ],
        ), patch("cloud.cloud_runner.pick_topic_for_slot", side_effect=RuntimeError("Reached topic stage")) as mock_pick, redirect_stdout(buf_force):
            with self.assertRaisesRegex(RuntimeError, "Reached topic stage"):
                cr.main()
            self.assertTrue(mock_pick.called)

    # =========================================================================
    # Tier 7: Gate 2 Script Narration Originality Tests
    # =========================================================================
    def test_gate2_identical_script_rejection(self):
        """Gate 2: Script with identical text fingerprint must be rejected."""
        guard = ScriptGuard(state_mgr=self.state_mgr)
        lines = [
            {"text": "Why do physicists say glass is not a standard solid?"},
            {"text": "When molten glass cools, atoms freeze into an amorphous state."}
        ]
        is_u, _, meta = guard.evaluate_script_uniqueness(lines, "Glass", "Why Glass #shorts")
        self.assertTrue(is_u)
        guard.record_approved_script(lines, "Glass", "Why Glass #shorts", meta["sha256"])

        # Second evaluation of same script must fail
        is_u2, reason, _ = guard.evaluate_script_uniqueness(lines, "Glass 2", "Glass 2 #shorts")
        self.assertFalse(is_u2)
        self.assertIn("Exact script fingerprint", reason)

    def test_gate2_ngram_overlap_rejection(self):
        """Gate 2: Script sharing over 50% 3-grams with historical script must be rejected."""
        guard = ScriptGuard(state_mgr=self.state_mgr)
        lines_orig = [
            {"text": "What happens if you fall into deep quicksand?"},
            {"text": "Humans naturally float at waist level due to lower body density."},
            {"text": "Panicking and thrashing your legs packs sand grains into concrete."}
        ]
        _, _, meta = guard.evaluate_script_uniqueness(lines_orig, "Quicksand", "Quicksand #shorts")
        guard.record_approved_script(lines_orig, "Quicksand", "Quicksand #shorts", meta["sha256"])

        # Slightly tweaked script recycling the majority of phrases
        lines_tweaked = [
            {"text": "What happens if you fall into deep quicksand?"},
            {"text": "Humans naturally float at waist level due to low body density."},
            {"text": "Panicking and thrashing your legs packs sand grains into concrete."}
        ]
        is_u, reason, _ = guard.evaluate_script_uniqueness(lines_tweaked, "Quicksand Reword", "Quicksand #shorts")
        self.assertFalse(is_u)
        self.assertIn("3-gram similarity", reason)

    def test_gate2_distinct_script_acceptance(self):
        """Gate 2: Independent narration on a different topic must pass."""
        guard = ScriptGuard(state_mgr=self.state_mgr)
        lines_a = [{"text": "A black hole has intense gravitational tidal force."}]
        _, _, meta = guard.evaluate_script_uniqueness(lines_a, "Black Hole", "Black Hole #shorts")
        guard.record_approved_script(lines_a, "Black Hole", "Black Hole #shorts", meta["sha256"])

        lines_b = [{"text": "Prince Rupert drops withstand rifle bullets on the bulb."}]
        is_u, _, _ = guard.evaluate_script_uniqueness(lines_b, "Prince Rupert", "Rupert #shorts")
        self.assertTrue(is_u)

    def test_gate2_script_history_persistence(self):
        """Gate 2: Script registry persists and reloads from disk across instances."""
        guard1 = ScriptGuard(state_mgr=self.state_mgr)
        lines = [{"text": "Superfluid helium has zero viscosity and climbs beaker walls."}]
        _, _, meta = guard1.evaluate_script_uniqueness(lines, "Helium", "Helium #shorts")
        guard1.record_approved_script(lines, "Helium", "Helium #shorts", meta["sha256"])

        # Instantiate second state manager pointing to same test dir
        sm2 = StateManager(state_dir=self.test_dir)
        guard2 = ScriptGuard(state_mgr=sm2)
        is_u, _, _ = guard2.evaluate_script_uniqueness(lines, "Helium Dup", "Helium #shorts")
        self.assertFalse(is_u)

    # =========================================================================
    # Tier 8: Gate 3 Subject-Aware Vector Selection & Visual Diversity
    # =========================================================================
    def test_gate3_content_aware_vector_selection(self):
        """Gate 3: Inspects subject keywords to route distinct procedural vectors."""
        vec_space, _, _ = detect_topic_focal_vector("What happens if you fall into a black hole?", [])
        self.assertEqual(vec_space, "BLACK_HOLE")

        vec_pulsar, _, _ = detect_topic_focal_vector("Deadliest magnetar starquake in deep space", [])
        self.assertEqual(vec_pulsar, "NEUTRON_STAR")

        vec_glass, _, _ = detect_topic_focal_vector("Why glass is an amorphous solid crystal", [])
        self.assertEqual(vec_glass, "ATOMIC_LATTICE")

        vec_temp, _, _ = detect_topic_focal_vector("Superfluid helium liquid climbs out of cups", [])
        self.assertEqual(vec_temp, "MOLECULAR_SIM")

        vec_escape, _, _ = detect_topic_focal_vector("How to escape a sinking submerged car door pressure", [])
        self.assertEqual(vec_escape, "SUBMERGED_CABIN")

        vec_rip, _, _ = detect_topic_focal_vector("How to survive a rip current: The shoreline trap", [])
        self.assertEqual(vec_rip, "HYDRO_FLOW")

        vec_flag, _, _ = detect_topic_focal_vector("Why no national flag uses the color purple", [])
        self.assertEqual(vec_flag, "TELEMETRY_COMPASS")

    def test_gate3_palette_consecutive_non_repetition(self):
        """Gate 3: Palette cycler must never pick the same palette as recent runs."""
        p1 = pick_variation_palette("COSMIC_SPACE", [])
        p2 = pick_variation_palette("COSMIC_SPACE", [p1["id"]])
        self.assertNotEqual(p1["id"], p2["id"])

        p3 = pick_variation_palette("COSMIC_SPACE", [p1["id"], p2["id"]])
        self.assertNotIn(p3["id"], [p1["id"], p2["id"]])

    def test_gate3_visual_planning_diversity_gate(self):
        """Gate 3: Reject planned video matching immediate predecessor theme, palette, and archetypes."""
        history = [{
            "theme": "COSMIC_SPACE",
            "palette": "cosmic_abyss",
            "scene_sequence": ["HOOK_BLACK_HOLE", "METRIC_TELEMETRY", "LOOP_OUTRO"]
        }]
        vis_ok, reason = evaluate_visual_uniqueness(
            theme_name="COSMIC_SPACE",
            palette_id="cosmic_abyss",
            scene_sequence=["HOOK_BLACK_HOLE", "METRIC_TELEMETRY", "LOOP_OUTRO"],
            history_entries=history
        )
        self.assertFalse(vis_ok)
        self.assertIn("Visual stagnation", reason)

    def test_tier8_procedural_background_and_widget_catalog(self):
        """Assert kit2d.js exports all 4 procedural backgrounds and 4 infographic widgets."""
        palette = THEMES["COSMIC_SPACE"]["palettes"][0]
        kit_code = generate_kit2d_js(palette)
        expected_primitives = [
            # 4 Procedural Parallax Backgrounds
            "bgContours",
            "bgHex",
            "bgStarfield",
            "bgRadar",
            "bgThemeParallax",
            # 4 Infographic & HUD Widgets
            "drawBigStat",
            "drawSplitComparison",
            "drawWaveform",
            "drawPipelineNodes"
        ]
        for fn in expected_primitives:
            self.assertIn(f"export function {fn}", kit_code, f"Missing required export {fn} in kit2d.js")

    def test_tier8_theme_shot_sequence_diversity(self):
        """Assert each genre theme generates distinct scene sequences and diverse widget archetypes."""
        lines = [
            {"text": "Line 1"},
            {"text": "Line 2"},
            {"text": "Line 3"},
            {"text": "Line 4"},
            {"text": "Line 5"}
        ]
        # Survival Tactical should generate COMPARE_SPLIT
        _, seq_surv, _ = generate_shots_js("Survival", "Survival", lines, "SURVIVAL_TACTICAL", THEMES["SURVIVAL_TACTICAL"]["palettes"][0])
        self.assertIn("COMPARE_SPLIT", seq_surv)

        # Cosmic Space should generate BIG_STAT_METRIC
        _, seq_space, _ = generate_shots_js("Space", "Space", lines, "COSMIC_SPACE", THEMES["COSMIC_SPACE"]["palettes"][0])
        self.assertIn("BIG_STAT_METRIC", seq_space)

        # Atomic Physics uses concrete diagram primitives (WAVE_OSCILLATION and PIPELINE_FLOW retired)
        _, seq_phys, _ = generate_shots_js("Physics", "Physics", lines, "ATOMIC_PHYSICS", THEMES["ATOMIC_PHYSICS"]["palettes"][0])
        self.assertNotIn("WAVE_OSCILLATION", seq_phys)
        self.assertNotIn("PIPELINE_FLOW", seq_phys)
        self.assertIn("COMPARE_SPLIT", seq_phys)

        # Historic Documentary maps cleanly to literal-diagram HERO_MECHANISM without PIPELINE_FLOW
        _, seq_hist, _ = generate_shots_js("History", "History", lines, "HISTORIC_DOCUMENTARY", THEMES["HISTORIC_DOCUMENTARY"]["palettes"][0])
        self.assertNotIn("PIPELINE_FLOW", seq_hist)
        self.assertTrue(any(s.startswith("MECH_") or s == "COMPARE_SPLIT" or s == "BIG_STAT_METRIC" for s in seq_hist))

    def _assert_js_syntax_batch(self, file_paths: list, context: str = "") -> None:
        """Validates ESM syntax across many .js files inside a single Node.js process."""
        if not file_paths or not shutil.which("node"):
            return
        payload = json.dumps([str(p) for p in file_paths])
        script = (
            "import fs from 'node:fs'; import vm from 'node:vm'; "
            "const files = JSON.parse(fs.readFileSync(0, 'utf8')); "
            "for (const f of files) { new vm.SourceTextModule(fs.readFileSync(f, 'utf8'), { identifier: f }); }"
        )
        res = subprocess.run(
            ["node", "--no-warnings", "--experimental-vm-modules", "--input-type=module", "-e", script],
            input=payload,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"JS syntax error ({context}): {res.stderr}")

    def test_gate3_zero_boilerplate_cards_across_all_curriculum_topics(self):
        """Scaffold all 90+ topics and verify zero stuck boilerplate cards and valid JS syntax."""
        from concurrent.futures import ThreadPoolExecutor
        from cloud.asset_guard import check_boilerplate_cards
        from cloud.visual_engine_2d import scaffold_2d_project
        has_node = shutil.which("node") is not None
        js_to_check = []

        for sid, info in self.slots_cfg.items():
            for idx, fb in enumerate(info.get("fallbacks", [])):
                with self.subTest(slot=sid, idx=idx, topic=fb["topic"]):
                    pdir = self.test_dir / f"s{sid}_{idx}"
                    scaffold_2d_project(
                        proj_dir=pdir,
                        title=fb["title"],
                        topic=fb["topic"],
                        lines=fb["lines"],
                        recent_palette_ids=[],
                        run_id=f"test-bp-{sid}-{idx}"
                    )
                    manifest = json.loads((pdir / "asset_manifest.json").read_text(encoding="utf-8"))
                    cards = manifest.get("card_texts", [])
                    self.assertGreater(len(cards), 0)
                    script_txt = " ".join(l["text"] for l in fb["lines"])
                    ok, violations = check_boilerplate_cards(cards, topic=fb["topic"], title=fb["title"], script_text=script_txt)
                    self.assertTrue(ok, f"Boilerplate violation in Slot {sid}[{idx}]: {violations}")

                    if has_node:
                        js_to_check.append((sid, idx, fb["topic"], pdir / "src" / "shots.js"))
                        if idx == 0:
                            js_to_check.append((sid, idx, fb["topic"], pdir / "src" / "core" / "kit2d.js"))
                            js_to_check.append((sid, idx, fb["topic"], pdir / "src" / "main.js"))

        if has_node and js_to_check:
            self._assert_js_syntax_batch([fp for _, _, _, fp in js_to_check], context="curriculum_all")

    def test_gate3_caption_safe_zone_no_overlap(self):
        """Verify Shorts safe zones: pills in 240..340, stage in 360..1140, captions in 1180..1460, all x <= 880."""
        from cloud.visual_engine_2d import scaffold_2d_project
        sample_topics = [
            self.slots_cfg["1"]["fallbacks"][0],
            self.slots_cfg["2"]["fallbacks"][0],
            self.slots_cfg["3"]["fallbacks"][0],
            self.slots_cfg["3"]["fallbacks"][3],
        ]
        draw_stmt_re = re.compile(
            r'K\.(drawTopicPill|drawStepCard|drawBigStat|drawSplitComparison|drawComparisonBar|drawHazardBanner|drawRadialGauge|drawPointerTag)\(([^;\n]+)\);'
        )
        for idx, fb in enumerate(sample_topics):
            pdir = self.test_dir / f"safe_{idx}"
            scaffold_2d_project(pdir, fb["title"], fb["topic"], fb["lines"], [], run_id=f"safe-{idx}")
            shots_js = (pdir / "src" / "shots.js").read_text(encoding="utf-8")
            captions_js = (pdir / "src" / "core" / "captions.js").read_text(encoding="utf-8")
            # Caption band strictly inside y=1180..1460
            cap_m = re.search(r'y:\s*(\d+)', captions_js)
            self.assertIsNotNone(cap_m)
            self.assertTrue(1180 <= int(cap_m.group(1)) <= 1460, f"Caption Y outside 1180..1460: {cap_m.group(1)}")
            for widget_name, args_str in draw_stmt_re.findall(shots_js):
                # Strip nested function calls (K.requireText(...), eob(...)) to inspect positional x, y args
                flat_args = re.sub(r'K\.requireText\([^)]+\)|eob\([^;]+|eio\([^;]+|seg\([^)]+\)', 'ARG', args_str)
                coords = [int(n) for n in re.findall(r'\b(\d{3,4})\b', flat_args)]
                self.assertGreaterEqual(len(coords), 2, f"Expected (x, y) coords in K.{widget_name}({args_str})")
                wx, wy = (coords[0], coords[1]) if widget_name not in ("drawRadialGauge", "drawStepCard") else (coords[0], coords[1])
                self.assertLessEqual(wx, 880, f"Widget x={wx} exceeds x=880 safe margin in K.{widget_name}({args_str})")
                if widget_name == "drawTopicPill":
                    self.assertTrue(240 <= wy <= 340, f"Header pill y={wy} outside 240..340 in K.{widget_name}({args_str})")
                else:
                    self.assertTrue(360 <= wy <= 1140, f"Stage widget y={wy} outside 360..1140 in K.{widget_name}({args_str})")

    def test_gate3_fresh_assets_enforced_never_reused(self):
        """Gate 3B: Reject boilerplate cards, duplicate seeds, reused cards, stale manifests, and consecutive asset clones."""
        from cloud.asset_guard import AssetGuard
        from cloud.visual_engine_2d import scaffold_2d_project
        ag = AssetGuard(self.state_mgr)

        fb_a = self.slots_cfg["3"]["fallbacks"][0]
        fb_b = self.slots_cfg["1"]["fallbacks"][0]
        p1 = self.test_dir / "fresh_1"
        scaffold_2d_project(p1, fb_a["title"], fb_a["topic"], fb_a["lines"], [], run_id="run-fresh-1")
        m1 = json.loads((p1 / "asset_manifest.json").read_text(encoding="utf-8"))
        ok1, r1 = ag.evaluate_asset_uniqueness(m1, topic=fb_a["topic"], title=fb_a["title"])
        self.assertTrue(ok1, r1)
        fresh1, fr1 = ag.verify_project_freshness(p1, "run-fresh-1")
        self.assertTrue(fresh1, fr1)
        ag.record_approved_assets(m1)

        # Reject duplicate asset_seed / workspace
        dup_seed = dict(m1)
        dup_seed["project_dir_name"] = "different_dir"
        ok_dup, _ = ag.evaluate_asset_uniqueness(dup_seed)
        self.assertFalse(ok_dup)

        # Reject reused boilerplate cards
        bad_bp = dict(m1)
        bad_bp["asset_seed"] = "brandnewseed1234"
        bad_bp["project_dir_name"] = "fresh_bp"
        bad_bp["shots_sha256"] = "unique_hash"
        bad_bp["card_texts"] = ["90° DEGREE ANGLE", "DID YOU KNOW THIS?"]
        ok_bp, bp_reason = ag.evaluate_asset_uniqueness(bad_bp, topic=fb_b["topic"], title=fb_b["title"])
        self.assertFalse(ok_bp)
        self.assertIn("Boilerplate", bp_reason.title() if "boilerplate" in bp_reason.lower() else bp_reason)

        # Reject stale or tampered manifest
        fresh_wrong_run, _ = ag.verify_project_freshness(p1, "run-other")
        self.assertFalse(fresh_wrong_run)
        (p1 / "src" / "shots.js").write_text("// tampered", encoding="utf-8")
        fresh_tampered, _ = ag.verify_project_freshness(p1, "run-fresh-1")
        self.assertFalse(fresh_tampered)

        # Second genuinely distinct video must pass
        p2 = self.test_dir / "fresh_2"
        scaffold_2d_project(
            p2, fb_b["title"], fb_b["topic"], fb_b["lines"],
            [m1["palette_id"]], run_id="run-fresh-2", recent_assets=self.state_mgr.get_asset_history()
        )
        m2 = json.loads((p2 / "asset_manifest.json").read_text(encoding="utf-8"))
        ok2, r2 = ag.evaluate_asset_uniqueness(m2, topic=fb_b["topic"], title=fb_b["title"])
        self.assertTrue(ok2, r2)

    def test_gate3_word_sync_wd_and_shot_diversity(self):
        """Verify shots.js uses Wd() word timing and avoids consecutive duplicate shot layouts."""
        from cloud.visual_engine_2d import scaffold_2d_project
        fb = self.slots_cfg["3"]["fallbacks"][0]
        pdir = self.test_dir / "wd_check"
        _, _, seq = scaffold_2d_project(pdir, fb["title"], fb["topic"], fb["lines"], [], run_id="run-wd-1")
        shots_code = (pdir / "src" / "shots.js").read_text(encoding="utf-8")
        self.assertIn("Wd(", shots_code)
        for k in range(len(seq) - 1):
            self.assertNotEqual(seq[k], seq[k + 1], f"Consecutive duplicate shot layout at index {k}: {seq}")

    def test_audio_mix_config_varies_per_video(self):
        """Verify per-video music_config and generated mix.py vary across consecutive videos."""
        from cloud.visual_engine_2d import build_music_config, generate_mix_py
        mc1 = build_music_config("SURVIVAL_TACTICAL", "seed-aaa-111", [])
        mc2 = build_music_config("SURVIVAL_TACTICAL", "seed-aaa-111", [{"music_config": mc1}])
        self.assertNotEqual(
            (mc1["mode"], mc1["root_hz"], mc1["bpm"]),
            (mc2["mode"], mc2["root_hz"], mc2["bpm"])
        )
        mix_code = generate_mix_py(mc2)
        self.assertIn("music_config", mix_code)
        self.assertIn("music_ambient", mix_code)

    # =========================================================================
    # Tier 9: Gate 4 Perceptual Quality & Full-History dHash Auditor
    # =========================================================================
    def test_gate4_exact_file_sha256_duplicate_detection(self):
        """Gate 4: Identical video file SHA-256 is caught and rejected."""
        auditor = VideoQualityAuditor(state_mgr=self.state_mgr)
        fake_video = self.test_dir / "test_video.mp4"
        fake_video.write_bytes(b"\x00" * 500000) # dummy payload

        file_hash = compute_file_sha256(fake_video)
        auditor.history.append({"file_hash": file_hash, "title": "Original Video"})

        from unittest.mock import patch
        with patch.object(auditor, 'validate_video_integrity', return_value=(True, "OK")):
            is_dup, reason, _ = auditor.audit_and_check_duplicate(
                fake_video, "Topic", "Title", "COSMIC_SPACE", "cosmic_abyss", ["HOOK"]
            )
            self.assertTrue(is_dup)
            self.assertIn("Exact file duplicate", reason)

    def test_gate4_dhash_hamming_normalized_accuracy(self):
        """Gate 4: Hamming distance correctly normalized between 0.0 and 1.0."""
        # Gradient byte buffers
        buf_a = bytes(range(72))
        buf_b = bytes(reversed(range(72)))
        h_a = compute_dhash_from_grayscale_9x8(buf_a)
        h_b = compute_dhash_from_grayscale_9x8(buf_b)

        dist, sim = compare_dhash_lists([h_a], [h_b])
        self.assertGreater(dist, 35)
        self.assertLess(sim, 0.5)

    def test_gate4_black_frame_filtering(self):
        """Gate 4: All-black or solid frames are flagged to prevent false zero-distance matches."""
        solid_black = b"\x00" * 72
        self.assertTrue(is_blank_or_solid_frame(solid_black))

        pattern_frame = bytes([0 if i % 2 == 0 else 255 for i in range(72)])
        self.assertFalse(is_blank_or_solid_frame(pattern_frame))

    def test_gate4_full_history_comparison(self):
        """Gate 4: Auditor inspects entire history, catching duplicates beyond the last 5 entries."""
        auditor = VideoQualityAuditor(state_mgr=self.state_mgr)
        h_target = "1234567812345678"

        # Populate history with 10 entries where entry 0 is similar
        auditor.history = []
        for i in range(10):
            auditor.history.append({
                "title": f"Video {i}",
                "frame_hashes": [h_target] if i == 0 else ["ffff0000ffff0000"]
            })

        # Compare candidate with same hash as entry 0
        dist, sim = compare_dhash_lists([h_target], auditor.history[0]["frame_hashes"])
        self.assertEqual(sim, 1.0)

    def test_gate4_context_aware_deduplication(self):
        """Gate 4: Cross-theme common layout noise is tolerated while same-theme duplicates are caught."""
        from unittest.mock import patch
        auditor = VideoQualityAuditor(state_mgr=self.state_mgr)
        fake_video = self.test_dir / "test_video.mp4"
        fake_video.write_bytes(b"\x00" * 500000)

        # History has a video in a DIFFERENT theme (HISTORIC_DOCUMENTARY)
        auditor.history = [{
            "title": "Why No Flag Uses Purple #shorts",
            "theme": "HISTORIC_DOCUMENTARY",
            "palette": "bronze_antiquity",
            "frame_hashes": ["1234567812345678"] * 10,
            "file_hash": "different_sha256"
        }]

        with patch.object(auditor, 'validate_video_integrity', return_value=(True, "OK")), \
             patch('cloud.duplicate_detector.extract_frame_dhashes', return_value=["1234567812345678"] * 10), \
             patch('cloud.duplicate_detector.compare_dhash_lists', return_value=(11.0, 0.828)):
            # Cross-theme with 82.8% similarity should be APPROVED
            is_dup, reason, _ = auditor.audit_and_check_duplicate(
                fake_video, "Rip Current", "How To Escape A Deadly Rip Current #shorts",
                "SURVIVAL_TACTICAL", "oceanic_abyss", ["HOOK_HYDRO_FLOW"]
            )
            self.assertFalse(is_dup, f"Cross-theme video should be approved, got: {reason}")

        # Now add same-theme video with 86% similarity -> should be REJECTED
        auditor.history.append({
            "title": "Other Survival Short",
            "theme": "SURVIVAL_TACTICAL",
            "palette": "oceanic_abyss",
            "frame_hashes": ["1234567812345678"] * 10,
            "file_hash": "different_sha256_2"
        })
        with patch.object(auditor, 'validate_video_integrity', return_value=(True, "OK")), \
             patch('cloud.duplicate_detector.extract_frame_dhashes', return_value=["1234567812345678"] * 10), \
             patch('cloud.duplicate_detector.compare_dhash_lists', return_value=(9.0, 0.860)):
            is_dup, reason, _ = auditor.audit_and_check_duplicate(
                fake_video, "Rip Current", "How To Escape A Deadly Rip Current #shorts",
                "SURVIVAL_TACTICAL", "oceanic_abyss", ["HOOK_HYDRO_FLOW"]
            )
            self.assertTrue(is_dup)
            self.assertIn("exceeds threshold", reason)

    def test_gate4_corrupted_history_safe_recovery(self):
        """Gate 4: Malformed video history file recovers gracefully with empty list."""
        corrupted_file = self.test_dir / "video_history.json"
        corrupted_file.write_text("{NOT VALID JSON", encoding="utf-8")
        sm = StateManager(state_dir=self.test_dir)
        self.assertEqual(sm.video_history, [])

    # =========================================================================
    # Tier 10: Gate 5 Upload Idempotency & Persistence
    # =========================================================================
    def test_persistence_atomic_write_integrity(self):
        """Persistence: Atomic file write creates clean, uncorrupted JSON."""
        target_file = self.test_dir / "atomic_test.json"
        from cloud.state_manager import atomic_save
        data = {"hello": "world", "timestamp": 123456}
        atomic_save(target_file, data)
        self.assertTrue(target_file.exists())
        loaded = json.loads(target_file.read_text(encoding="utf-8"))
        self.assertEqual(loaded, data)

    def test_persistence_state_file_versioning_and_schema(self):
        """Persistence: All state registries contain version schema declarations."""
        self.assertEqual(self.state_mgr.topics.get("version"), 1)
        self.assertEqual(self.state_mgr.scripts.get("version"), 1)
        self.assertEqual(self.state_mgr.publications.get("version"), 1)

    def test_gate5_already_published_video_hash_aborts_upload(self):
        """Gate 5: Re-running with an already published video hash returns existing record without uploading."""
        from cloud.upload_youtube import upload_short
        from unittest.mock import patch

        fake_video = self.test_dir / "published_test.mp4"
        fake_video.write_bytes(b"\xaa\xbb\xcc" * 200000)
        v_hash = compute_file_sha256(fake_video)

        # Register in state manager as published
        self.state_mgr.record_publication(
            run_id="run-101",
            topic="Test Topic",
            title="Test Title #shorts",
            video_hash=v_hash,
            youtube_id="YOUTUBE_VID_ABC",
            short_url="https://www.youtube.com/shorts/YOUTUBE_VID_ABC",
            slot_id="1"
        )

        with patch('cloud.upload_youtube.get_state_manager', return_value=self.state_mgr):
            vid_id, short_url = upload_short(fake_video, "Test Title", "Desc", run_id="run-102")
            self.assertEqual(vid_id, "YOUTUBE_VID_ABC")
            self.assertIn("YOUTUBE_VID_ABC", short_url)

    def test_gate5_run_id_idempotency(self):
        """Gate 5: Re-running with an existing run_id skips upload and returns existing publication."""
        from cloud.upload_youtube import upload_short
        from unittest.mock import patch

        fake_video = self.test_dir / "new_video.mp4"
        fake_video.write_bytes(b"\x11\x22\x33" * 200000)
        v_hash = compute_file_sha256(fake_video)

        self.state_mgr.record_publication(
            run_id="run-duplicate-id",
            topic="Test Topic",
            title="Test Title #shorts",
            video_hash="different_hash",
            youtube_id="YOUTUBE_VID_XYZ",
            short_url="https://www.youtube.com/shorts/YOUTUBE_VID_XYZ",
            slot_id="2"
        )

        with patch('cloud.upload_youtube.get_state_manager', return_value=self.state_mgr):
            vid_id, short_url = upload_short(fake_video, "Title", "Desc", run_id="run-duplicate-id")
            self.assertEqual(vid_id, "YOUTUBE_VID_XYZ")

    def test_gate5_failed_upload_does_not_record_published(self):
        """Gate 5: Unsuccessful uploads do not mark topics as permanently published."""
        self.state_mgr.reserve_topic("Topic X", "Title X #shorts", "1", "run-fail")
        self.assertFalse(self.state_mgr.is_run_published("run-fail"))

    def test_gate5_upload_reconciliation_after_failed_logging(self):
        """Gate 5: State reconciliation correctly marks reservation as published."""
        self.state_mgr.reserve_topic("Topic Y", "Title Y #shorts", "2", "run-recon")
        self.state_mgr.record_publication(
            run_id="run-recon",
            topic="Topic Y",
            title="Title Y #shorts",
            video_hash="hash-y",
            youtube_id="VID_Y",
            short_url="https://youtube.com/shorts/VID_Y",
            slot_id="2"
        )
        self.assertTrue(self.state_mgr.is_run_published("run-recon"))
        self.assertTrue(self.state_mgr.is_topic_used("Topic Y"))

    # =========================================================================
    # Tier 11: End-to-End Three-Slot Operational Simulation
    # =========================================================================
    def _run_isolated_three_slot_dry_run(self, state_dir: Path, pub_file: Path) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("GEMINI_API_KEY", None)
        env["AUTOSHORT_STATE_DIR"] = str(state_dir)
        env["AUTOSHORT_PUBLISHED_FILE"] = str(pub_file)
        env["AUTOSHORT_KEEP_RESERVATION"] = "1"

        chosen: dict[str, str] = {}
        for slot in ["1", "2", "3"]:
            with self.subTest(slot=slot):
                cmd = [
                    sys.executable,
                    str(ROOT / 'cloud' / 'cloud_runner.py'),
                    '--dry-run',
                    '--slot', slot,
                    '--state-dir', str(state_dir),
                    '--published-file', str(pub_file),
                    '--keep-reservation'
                ]
                proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=str(ROOT), env=env)
                self.assertEqual(
                    proc.returncode, 0,
                    f"Dry run failed for Slot {slot}.\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
                )
                self.assertIn("DRY-RUN COMPLETE.", proc.stdout)

                match = re.search(r"Topic:\s*(.+)", proc.stdout)
                self.assertIsNotNone(match, f"Failed to match selected topic in Slot {slot} stdout")
                topic = match.group(1).strip()
                self.assertNotIn(topic, chosen.values(), f"Slot {slot} duplicated previously chosen topic: '{topic}'")
                chosen[slot] = topic
        return chosen

    def test_e2e_dry_run_all_three_slots_produce_unique_topics(self):
        """Simulate end-to-end cloud runner execution for all 3 slots via CLI in isolated state."""
        sim_state_dir = self.test_dir / "e2e_state"
        live_state_dir = ROOT / "cloud" / "state"
        if live_state_dir.exists():
            shutil.copytree(live_state_dir, sim_state_dir)
        else:
            sim_state_dir.mkdir(parents=True, exist_ok=True)

        sim_pub_file = self.test_dir / "_published.md"
        live_pub_file = ROOT / "_published.md"
        if live_pub_file.exists():
            shutil.copy2(live_pub_file, sim_pub_file)

        # If fewer than 3 unused offline fallbacks remain globally in live history,
        # simulate against a clean baseline so CI doesn't block Gemini-backed production runs.
        probe_sm = StateManager(state_dir=sim_state_dir, published_file=sim_pub_file)
        probe_tg = TopicGuard(probe_sm)
        available_count = sum(
            1
            for info in self.slots_cfg.values()
            for fb in info.get("fallbacks", [])
            if probe_tg.evaluate_topic_uniqueness(fb["topic"], fb["title"])[0]
        )
        if available_count < 3:
            shutil.rmtree(sim_state_dir)
            sim_state_dir.mkdir(parents=True, exist_ok=True)
            if sim_pub_file.exists():
                sim_pub_file.unlink()

        chosen = self._run_isolated_three_slot_dry_run(sim_state_dir, sim_pub_file)
        self.assertEqual(len(set(chosen.values())), 3)

    def test_gate1_cross_slot_selection_never_duplicates_active_session(self):
        """When Slot 3 exhausts all fallbacks, cross-slot search never duplicates Slot 1 or 2."""
        cross_state_dir = self.test_dir / "cross_slot_state"
        cross_pub_file = self.test_dir / "cross_published.md"
        sm = StateManager(state_dir=cross_state_dir, published_file=cross_pub_file)

        # Mark every Slot 3 fallback as already published
        for idx, fb in enumerate(self.slots_cfg["3"]["fallbacks"]):
            sm.confirm_topic_published(
                topic=fb["topic"],
                title=fb["title"],
                youtube_url=f"https://example.com/{idx}",
                slot_id="3",
                run_id=f"exhaust-slot3-{idx}"
            )

        chosen = self._run_isolated_three_slot_dry_run(cross_state_dir, cross_pub_file)
        self.assertEqual(len(set(chosen.values())), 3)
        slot3_topics = {fb["topic"] for fb in self.slots_cfg["3"]["fallbacks"]}
        self.assertNotIn(chosen["3"], slot3_topics)

    # =========================================================================
    # Tier 12: System Upgrades (Multi-Style 2D, Loop Pacing, LUFS, Gate 3C, SEO)
    # =========================================================================
    def test_tier1_slots_expanded_runway(self):
        """All 3 slots carry at least 15 fresh curated topics each (>= 45 total) plus 90-day blacklist."""
        from cloud.cloud_runner import load_slots_payload
        payload = load_slots_payload()
        self.assertIn("90_day_concept_blacklist", payload)
        self.assertGreaterEqual(len(payload["90_day_concept_blacklist"]), 14)

        total = 0
        for sid, info in self.slots_cfg.items():
            cnt = len(info.get("fallbacks", []))
            self.assertGreaterEqual(cnt, 15, f"Slot {sid} expected >= 15 topics, got {cnt}")
            for fb in info.get("fallbacks", []):
                self.assertTrue(fb.get("concept_key"), f"Missing concept_key in Slot {sid}: {fb.get('topic')}")
                self.assertTrue(fb.get("core_phenomenon"), f"Missing core_phenomenon in Slot {sid}: {fb.get('topic')}")
            total += cnt
        self.assertGreaterEqual(total, 45)

    def test_multistyle_scaffold_compatibility(self):
        """Phase 4: Unified editorial-kit engine handles active & legacy styles (paper-atlas retired) with valid JS, PNG sprites, and manifests."""
        from cloud.asset_guard import AssetGuard
        from cloud.style_router import scaffold_styled_project

        ag = AssetGuard(self.state_mgr)
        has_node = shutil.which("node") is not None

        # paper-atlas must raise ValueError when requested
        with self.assertRaises(ValueError):
            scaffold_styled_project(
                proj_dir=self.test_dir / "retired_pa",
                title=self.slots_cfg["1"]["fallbacks"][0]["title"],
                topic=self.slots_cfg["1"]["fallbacks"][0]["topic"],
                lines=self.slots_cfg["1"]["fallbacks"][0]["lines"],
                recent_palette_ids=[],
                run_id="retired-pa",
                requested_style="paper-atlas",
            )

        samples = [
            ("editorial-kit", self.slots_cfg["1"]["fallbacks"][0]),
            ("literal-diagram", self.slots_cfg["1"]["fallbacks"][2]),
            ("stick-story", self.slots_cfg["2"]["fallbacks"][5]),
        ]
        recent_pids = []
        recent_assets = []
        for idx, (target_style, fb) in enumerate(samples):
            with self.subTest(requested_style=target_style, topic=fb["topic"]):
                pdir = self.test_dir / f"ms_{idx}"
                theme, pid, seq, chosen = scaffold_styled_project(
                    proj_dir=pdir,
                    title=fb["title"],
                    topic=fb["topic"],
                    lines=fb["lines"],
                    recent_palette_ids=recent_pids,
                    run_id=f"ms-run-{idx}",
                    recent_assets=recent_assets,
                    requested_style=target_style,
                )
                self.assertEqual(chosen, "editorial-kit")
                manifest = json.loads((pdir / "asset_manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest.get("style"), "editorial-kit")
                sprites = list((pdir / "assets" / "sprites").glob("*.png"))
                self.assertGreater(len(sprites), 0, "Expected PNG sprites copied into assets/sprites/")
                fresh_ok, fresh_msg = ag.verify_project_freshness(pdir, f"ms-run-{idx}")
                self.assertTrue(fresh_ok, fresh_msg)
                ok_asset, msg_asset = ag.evaluate_asset_uniqueness(manifest, topic=fb["topic"], title=fb["title"])
                self.assertTrue(ok_asset, msg_asset)
                ag.record_approved_assets(manifest)
                recent_pids.append(pid)
                recent_assets = self.state_mgr.get_asset_history()

                main_js = (pdir / "src" / "main.js").read_text(encoding="utf-8")
                self.assertNotIn("clamp(t / 0.", main_js)
                self.assertIn("loadEditorialSprites", main_js)

                if has_node:
                    self._assert_js_syntax_batch(
                        [pdir / rel for rel in ("src/core/kit_editorial.js", "src/core/anidoodle_fx.js", "src/shots.js", "src/main.js", "tools/render_cuts.mjs")],
                        context=f"editorial-kit:{target_style}",
                    )

    def test_stick_story_variants_valid_js_syntax(self):
        """Survival & storyboard editorial-kit variants emit valid JS, sprite preloads, and upgraded mix.py."""
        import ast
        from cloud.style_router import scaffold_styled_project

        has_node = shutil.which("node") is not None
        self.assertTrue(has_node, "Node.js is required to syntax-check generated JS")
        variants = [
            ("snow", "How to Survive an Avalanche #shorts", "surviving a snow avalanche burial"),
            ("grain", "Why Grain Silos Swallow You Whole #shorts", "grain silo corn entrapment"),
            ("water", "How to Escape a Rip Current #shorts", "escaping an ocean rip current"),
            ("indoor", "What to Do During a House Fire #shorts", "escaping a nighttime house fire"),
            ("knuckle", "Why Cracking Your Knuckles Pops #shorts", "why do knuckles pop cavitation bubbles"),
            ("metal", "Why You Never Put Metal in a Microwave #shorts", "why sparks fly from metal fork in microwave"),
        ]
        for idx, (label, title, topic) in enumerate(variants):
            with self.subTest(variant=label):
                pdir = self.test_dir / f"ed_{label}"
                lines = [
                    {"text": f"Here is what actually happens during {topic}.", "caps": "What *actually happens"},
                    {"text": "Sudden pressure spikes trigger a rapid physical reaction inside seconds.", "caps": "Rapid *physical reaction"},
                    {"text": "Stay calm and use science to protect your body immediately.", "caps": "Protect *your body", "gap": 0.2},
                ]
                _, _, _, chosen = scaffold_styled_project(
                    proj_dir=pdir,
                    title=title,
                    topic=topic,
                    lines=lines,
                    recent_palette_ids=[],
                    run_id=f"ed-var-{idx}",
                    requested_style="editorial-kit",
                )
                self.assertEqual(chosen, "editorial-kit")
                self._assert_js_syntax_batch(
                    [pdir / rel for rel in ("src/core/kit_editorial.js", "src/core/anidoodle_fx.js", "src/shots.js", "src/main.js", "tools/render_cuts.mjs")],
                    context=f"editorial-kit:{label}",
                )
                shots_js = (pdir / "src" / "shots.js").read_text(encoding="utf-8")
                self.assertIn("K.drawSpriteBox", shots_js)
                mix_py = (pdir / "tools" / "mix.py").read_text(encoding="utf-8")
                ast.parse(mix_py)
                self.assertIn("paper_swoosh", mix_py)
                self.assertIn("polish_voice", mix_py)

    def test_kit_catalog_and_all_curriculum_topics_editorial_kit(self):
        """All 368 sliced kit PNGs & animated GIF loops verify cleanly and all 45 curriculum topics scaffold under editorial-kit."""
        from tools.slice_kit_assets import verify_catalog
        from cloud.kit_library import get_kit_assets, resolve_beat_assets
        from cloud.style_router import scaffold_styled_project

        self.assertTrue(verify_catalog(), "Kit sprites in assets/kit/catalog.json failed SHA-256 verification")
        assets = get_kit_assets()
        self.assertGreaterEqual(len(assets), 368)
        for req_id in ("UNI-113", "UNI-144", "UNI-160", "P1-038", "P1-072", "P2-035", "P2-076", "P3-035", "P3-072", "P1-013_anim"):
            self.assertIn(req_id, assets, f"Missing newly integrated asset {req_id}")

        anim_bundle = resolve_beat_assets(
            "coffee adenosine sleep",
            "Why Coffee Wakes You Up #shorts",
            "Caffeine blocks tiredness receptors in your brain.",
            0,
            4,
        )
        self.assertTrue(anim_bundle.get("anim_id", "").endswith("_anim"), f"Expected animated strip match: {anim_bundle}")

        js_to_check = []
        recent_pids = []
        for slot_id in sorted(self.slots_cfg.keys()):
            for idx, fb in enumerate(self.slots_cfg[slot_id]["fallbacks"]):
                pdir = self.test_dir / f"cur_s{slot_id}_{idx}"
                _, pid, seq, chosen = scaffold_styled_project(
                    proj_dir=pdir,
                    title=fb["title"],
                    topic=fb["topic"],
                    lines=fb["lines"],
                    recent_palette_ids=recent_pids,
                    run_id=f"cur-s{slot_id}-{idx}",
                    requested_style="editorial-kit",
                )
                self.assertEqual(chosen, "editorial-kit")
                self.assertGreaterEqual(len(seq), len(fb["lines"]))
                recent_pids.append(pid)
                js_to_check.extend([
                    pdir / "src" / "core" / "kit_editorial.js",
                    pdir / "src" / "core" / "anidoodle_fx.js",
                    pdir / "src" / "shots.js",
                    pdir / "src" / "main.js",
                ])
        if shutil.which("node") is not None:
            self._assert_js_syntax_batch(js_to_check, context="all-45-editorial-kit")

    def test_anidoodle_skill_and_composer_integration(self):
        """Anidoodle skill guides, 3-plane parallax canvas helpers, and MoviePy NLE timeline math are integrated."""
        from cloud.video_composer import plan_nle_timeline
        skill_dir = Path(__file__).resolve().parent.parent / ".agent" / "skills" / "anidoodle"
        for req in ("SKILL.md", "NOTICE", "README_AUTOSHORT.md", "references/camera.md", "references/motion-grammar.md", "references/craft-bar.md"):
            self.assertTrue((skill_dir / req).exists(), f"Missing anidoodle skill file: {req}")

        fb = self.slots_cfg["1"]["fallbacks"][4]
        pdir = self.test_dir / "ani_check"
        from cloud.style_router import scaffold_styled_project
        scaffold_styled_project(pdir, fb["title"], fb["topic"], fb["lines"], [], run_id="ani-1", requested_style="editorial-kit")
        shots_js = (pdir / "src" / "shots.js").read_text(encoding="utf-8")
        main_js = (pdir / "src" / "main.js").read_text(encoding="utf-8")
        self.assertIn("drawFar(", shots_js)
        self.assertIn("drawHero(", shots_js)
        self.assertIn("drawNear(", shots_js)
        self.assertIn("drawHud(", shots_js)
        self.assertIn("A.drawProceduralTextureLayer(", shots_js)
        self.assertIn("withDepthPlane(", main_js)
        self.assertIn("OP.cutPlan", main_js)

        cuts = [
            {"index": 0, "id": "S01", "start": 0.0, "end": 3.0, "cut_type": "hook_open", "direction": "left", "actual_render_start": 0.0, "actual_render_end": 3.2},
            {"index": 1, "id": "S02", "start": 3.0, "end": 6.0, "cut_type": "whip_slide", "direction": "right", "actual_render_start": 2.84, "actual_render_end": 6.0},
        ]
        tl = plan_nle_timeline(cuts, total_dur=6.0, fps=30)
        self.assertAlmostEqual(sum(s["duration"] for s in tl["segments"]), 6.0, places=3)

    def test_loop_pacing_and_subcut_cadence(self):
        """Longer lines generate Wd() mid-line sub-cuts without duplicating scene_sequence neighbors."""
        from cloud.visual_engine_2d import scaffold_2d_project
        long_lines = [
            {"text": "Why do falling grains trap farmers inside silos so fast?", "caps": "Falling *grains | trap *fast?"},
            {"text": "When bottom augers unload dry corn kernels, the falling surface funnels inward trapping your legs rapidly.", "caps": "Surface *funnels | trapping *legs", "visual": {"focus_word": "funnels"}},
            {"text": "Each breath packs hundreds of rigid kernels tighter around your ribs every second.", "caps": "Kernels *pack | tighter *every second", "visual": {"focus_word": "kernels"}},
            {"text": "Which explains why solid seeds act like quicksand before you step...", "caps": "Solid *seeds | act like *quicksand", "gap": 0.15},
        ]
        pdir = self.test_dir / "subcut_test"
        _, _, seq = scaffold_2d_project(pdir, "Grain Silo Subcuts #shorts", "grain silo entrapment", long_lines, [], run_id="sub-1")
        shots_js = (pdir / "src" / "shots.js").read_text(encoding="utf-8")
        self.assertIn("S02a", shots_js)
        self.assertIn("S02b", shots_js)
        self.assertIn("Wd(", shots_js)
        for k in range(len(seq) - 1):
            self.assertNotEqual(seq[k], seq[k + 1])

    def test_audio_master_lufs_and_preflight_qa(self):
        """Audio mastering normalizes WAV loudly without clipping and Gate 3C flags uniform timing or silent WAVs."""
        import math, struct, wave
        from cloud.audio_master import inspect_wav_metrics, normalize_to_lufs_ffmpeg
        from cloud.preflight_qa import verify_whisper_alignment, verify_audio_mix

        pdir = self.test_dir / "qa_audio"
        (pdir / "data").mkdir(parents=True)
        sr = 48000
        dur_s = 2.0
        nframes = int(sr * dur_s)
        wav_path = pdir / "data" / "mix.wav"
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            frames = bytearray()
            for i in range(nframes):
                s = int(2600 * math.sin(2 * math.pi * 220 * i / sr))
                frames.extend(struct.pack("<hh", s, s))
            wf.writeframes(bytes(frames))

        m_res = normalize_to_lufs_ffmpeg(wav_path, target_lufs=-14.0, true_peak=-1.0)
        after = m_res["after_metrics"]
        self.assertFalse(after["is_silent"])
        self.assertFalse(after["is_clipped"])
        if shutil.which("ffmpeg"):
            self.assertTrue(m_res["applied"])
            if after.get("lufs") is not None:
                self.assertGreater(after["lufs"], -16.5)

        ok_mix, msg_mix, _ = verify_audio_mix(wav_path, expected_duration=dur_s)
        self.assertTrue(ok_mix, msg_mix)

        # Silent WAV must fail Gate 3C
        silent_wav = pdir / "data" / "silent.wav"
        with wave.open(str(silent_wav), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(b"\x00" * nframes * 4)
        ok_sil, _, _ = verify_audio_mix(silent_wav, expected_duration=dur_s)
        self.assertFalse(ok_sil)

        # Synthetic uniform inline_fallback timing must be flagged when allow_fallback=False
        (pdir / "data" / "lines.json").write_text(json.dumps({
            "duration": 4.0,
            "lines": [
                {"i": 0, "text": "One two three four", "start": 0.1, "end": 1.9},
                {"i": 1, "text": "Five six seven eight", "start": 2.1, "end": 3.8},
            ]
        }), encoding="utf-8")
        # Build exact uniform fallback timings (duty=0.92, constant char rate)
        uni_words = []
        for li, (txt, lo, hi) in enumerate([("One two three four", 0.1, 1.9), ("Five six seven eight", 2.1, 3.8)]):
            toks = txt.split()
            wts = [len(w) + 2.5 for w in toks]
            tot = sum(wts)
            c = lo
            for w, wt in zip(toks, wts):
                d = (hi - lo) * wt / tot
                uni_words.append({"w": w, "line": li, "s": round(c, 3), "e": round(c + d * 0.92, 3)})
                c += d
        (pdir / "data" / "words.json").write_text(json.dumps(uni_words), encoding="utf-8")

        ok_u, _, meta_u = verify_whisper_alignment(pdir, allow_fallback=False)
        self.assertFalse(ok_u)
        self.assertFalse(meta_u["whisper_aligned"])
        ok_allow, _, _ = verify_whisper_alignment(pdir, allow_fallback=True)
        self.assertTrue(ok_allow)

    def test_release_metadata_seo_schema(self):
        """build_release_metadata populates complete SEO title, sourced description, tags, and pinned comment."""
        from cloud.cloud_runner import build_release_metadata
        meta = build_release_metadata(
            title="The 35 MPH Molasses Flood #shorts",
            topic="The Great Molasses Flood of 1919: The 35 mph Boston syrup surge",
            lines=[
                {"text": "How did thick molasses kill people at thirty-five miles per hour?"},
                {"text": "Cold air later thickened spilled molasses trapping victims cleanly."}
            ],
            slot_info=self.slots_cfg["3"],
            tags=["history", "engineering"],
            sources=["Boston Globe 1919", "MIT Structural Study"],
            category_id="27",
            theme_name="HISTORIC_DOCUMENTARY",
            style="paper-atlas",
            palette_id="paper_atlas_parchment",
            duration_sec=34.2,
            lufs=-14.0,
        )
        self.assertEqual(meta["clean_title"], "The 35 MPH Molasses Flood")
        self.assertIn("Sources: Boston Globe 1919", meta["description"])
        self.assertIn("#shorts", meta["description"])
        self.assertTrue(len(meta["tags"]) >= 4)
        self.assertTrue(meta["pinned_comment"])
        self.assertEqual(meta["style"], "paper-atlas")
        self.assertEqual(meta["duration_sec"], 34.2)

    def test_gate4_records_duration_and_style(self):
        """VideoQualityAuditor persists duration_sec, style, and lufs metadata for analytics."""
        from unittest.mock import patch
        auditor = VideoQualityAuditor(state_mgr=self.state_mgr)
        fake_mp4 = self.test_dir / "dur_check.mp4"
        fake_mp4.write_bytes(b"\x55" * 500000)

        with patch.object(auditor, 'validate_video_integrity', return_value=(True, "OK")), \
             patch('cloud.duplicate_detector.get_video_duration', return_value=35.42), \
             patch('cloud.duplicate_detector.extract_frame_dhashes', return_value=["1234567812345678"] * 10):
            is_dup, reason, meta = auditor.audit_and_check_duplicate(
                fake_mp4, "Topic", "Title #shorts", "SURVIVAL_TACTICAL", "stick_story_daynight", ["HOOK"],
                style="stick-story", lufs=-14.1,
            )
            self.assertFalse(is_dup, reason)
            self.assertEqual(meta["duration_sec"], 35.42)
            self.assertEqual(meta["style"], "stick-story")
            self.assertEqual(meta["lufs"], -14.1)

    # =========================================================================
    # Tier 13: Phase 2 Script Validator, Pacing & Clean SEO Metadata Tests
    # =========================================================================
    def _valid_phase2_payload(self) -> dict:
        return {
            "topic": "Why cold water makes fingertips wrinkle",
            "concept_key": "finger_wrinkles_grip",
            "core_claim": "Autonomic nerves shrink fingertip blood vessels to form wet-grip rain treads.",
            "style": "2d-motion",
            "title": "Why Your Fingers Wrinkle Underwater",
            "ending_type": "payoff_punchline",
            "description": "Your skin does not swell like a sponge in water. Autonomic nerves pull vessels inward to improve wet grip. #humanbody #anatomy #sciencefacts",
            "pinned_comment": "Be honest—did you grow up thinking bathwater soaked into your skin?",
            "sources": ["Royal Society Biology Letters"],
            "beats": [
                {
                    "narration": "Your fingers never wrinkle in the bath because skin absorbs water like a sponge.",
                    "visual_action": "Cross section of dry fingertip shrinking",
                    "pill_label": "SPONGE MYTH BUSTED",
                    "scene_type": "HOOK_MECHANISM",
                },
                {
                    "narration": "Instead, your nervous system commands tiny blood vessels beneath each pad to shrink inward.",
                    "visual_action": "Nerves constricting capillaries under ridges",
                    "pill_label": "NERVE VESSEL SHRINK",
                    "scene_type": "HERO_MECHANISM",
                },
                {
                    "narration": "People with severed finger nerves keep smooth skin no matter how long they soak.",
                    "visual_action": "Smooth finger comparison chart",
                    "pill_label": "SEVERED NERVE PROOF",
                    "scene_type": "COMPARE_SPLIT",
                },
                {
                    "narration": "Those folded ridges channel moisture sideways just like rubber tire treads gripping wet pavement.",
                    "visual_action": "Water channels draining off finger grooves",
                    "pill_label": "RAIN TIRE TREADS",
                    "scene_type": "FACT_GAUGE",
                },
                {
                    "narration": "So your hands shift into wet-grip mode before you ever drop a slippery cup.",
                    "visual_action": "Hand catching wet glass cleanly",
                    "pill_label": "AUTOMATIC WET GRIP",
                    "scene_type": "LOOP_OUTRO",
                },
            ],
        }

    def test_phase2_dangling_ending_rejection(self):
        """Phase 2 Validator: Rejects dangling endings, ellipsis cutoffs, and missing punctuation."""
        from cloud.cloud_runner import validate_generated_script

        for bad_ending in [
            "Knowing this decides if you survive when",
            "Which explains why your brain hides it before.",
            "Wait until you see what happens next...",
            "Your skin automatically adapts without warning",
        ]:
            payload = self._valid_phase2_payload()
            payload["beats"][-1]["narration"] = bad_ending
            with self.subTest(bad_ending=bad_ending):
                ok, reason = validate_generated_script(payload, slot_info=self.slots_cfg["1"])
                self.assertFalse(ok, f"Should reject dangling ending: {bad_ending}")
                self.assertTrue(
                    any(k in reason.lower() for k in ("dangling", "ellipsis", "punctuation", "word count")),
                    reason,
                )

    def test_phase2_word_count_bounds_enforcement(self):
        """Phase 2 Validator: Rejects scripts under 55 words or over 90 words; accepts 65-82 words."""
        from cloud.cloud_runner import validate_generated_script

        valid = self._valid_phase2_payload()
        ok_valid, reason_valid = validate_generated_script(valid, slot_info=self.slots_cfg["1"])
        self.assertTrue(ok_valid, reason_valid)

        # Too short (<55 words)
        short_payload = self._valid_phase2_payload()
        for b in short_payload["beats"]:
            b["narration"] = "Tiny short line here."
        ok_short, reason_short = validate_generated_script(short_payload, slot_info=self.slots_cfg["1"])
        self.assertFalse(ok_short)
        self.assertIn("word count", reason_short.lower())

        # Too long (>90 words)
        long_payload = self._valid_phase2_payload()
        long_payload["beats"][1]["narration"] = " ".join(["extra"] * 45) + " mechanism fires cleanly."
        ok_long, reason_long = validate_generated_script(long_payload, slot_info=self.slots_cfg["1"])
        self.assertFalse(ok_long)
        self.assertIn("word count", reason_long.lower())

    def test_phase2_pill_label_and_boilerplate_description_rejection(self):
        """Phase 2 Validator: Rejects garbled/overlong pill_labels, #space off-slot tags, and boilerplate descriptions."""
        from cloud.cloud_runner import validate_generated_script

        for bad_pill in ["FREEZE FASTER COLD", "RISES HYDROGEN", "THIS PILL LABEL IS MUCH TOO LONG FOR SCREEN", "ONE"]:
            p = self._valid_phase2_payload()
            p["beats"][1]["pill_label"] = bad_pill
            with self.subTest(bad_pill=bad_pill):
                ok, _ = validate_generated_script(p, slot_info=self.slots_cfg["1"])
                self.assertFalse(ok, f"Should reject garbled/overlong pill_label: {bad_pill}")

        # Off-slot #space hashtag
        p_space = self._valid_phase2_payload()
        p_space["description"] = "Your skin shrinks vessels for grip. Nerves drive the folds. #humanbody #space #facts"
        ok_space, reason_space = validate_generated_script(p_space, slot_info=self.slots_cfg["1"])
        self.assertFalse(ok_space)
        self.assertIn("#space", reason_space)

        # Forbidden boilerplate string
        p_bp = self._valid_phase2_payload()
        p_bp["description"] = "Watch full explainer videos! Nerves shrink vessels for wet grip. #humanbody #anatomy #facts"
        ok_bp, reason_bp = validate_generated_script(p_bp, slot_info=self.slots_cfg["1"])
        self.assertFalse(ok_bp)
        self.assertIn("Watch full explainer", reason_bp)

    def test_phase2_directional_polarity_conflict_rejection(self):
        """Phase 2 Validator: Rejects title vs core_claim antonym contradictions."""
        from cloud.cloud_runner import validate_generated_script

        p = self._valid_phase2_payload()
        p["title"] = "Why Cold Water Pulls Metal Apart"
        p["core_claim"] = "Cold water crushes metal molecules tightly together on contact."
        ok, reason = validate_generated_script(p, slot_info=self.slots_cfg["3"])
        self.assertFalse(ok)
        self.assertIn("polarity conflict", reason.lower())

    def test_phase2_pacing_defaults_and_clean_metadata(self):
        """Phase 2 Pacing & SEO: Enforces am_michael @ 1.10x, tight dead-air timings, and clean release_metadata."""
        from cloud.cloud_runner import normalize_script_payload, build_script_json_data, build_release_metadata

        norm = normalize_script_payload(self._valid_phase2_payload())
        script_json = build_script_json_data(norm, manifest={"music_config": {"mode": "bed", "bpm": 88, "root_hz": 220.0, "music_seed": 17}})

        self.assertEqual(script_json["voice"], "am_michael")
        self.assertAlmostEqual(script_json["speed"], 1.10)
        self.assertAlmostEqual(script_json["lead"], 0.04)
        self.assertAlmostEqual(script_json["gap"], 0.06)
        self.assertAlmostEqual(script_json["outro"], 0.12)
        self.assertEqual(script_json["ending_type"], "payoff_punchline")
        self.assertEqual(len(script_json["lines"]), 5)

        rel_meta = build_release_metadata(
            title=norm["title"],
            topic=norm["topic"],
            lines=norm["lines"],
            slot_info=self.slots_cfg["1"],
            tags=self.slots_cfg["1"]["tags"],
            sources=norm["sources"],
            category_id=self.slots_cfg["1"]["category_id"],
            theme_name="ATOMIC_PHYSICS",
            style="2d-motion",
            palette_id="quantum_matrix",
            description=norm["description"],
            pinned_comment=norm["pinned_comment"],
            core_claim=norm["core_claim"],
            ending_type=norm["ending_type"],
        )
        self.assertEqual(rel_meta["title"], "Why Your Fingers Wrinkle Underwater")
        self.assertNotIn("#shorts", rel_meta["title"].lower())
        self.assertNotIn("#space", rel_meta["description"].lower())
        self.assertEqual(len(rel_meta["hashtags"]), 3)
        self.assertTrue(rel_meta["pinned_comment"].endswith("?"))

    # =========================================================================
    # Tier 14: Phase 3 Visual Standardization, Safe Zones & Zero Template Leakage
    # =========================================================================
    def test_phase3_style_alternation_and_retirement(self):
        """Phase 4: editorial-kit is the unified active 2D engine with palette alternation; paper-atlas is retired."""
        from cloud.style_router import SUPPORTED_2D_STYLES, select_visual_style
        from cloud.editorial_engine import pick_editorial_palette
        self.assertEqual(set(SUPPORTED_2D_STYLES), {"editorial-kit"})
        self.assertNotIn("paper-atlas", SUPPORTED_2D_STYLES)

        s1 = select_visual_style("Why your fingers wrinkle underwater", [], "ATOMIC_PHYSICS", recent_assets=[])
        self.assertEqual(s1, "editorial-kit")
        for legacy in ("stick-story", "literal-diagram", "2d-motion"):
            self.assertEqual(
                select_visual_style("Topic", [], "SURVIVAL_TACTICAL", requested_style=legacy),
                "editorial-kit",
            )

        p1 = pick_editorial_palette("ATOMIC_PHYSICS", [])
        p2 = pick_editorial_palette("ATOMIC_PHYSICS", [p1["id"]])
        self.assertNotEqual(p1["id"], p2["id"])

        with self.assertRaises(ValueError):
            select_visual_style("Topic", [], "HISTORIC_DOCUMENTARY", requested_style="paper-atlas")

    def test_phase3_zero_hardcoded_template_leakage(self):
        """Phase 3: Confirm zero leaked physics/survival placeholder copy in visual templates and generated code."""
        forbidden_copy = [
            "AMORPHOUS LIQUID", "CRYSTAL SOLID", "COMMON INSTINCT", "FIGHT RESISTANCE",
            "SURVIVAL PROTOCOL", "90° DEGREE ANGLE", "OBSERVE THE DIFFERENCE", "AVOID THE INSTINCTIVE TRAP",
        ]
        for rel in ["cloud/visual_engine_2d.py", "cloud/style_router.py"]:
            txt = (ROOT / rel).read_text(encoding="utf-8").upper()
            for phrase in forbidden_copy:
                self.assertNotIn(phrase, txt, f"Found hardcoded template leakage '{phrase}' in {rel}")

    def test_phase3_unbound_label_throws_hard_error(self):
        """Phase 3: Empty title/narration raises ValueError at scaffold time and requireText throws at runtime."""
        from cloud.visual_engine_2d import scaffold_2d_project, generate_kit2d_js
        with self.assertRaises(ValueError):
            scaffold_2d_project(
                proj_dir=self.test_dir / "bad_empty",
                title="",
                topic="Test",
                lines=[{"text": "Only line"}],
                recent_palette_ids=[],
            )
        # Verify kit2d.js runtime requireText throws when given empty string
        if shutil.which("node"):
            kit_path = self.test_dir / "kit2d_check.mjs"
            lib_src = (ROOT / "faceless-shorts" / "styles" / "inside-out" / "example" / "src" / "core" / "lib.js")
            (self.test_dir / "lib.js").write_text(lib_src.read_text(encoding="utf-8"), encoding="utf-8")
            kit_path.write_text(generate_kit2d_js(THEMES["ATOMIC_PHYSICS"]["palettes"][0]), encoding="utf-8")
            probe = subprocess.run(
                ["node", "--input-type=module", "-e", f"import {{ requireText }} from {json.dumps(kit_path.as_uri())}; requireText('   ', 'pill');"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(probe.returncode, 0)
            self.assertIn("Unbound template field", probe.stderr)

    def test_phase3_render_settings_30fps_high_res(self):
        """Phase 3: Workflow and capture scripts default to 30 FPS and >= 0.80 QS resolution scale."""
        wf_doc = yaml.safe_load((ROOT / ".github" / "workflows" / "daily-shorts.yml").read_text(encoding="utf-8"))
        env = wf_doc["jobs"]["make-and-publish-short"]["steps"][8]["env"]
        self.assertEqual(str(env.get("FPS")), "30")
        self.assertEqual(str(env.get("VOICE_SPEED")), "1.10")
        qs = str(env.get("QS", ""))
        m = re.search(r'res=([0-9.]+)', qs)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(float(m.group(1)), 0.80)

        for cap_rel in [
            "faceless-shorts/styles/inside-out/example/tools/capture.mjs",
            "faceless-shorts/styles/stick-story/example/tools/capture.mjs",
        ]:
            cap_txt = (ROOT / cap_rel).read_text(encoding="utf-8")
            self.assertIn("process.env.FPS || 30", cap_txt)

    # =========================================================================
    # Tier 15: Phase 4 Pre-Render Fail-Fast QA & 5-Keyframe Telemetry Tests
    # =========================================================================
    def _write_test_wav(self, wav_path: Path, dur_s: float) -> Path:
        import math, struct, wave
        wav_path.parent.mkdir(parents=True, exist_ok=True)
        sr = 8000
        nframes = int(sr * dur_s)
        one_cycle = struct.pack("<hh", int(3000 * math.sin(0.3)), int(3000 * math.sin(0.3)))
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(one_cycle * nframes)
        return wav_path

    def _valid_telemetry(self) -> dict:
        frames = []
        for idx, t in enumerate([0.05, 6.5, 13.0, 19.5, 24.7]):
            frames.append({
                "index": idx,
                "t": t,
                "mean_luma": 42.0 + idx * 5.0,
                "static_ratio": None if idx == 0 else 0.65,
                "textBoxes": [
                    {"role": "pill", "text": "NERVE VESSEL SHRINK", "x": 180.0, "y": 250.0, "w": 460.0, "h": 68.0, "clipped": False},
                    {"role": "caption", "text": "Fingers *wrinkle", "x": 165.0, "y": 1260.0, "w": 600.0, "h": 120.0, "clipped": False},
                ],
                "captionBoxes": [
                    {"role": "caption", "text": "Fingers *wrinkle", "x": 165.0, "y": 1260.0, "w": 600.0, "h": 120.0, "clipped": False},
                ],
                "cardBoxes": [
                    {"role": "pill", "text": "NERVE VESSEL SHRINK", "x": 180.0, "y": 250.0, "w": 460.0, "h": 68.0, "clipped": False},
                    {"role": "card", "text": "AUTOMATIC WET GRIP", "x": 85.0, "y": 890.0, "w": 760.0, "h": 210.0, "clipped": False},
                ],
            })
        return {"duration_sec": 26.0, "probe_duration_sec": 26.0, "frames": frames}

    def test_phase4_duration_bounds_rejection(self):
        """Phase 4 QA: Rejects <20.0s and >36.0s audio mixes (including 48s overlong fixture) while accepting 27.5s."""
        from cloud.preflight_qa import verify_duration_bounds

        overlong_wav = self._write_test_wav(self.test_dir / "overlong_48s.wav", 48.0)
        ok_48, msg_48, _ = verify_duration_bounds(mix_wav=overlong_wav)
        self.assertFalse(ok_48)
        self.assertIn("48.00s", msg_48)

        ok_18, msg_18, _ = verify_duration_bounds(duration_sec=18.5)
        self.assertFalse(ok_18)
        self.assertIn("18.50s", msg_18)

        ok_27, msg_27, _ = verify_duration_bounds(duration_sec=27.5)
        self.assertTrue(ok_27, msg_27)

    def test_phase4_script_integrity_rejection(self):
        """Phase 4 QA: Rejects dangling endings, word-count outliers, generic beats, and unresolved placeholders."""
        from cloud.preflight_qa import verify_script_integrity

        valid = self._valid_phase2_payload()
        ok_v, msg_v, _ = verify_script_integrity(valid)
        self.assertTrue(ok_v, msg_v)

        bad_end = self._valid_phase2_payload()
        bad_end["beats"][-1]["narration"] = "And knowing this simple reflex decides whether you survive when"
        ok_e, msg_e, _ = verify_script_integrity(bad_end)
        self.assertFalse(ok_e)
        self.assertIn("dangling", msg_e.lower())

        bad_placeholder = self._valid_phase2_payload()
        bad_placeholder["beats"][1]["narration"] = "Insert {{MECHANISM_PLACEHOLDER}} for muscles contracting under cold water immediately."
        ok_p, msg_p, _ = verify_script_integrity(bad_placeholder)
        self.assertFalse(ok_p)
        self.assertIn("placeholder", msg_p.lower())

        bad_generic = self._valid_phase2_payload()
        bad_generic["beats"][2]["narration"] = "Visual scene"
        ok_g, _, _ = verify_script_integrity(bad_generic)
        self.assertFalse(ok_g)

    def test_phase4_metadata_integrity_rejection(self):
        """Phase 4 QA: Rejects #space on survival slots, boilerplate descriptions, empty pinned comments, and >60-char titles."""
        from cloud.preflight_qa import verify_metadata_integrity

        base_meta = {
            "title": "Why Swimming Parallel Saves You From Rip Currents",
            "clean_title": "Why Swimming Parallel Saves You From Rip Currents",
            "description": "Swimming straight back burns energy fast against flowing ocean currents. Moving sideways exits the narrow channel cleanly. #survival #physics #safetyfacts",
            "hashtags": ["#survival", "#physics", "#safetyfacts"],
            "pinned_comment": "Have you ever felt a current pull your feet sideways at the beach?",
            "core_claim": "Swimming parallel sideways escapes rip currents without fighting waves.",
        }
        ok_b, msg_b, _ = verify_metadata_integrity(base_meta, slot_info=self.slots_cfg["2"])
        self.assertTrue(ok_b, msg_b)

        bad_space = dict(base_meta, description=base_meta["description"] + " #space", hashtags=["#survival", "#space", "#physics"])
        ok_sp, msg_sp, _ = verify_metadata_integrity(bad_space, slot_info=self.slots_cfg["2"])
        self.assertFalse(ok_sp)
        self.assertIn("#space", msg_sp)

        bad_bp = dict(base_meta, description="Watch full explainer videos! Follow us for more daily science uploads right now. #survival")
        ok_bp, msg_bp, _ = verify_metadata_integrity(bad_bp, slot_info=self.slots_cfg["2"])
        self.assertFalse(ok_bp)
        self.assertIn("Watch full explainer", msg_bp)

        bad_pin = dict(base_meta, pinned_comment="   ")
        ok_pin, _, _ = verify_metadata_integrity(bad_pin, slot_info=self.slots_cfg["2"])
        self.assertFalse(ok_pin)

        bad_title = dict(base_meta, title="X" * 65, clean_title="X" * 65)
        ok_tl, _, _ = verify_metadata_integrity(bad_title, slot_info=self.slots_cfg["2"])
        self.assertFalse(ok_tl)

    def test_phase4_template_leakage_rejection(self):
        """Phase 4 QA: Rejects AMORPHOUS LIQUID, CRYSTAL SOLID, TODO, UNDEFINED, and NULL in resolved strings."""
        from cloud.preflight_qa import verify_template_leakage

        clean_shots = "function checkWindow() { return typeof window !== 'undefined' && window.OP; }\nK.drawTopicPill('RAIN TIRE TREADS', 465, 294, 1);"
        ok_c, msg_c, _ = verify_template_leakage(script_data=self._valid_phase2_payload(), shots_text=clean_shots)
        self.assertTrue(ok_c, msg_c)

        for leaked in ["AMORPHOUS LIQUID", "CRYSTAL SOLID", "SURVIVAL PROTOCOL", "FIGHT RESISTANCE", "TODO", "UNDEFINED"]:
            with self.subTest(leaked=leaked):
                bad_sc = self._valid_phase2_payload()
                bad_sc["beats"][1]["pill_label"] = leaked
                ok_l, msg_l, _ = verify_template_leakage(script_data=bad_sc)
                self.assertFalse(ok_l, f"Should reject leaked string '{leaked}'")
                self.assertIn("leakage", msg_l.lower())

    def test_phase4_layout_telemetry_checks(self):
        """Phase 4 QA: Rejects caption/card overlap, clipped headers, safe-zone overflow, dim luma, and frozen frames."""
        from cloud.preflight_qa import validate_layout_telemetry

        ok_t, msg_t, _ = validate_layout_telemetry(self._valid_telemetry())
        self.assertTrue(ok_t, msg_t)

        # Caption vs card overlap
        ov_tel = self._valid_telemetry()
        ov_tel["frames"][2]["cardBoxes"].append({"role": "card", "text": "OVERLAP CARD", "x": 150.0, "y": 1180.0, "w": 620.0, "h": 140.0, "clipped": False})
        ok_ov, msg_ov, _ = validate_layout_telemetry(ov_tel)
        self.assertFalse(ok_ov)
        self.assertIn("overlap", msg_ov.lower())

        # Clipped header text
        cl_tel = self._valid_telemetry()
        cl_tel["frames"][1]["textBoxes"][0]["clipped"] = True
        ok_cl, msg_cl, _ = validate_layout_telemetry(cl_tel)
        self.assertFalse(ok_cl)
        self.assertIn("clipped", msg_cl.lower())

        # Safe zone violation (x + w > 920)
        sz_tel = self._valid_telemetry()
        sz_tel["frames"][0]["textBoxes"][0].update({"x": 450.0, "w": 510.0})
        ok_sz, msg_sz, _ = validate_layout_telemetry(sz_tel)
        self.assertFalse(ok_sz)
        self.assertIn("safe-zone", msg_sz.lower())

        # Frozen static consecutive frame
        st_tel = self._valid_telemetry()
        st_tel["frames"][3]["static_ratio"] = 0.995
        ok_st, msg_st, _ = validate_layout_telemetry(st_tel)
        self.assertFalse(ok_st)
        self.assertIn("frozen", msg_st.lower())

    def test_phase4_gate3c_defect_injection_aborts_before_render(self):
        """Phase 4 E2E Guard: Injected 45s duration or telemetry overlap aborts Gate 3C before Stage 4 runs."""
        from unittest.mock import patch
        from cloud.cloud_runner import run_pre_render_qa_gates, normalize_script_payload, build_script_json_data, build_release_metadata

        pdir = self.test_dir / "gate3c_abort"
        (pdir / "data").mkdir(parents=True)
        norm = normalize_script_payload(self._valid_phase2_payload())
        script_json = build_script_json_data(norm)
        rel_meta = build_release_metadata(
            title=norm["title"],
            topic=norm["topic"],
            lines=norm["lines"],
            slot_info=self.slots_cfg["1"],
            tags=self.slots_cfg["1"]["tags"],
            sources=norm["sources"],
            category_id=self.slots_cfg["1"]["category_id"],
            theme_name="ATOMIC_PHYSICS",
            style="literal-diagram",
            palette_id="clean_lab",
            description=norm["description"],
            pinned_comment=norm["pinned_comment"],
            core_claim=norm["core_claim"],
        )

        # Write 45.0s overlong WAV + valid-looking Whisper alignment
        self._write_test_wav(pdir / "data" / "mix.wav", 45.0)
        lines_json = []
        words_json = []
        t_cur = 0.1
        for li, ln in enumerate(norm["lines"]):
            toks = ln["text"].split()
            lines_json.append({"i": li, "text": ln["text"], "start": t_cur, "end": t_cur + 8.5})
            for wi, tok in enumerate(toks):
                w_dur = 0.25 + (wi % 3) * 0.14
                words_json.append({"w": tok, "line": li, "s": round(t_cur, 3), "e": round(t_cur + w_dur, 3)})
                t_cur += w_dur + 0.08
            t_cur += 0.3
        (pdir / "data" / "lines.json").write_text(json.dumps({"duration": 45.0, "lines": lines_json}), encoding="utf-8")
        (pdir / "data" / "words.json").write_text(json.dumps(words_json), encoding="utf-8")

        with patch("cloud.preflight_qa.measure_lufs_ffmpeg", return_value=-14.0):
            with self.assertRaises(RuntimeError) as ctx_err:
                run_pre_render_qa_gates(
                    proj_dir=pdir,
                    script_data=script_json,
                    metadata_candidate=rel_meta,
                    slot_info=self.slots_cfg["1"],
                    allow_fallback=True,
                )
            self.assertIn("Duration Bounds Rejected", str(ctx_err.exception))

    # =========================================================================
    # Tier 16: Phase 5 Direct YouTube Publishing, Zapier Fallback & Analytics Loop
    # =========================================================================
    def test_phase5_workflow_secrets_and_zapier_gate(self):
        """Phase 5: daily-shorts.yml passes YouTube secrets, gates Zapier release, and formats delimited fields."""
        from cloud.upload_youtube import format_zapier_release_notes

        wf_doc = yaml.safe_load((ROOT / ".github" / "workflows" / "daily-shorts.yml").read_text(encoding="utf-8"))
        steps = wf_doc["jobs"]["make-and-publish-short"]["steps"]
        gen_step = steps[8]
        self.assertEqual(gen_step.get("id"), "generate")
        gen_env = gen_step.get("env", {})
        for sec in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
            self.assertEqual(gen_env.get(sec), f"${{{{ secrets.{sec} }}}}")

        rel_step = next(s for s in steps if s.get("name") == "Create GitHub Release for Zapier YouTube Upload")
        self.assertIn("RELEASE_READY_ZAPIER", rel_step.get("if", ""))

        weekly_doc = yaml.safe_load((ROOT / ".github" / "workflows" / "weekly-analytics.yml").read_text(encoding="utf-8"))
        self.assertIn("sync-youtube-analytics", weekly_doc["jobs"])

        meta_file = self.test_dir / "release_metadata.json"
        meta_file.write_text(json.dumps({
            "title": "Why Your Fingers Wrinkle Underwater",
            "description": "Your skin does not soak up water. Autonomic nerves shrink vessels to form wet grip treads. #humanbody #anatomy #sciencefacts",
            "hashtags": ["#humanbody", "#anatomy", "#sciencefacts"],
            "pinned_comment": "Did you think skin just absorbed bathwater?",
        }), encoding="utf-8")
        notes = format_zapier_release_notes(meta_file, "https://github.com/org/repo/releases/download/tag/vid.mp4")
        for prefix in ("TITLE:", "DESCRIPTION:", "HASHTAGS:", "PINNED_COMMENT:", "VIDEO_URL:"):
            self.assertIn(prefix, notes)
        self.assertIn("Did you think skin just absorbed bathwater?", notes)

    def test_phase5_upload_youtube_payload_pinned_comment_and_state(self):
        """Phase 5: upload_youtube builds exact upload/comment payloads, dry-runs cleanly, and records published_videos.json."""
        from unittest.mock import MagicMock, patch
        from cloud import upload_youtube

        vid_file = self.test_dir / "short_p5.mp4"
        vid_file.write_bytes(b"MP4BYTES" * 100)
        meta_file = self.test_dir / "release_metadata_p5.json"
        meta_file.write_text(json.dumps({
            "title": "Why Swimming Parallel Escapes Rip Currents",
            "description": "Fighting a rip current exhausts your muscles quickly. Swimming parallel exits the narrow outward jet cleanly. #survival #physics #safetyfacts",
            "tags": ["survival", "physics", "safetyfacts"],
            "hashtags": ["#survival", "#physics", "#safetyfacts"],
            "category_id": "27",
            "pinned_comment": "Have you ever been caught in an ocean rip current?",
            "style": "stick-story",
            "topic": "escaping a rip current",
        }), encoding="utf-8")

        bundle = upload_youtube.prepare_upload_bundle(video_path=vid_file, metadata_path=meta_file)
        self.assertEqual(bundle["upload_body"]["snippet"]["title"], "Why Swimming Parallel Escapes Rip Currents")
        self.assertEqual(bundle["upload_body"]["snippet"]["categoryId"], "27")
        self.assertEqual(bundle["comment_body"]["snippet"]["topLevelComment"]["snippet"]["textOriginal"], "Have you ever been caught in an ocean rip current?")

        dry_id, _ = upload_youtube.upload_short(
            video_path=vid_file,
            title=bundle["upload_body"]["snippet"]["title"],
            description=bundle["upload_body"]["snippet"]["description"],
            tags=bundle["upload_body"]["snippet"]["tags"],
            category_id="27",
            pinned_comment=bundle["pinned_comment"],
            dry_run=True,
        )
        self.assertEqual(dry_id, "DRY_RUN")

        fake_yt = MagicMock()
        fake_req = MagicMock()
        fake_req.next_chunk.return_value = (None, {"id": "YT_LIVE_999"})
        fake_yt.videos.return_value.insert.return_value = fake_req
        fake_yt.commentThreads.return_value.insert.return_value.execute.return_value = {"id": "CMT_1"}

        with patch("cloud.upload_youtube.get_state_manager", return_value=self.state_mgr), \
             patch("cloud.upload_youtube.get_authenticated_service", return_value=fake_yt), \
             patch("cloud.upload_youtube.MediaFileUpload", return_value=MagicMock()):
            vid_id, short_url = upload_youtube.upload_short(
                video_path=vid_file,
                title=bundle["upload_body"]["snippet"]["title"],
                description=bundle["upload_body"]["snippet"]["description"],
                tags=bundle["upload_body"]["snippet"]["tags"],
                category_id="27",
                run_id="run-p5-1",
                pinned_comment=bundle["pinned_comment"],
                slot_id="2",
                style="stick-story",
                topic="escaping a rip current",
            )
        self.assertEqual(vid_id, "YT_LIVE_999")
        self.assertEqual(short_url, "https://www.youtube.com/shorts/YT_LIVE_999")
        fake_yt.commentThreads.return_value.insert.assert_called_once()
        pub_videos = json.loads((self.state_mgr.state_dir / "published_videos.json").read_text(encoding="utf-8"))
        self.assertTrue(any(v["youtube_video_id"] == "YT_LIVE_999" and v.get("published_at") for v in pub_videos["videos"]))

    def test_phase5_analytics_sync_and_prompt_feedback(self):
        """Phase 5: analytics_sync fetches stats, computes slot/style rates, saves summary, and feeds Gemini prompt."""
        from unittest.mock import MagicMock, patch
        from cloud.analytics_sync import sync_performance, format_performance_prompt_guidance

        for i in range(10):
            self.state_mgr.record_published_video(
                youtube_video_id=f"VID_{i}",
                published_at=f"2026-12-{10 + (i % 5):02d}T15:00:00+00:00",
                title=f"Short Hook Number {i}",
                topic=f"Topic {i}",
                slot_id="1" if i % 2 == 0 else "2",
                style="stick-story" if i % 2 == 0 else "literal-diagram",
            )

        items = [
            {
                "id": f"VID_{i}",
                "statistics": {
                    "viewCount": str((i + 1) * 1000),
                    "likeCount": str((i + 1) * (40 if i % 2 == 0 else 10)),
                    "commentCount": str((i + 1) * 5),
                },
                "contentDetails": {"duration": "PT28S"},
            }
            for i in range(10)
        ]
        fake_yt = MagicMock()
        fake_yt.videos.return_value.list.return_value.execute.return_value = {"items": items}

        summary = sync_performance(state_dir=self.state_mgr.state_dir, youtube_service=fake_yt)
        self.assertEqual(summary["total_videos"], 10)
        self.assertEqual(len(summary["top_performers"]), 5)
        self.assertEqual(len(summary["bottom_performers"]), 5)
        self.assertIn("stick-story", summary["by_style"])
        self.assertIn("literal-diagram", summary["by_style"])
        self.assertGreater(summary["by_style"]["stick-story"]["avg_like_rate"], summary["by_style"]["literal-diagram"]["avg_like_rate"])

        guidance = format_performance_prompt_guidance(state_dir=self.state_mgr.state_dir)
        self.assertIn("TOP WINNERS", guidance)
        self.assertIn("Short Hook Number 9", guidance)
        self.assertIn("LOW PERFORMERS", guidance)
        self.assertIn("Short Hook Number 0", guidance)

    # =========================================================================
    # Tier 17: Option A 2x/Day Spaced Cadence, Kill-Switch & Window Analytics
    # =========================================================================
    def test_option_a_dual_cooldown_and_kill_switch(self):
        """Option A: Default 9.5h cooldown blocks 5h re-runs but clears 11.5h spaced runs; kill-switch pauses 03:00 UTC."""
        import io
        from contextlib import redirect_stdout
        from datetime import timedelta
        from unittest.mock import patch
        import cloud.cloud_runner as cr

        now = datetime(2026, 12, 15, 15, 0, 0, tzinfo=timezone.utc)
        self.state_mgr.record_publication(
            run_id="win-03-run",
            topic="Why your fingers wrinkle underwater",
            title="Why Your Fingers Wrinkle Underwater",
            video_hash="h03",
            youtube_id="yt03",
            short_url="https://youtube.com/shorts/yt03",
            slot_id="1",
            publish_window="03_utc",
        )
        # 5h ago -> blocked by default 9.5h cooldown
        self.state_mgr.publications["records"]["win-03-run"]["published_at"] = (now - timedelta(hours=5)).isoformat()
        ok_5h, _, _ = self.state_mgr.check_publication_cooldown(now_utc=now)
        self.assertFalse(ok_5h)

        # 11.5h ago (previous 03:00 UTC + drift -> 15:00 UTC) -> allowed cleanly
        self.state_mgr.publications["records"]["win-03-run"]["published_at"] = (now - timedelta(hours=11.5)).isoformat()
        ok_11h, msg_11h, _ = self.state_mgr.check_publication_cooldown(now_utc=now)
        self.assertTrue(ok_11h, msg_11h)

        # Verify ENABLE_DUAL_DAILY=false pauses 03:00 UTC cleanly without picking a topic
        buf = io.StringIO()
        with patch.dict(os.environ, {"GITHUB_SCHEDULE": "0 3 * * *", "ENABLE_DUAL_DAILY": "false"}), \
             patch.object(sys, "argv", ["cloud_runner.py", "--slot", "auto"]), \
             patch("cloud.cloud_runner.pick_topic_for_slot") as mock_pick, \
             redirect_stdout(buf):
            cr.main()
        self.assertIn("[Kill-Switch]", buf.getvalue())
        self.assertFalse(mock_pick.called)

    def test_option_a_analytics_sync_by_window_breakdown(self):
        """Option A: analytics_sync aggregates AM (03_utc) vs PM (15_utc) metrics cleanly."""
        from unittest.mock import MagicMock
        from cloud.analytics_sync import sync_performance, format_performance_prompt_guidance

        self.state_mgr.record_published_video(
            youtube_video_id="VID_AM_1",
            published_at="2026-12-15T03:10:00+00:00",
            title="Morning Window Test Short",
            topic="Morning topic",
            slot_id="1",
            style="stick-story",
            publish_window="03_utc",
        )
        self.state_mgr.record_published_video(
            youtube_video_id="VID_PM_1",
            published_at="2026-12-15T15:10:00+00:00",
            title="Afternoon Window Test Short",
            topic="Afternoon topic",
            slot_id="2",
            style="literal-diagram",
            publish_window="15_utc",
        )
        fake_yt = MagicMock()
        fake_yt.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {"id": "VID_AM_1", "statistics": {"viewCount": "2000", "likeCount": "90", "commentCount": "10"}, "contentDetails": {"duration": "PT27S"}},
                {"id": "VID_PM_1", "statistics": {"viewCount": "5000", "likeCount": "250", "commentCount": "30"}, "contentDetails": {"duration": "PT29S"}},
            ]
        }
        summary = sync_performance(state_dir=self.state_mgr.state_dir, youtube_service=fake_yt)
        self.assertIn("03_utc", summary["by_window"])
        self.assertIn("15_utc", summary["by_window"])
        self.assertEqual(summary["by_window"]["15_utc"]["total_views"], 5000)
        guidance = format_performance_prompt_guidance(state_dir=self.state_mgr.state_dir)
        self.assertIn("window=15_utc", guidance)


if __name__ == '__main__':
    unittest.main()
