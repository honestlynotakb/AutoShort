"""Unit tests for cloud.cloud_runner."""
import io
import json
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from cloud import cloud_runner
from cloud.state_manager import StateManager
from cloud.topic_guard import TopicGuard


class _DummyHTTPResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestCloudRunnerUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="unit_runner_"))
        self.state = StateManager(state_dir=self.tmp / "state", published_file=self.tmp / "_pub.md")
        self.slots_cfg = cloud_runner.load_slots_config()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_slugify_and_sanitize_text_for_tts(self):
        self.assertEqual(cloud_runner.slugify("Hello, World! #shorts"), "hello-world-shorts")
        cleaned = cloud_runner.sanitize_text_for_tts("“Smart” — dash 🚀 100%")
        self.assertNotIn("🚀", cleaned)
        self.assertIn('"Smart"', cleaned)
        self.assertIn("-", cleaned)

    def test_generate_with_gemini_valid_and_retries_429(self):
        valid_payload = {
            "topic": "Magnetar Starquakes",
            "concept_key": "magnetar_crust_starquake",
            "core_claim": "A magnetar crust fracture releases a massive burst of gamma rays.",
            "style": "2d-motion",
            "title": "Starquakes Bend Space",
            "ending_type": "payoff_punchline",
            "description": "A magnetar crust cracks in milliseconds and releases extreme energy. #science #physics #facts",
            "pinned_comment": "Would you want to witness a starquake from a safe distance?",
            "lines": [
                {"text": "A magnetar is a dead star wrapped in the strongest magnetic field anywhere in the known universe."},
                {"text": "That extreme magnetic field twists its solid iron crust until the outer surface violently snaps apart."},
                {"text": "In a tenth of a second, one starquake releases more energy than our sun emits in decades."},
                {"text": "The resulting gamma-ray blast can rattle Earth's upper atmosphere from fifty thousand light-years away."},
            ],
        }
        good_resp = _DummyHTTPResponse({"candidates": [{"content": {"parts": [{"text": json.dumps(valid_payload)}]}}]})
        err_429 = urllib.error.HTTPError("https://api.example.com", 429, "Too Many Requests", {}, io.BytesIO(b"rate limit"))

        with patch("urllib.request.urlopen", side_effect=[err_429, good_resp]):
            with patch("time.sleep"):
                res = cloud_runner.generate_with_gemini("fake-key", set(), self.slots_cfg["1"], state_mgr=self.state)
        self.assertEqual(res["topic"], "Magnetar Starquakes")

    def test_generate_with_gemini_raises_when_all_endpoints_fail(self):
        bad_resp = _DummyHTTPResponse({"candidates": [{"content": {"parts": [{"text": "not json at all"}]}}]})
        with patch.dict("os.environ", {"GEMINI_MODELS": "gemini-test"}):
            with patch("urllib.request.urlopen", return_value=bad_resp):
                with self.assertRaises(ValueError):
                    cloud_runner.generate_with_gemini("fake-key", set(), self.slots_cfg["1"], state_mgr=self.state)

    def test_pick_topic_for_slot_uses_gemini_then_fails_over_to_curriculum(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"}):
            with patch("cloud.cloud_runner.research_unique_topic_ideas", side_effect=ValueError("research down")):
                with patch("cloud.cloud_runner.generate_with_gemini", side_effect=ValueError("down")):
                    with patch("time.sleep"):
                        item = cloud_runner.pick_topic_for_slot(
                            self.slots_cfg["1"], set(), slot_id="1", run_id="r-test", state_mgr=self.state
                        )
        self.assertIn("topic", item)
        self.assertIn("_script_meta", item)

    def test_research_unique_topic_ideas_filters_duplicates_and_returns_first_unique(self):
        self.state.confirm_topic_published(
            "Why knuckles pop when you crack them",
            "Knuckle Pop Myth",
            "https://youtu.be/test",
            "1",
            "seed-1",
            concept_key="knuckle_cavitation",
            core_phenomenon="Gas bubbles collapse inside joint synovial fluid.",
        )
        guard = TopicGuard(self.state)
        ideas_payload = {
            "ideas": [
                {
                    "topic": "Why cracking your knuckles makes a loud pop",
                    "title": "Why Knuckles Pop",
                    "concept_key": "knuckle_cavitation",
                    "core_phenomenon": "Gas bubbles collapse inside joint synovial fluid.",
                },
                {
                    "topic": "Missing metadata candidate",
                    "title": "No Concept Key",
                    "concept_key": "",
                    "core_phenomenon": "",
                },
                {
                    "topic": "Why your ears pop on an airplane",
                    "title": "Why Ears Pop In Flight",
                    "concept_key": "eustachian_pressure_equalize",
                    "core_phenomenon": "The Eustachian tube opens to equalize middle-ear pressure with cabin air.",
                },
                {
                    "topic": "Why onions make your eyes water",
                    "title": "Why Onions Make You Cry",
                    "concept_key": "onion_syn_propanethial",
                    "core_phenomenon": "Volatile sulfur compounds react with tear film to form mild sulfuric acid.",
                },
            ]
        }
        resp = _DummyHTTPResponse({"candidates": [{"content": {"parts": [{"text": json.dumps(ideas_payload)}]}}]})
        with patch("urllib.request.urlopen", return_value=resp):
            approved, rejected = cloud_runner.research_unique_topic_ideas(
                api_key="fake-key",
                published_topics=set(),
                slot_info=self.slots_cfg["1"],
                topic_guard=guard,
                state_mgr=self.state,
            )
        self.assertIsNotNone(approved)
        self.assertEqual(approved["topic"], "Why your ears pop on an airplane")
        self.assertEqual(approved["concept_key"], "eustachian_pressure_equalize")
        self.assertEqual(len(rejected), 2)
        self.assertEqual(rejected[0][0], "Why cracking your knuckles makes a loud pop")
        self.assertEqual(rejected[1][0], "Missing metadata candidate")

    def test_pick_topic_for_slot_retries_beyond_three_similarity_rejections_and_reserves(self):
        self.state.confirm_topic_published(
            "Why knuckles pop when you crack them",
            "Knuckle Pop Myth",
            "https://youtu.be/test",
            "1",
            "seed-1",
            concept_key="knuckle_cavitation",
            core_phenomenon="Gas bubbles collapse inside joint synovial fluid.",
        )

        dup_script = {
            "topic": "Why cracking your knuckles makes a loud pop",
            "concept_key": "knuckle_cavitation",
            "core_claim": "Gas bubbles collapse inside joint synovial fluid to create a pop.",
            "style": "2d-motion",
            "title": "Why Knuckles Pop",
            "ending_type": "payoff_punchline",
            "description": "Cracking knuckles collapses gas bubbles in joint fluid without causing arthritis. #anatomy #body #science",
            "pinned_comment": "How often do you crack your knuckles?",
            "beats": [
                {"narration": "Cracking your knuckles does not actually grind your bones together or cause arthritis at all.", "caps": "Does *not grind", "visual_action": "Joint xray", "pill_label": "NOT BONE GRINDING"},
                {"narration": "Instead, pulling the joint apart suddenly drops pressure inside the slippery synovial fluid capsule.", "caps": "Drops *pressure", "visual_action": "Capsule stretch", "pill_label": "PRESSURE DROP"},
                {"narration": "Dissolved nitrogen gas rushes out of solution to form a microscopic bubble that snaps loudly.", "caps": "Microscopic *bubble", "visual_action": "Bubble snap", "pill_label": "GAS BUBBLE POP"},
                {"narration": "Your joint fluid needs about twenty full minutes to slowly reabsorb that gas before popping again.", "caps": "Twenty *minutes", "visual_action": "Timer reset", "pill_label": "TWENTY MINUTE RESET"},
            ],
        }
        unique_idea = {
            "topic": "Why your ears pop on an airplane",
            "title": "Why Ears Pop In Flight",
            "concept_key": "eustachian_pressure_equalize",
            "core_phenomenon": "The Eustachian tube opens to equalize middle-ear pressure with cabin air.",
        }
        unique_script = {
            "topic": "Why your ears pop on an airplane",
            "concept_key": "eustachian_pressure_equalize",
            "core_claim": "Your ears pop when the Eustachian tube opens to equalize cabin air pressure.",
            "style": "2d-motion",
            "title": "Why Ears Pop In Flight",
            "ending_type": "payoff_punchline",
            "description": "Swallowing opens your Eustachian tube so trapped middle-ear air matches cabin pressure. #anatomy #body #science",
            "pinned_comment": "Do your ears pop more on takeoff or landing?",
            "beats": [
                {"narration": "That muffled pressure in your ears during takeoff is actually trapped air pushing hard against your eardrum.", "caps": "Trapped *air", "visual_action": "Eardrum flex", "pill_label": "TRAPPED AIR PRESSURE"},
                {"narration": "As the plane climbs higher, cabin air thins out while the air behind your eardrum stays dense.", "caps": "Cabin air *thins", "visual_action": "Pressure gauge", "pill_label": "CABIN AIR THINS"},
                {"narration": "When you yawn or swallow, a tiny muscular valve called the Eustachian tube suddenly snaps wide open.", "caps": "Valve *snaps open", "visual_action": "Tube opens", "pill_label": "VALVE SNAPS OPEN"},
                {"narration": "The extra trapped air escapes into your throat, flattening your eardrum back out with a sudden pop.", "caps": "Sudden *pop", "visual_action": "Eardrum levels", "pill_label": "PRESSURE EQUALIZES"},
            ],
        }

        research_calls = []

        def fake_research(api_key, published_topics, slot_info, topic_guard, negative_constraints="", state_mgr=None, count=6, lens_hint="", **kwargs):
            research_calls.append(negative_constraints)
            attempt = len(research_calls)
            if attempt <= 2:
                return None, [(f"Rejected Research Idea {attempt}", "High similarity to published topic")]
            if attempt <= 4:
                return {"topic": f"Attempt {attempt} Candidate", "concept_key": "knuckle_cavitation", "core_phenomenon": "dup"}, []
            return unique_idea, []

        gen_calls = []

        def fake_generate(api_key, published_topics, slot_info, negative_constraints="", state_mgr=None, target_idea=None, lens_hint="", **kwargs):
            gen_calls.append(negative_constraints)
            if len(gen_calls) <= 2:
                return dict(dup_script)
            return dict(unique_script)

        with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"}):
            with patch("cloud.cloud_runner.research_unique_topic_ideas", side_effect=fake_research):
                with patch("cloud.cloud_runner.generate_with_gemini", side_effect=fake_generate):
                    selected = cloud_runner.pick_topic_for_slot(
                        self.slots_cfg["1"], set(), slot_id="1", run_id="r-retry-5", state_mgr=self.state
                    )

        self.assertEqual(selected["topic"], "Why your ears pop on an airplane")
        self.assertEqual(len(research_calls), 5)
        self.assertIn("Rejected Research Idea 1", research_calls[-1])
        self.assertIn("Rejected Research Idea 2", research_calls[-1])
        self.assertIn("_script_meta", selected)
        is_u, _, _ = TopicGuard(self.state).evaluate_topic_uniqueness(
            selected["topic"],
            selected["title"],
            concept_key=selected["concept_key"],
            core_phenomenon=selected["core_claim"],
            require_concept_metadata=True,
        )
        self.assertFalse(is_u, "Reserved topic should now be blocked as duplicate by TopicGuard")

    def test_curriculum_fallbacks_included_in_gemini_prompt_exclusions(self):
        captured_prompts = []

        def fake_urlopen(req, timeout=30):
            body = json.loads(req.data.decode("utf-8"))
            captured_prompts.append(body["contents"][0]["parts"][0]["text"])
            payload = {
                "topic": "Why your ears pop on an airplane",
                "concept_key": "eustachian_pressure_equalize",
                "core_claim": "Your ears pop when the Eustachian tube opens to equalize cabin air pressure.",
                "style": "2d-motion",
                "title": "Why Ears Pop In Flight",
                "ending_type": "payoff_punchline",
                "description": "Swallowing opens your Eustachian tube so trapped middle-ear air matches cabin pressure. #anatomy #body #science",
                "pinned_comment": "Do your ears pop more on takeoff or landing?",
                "beats": [
                    {"narration": "That muffled pressure in your ears during takeoff is actually trapped air pushing hard against your eardrum.", "caps": "Trapped *air", "visual_action": "Eardrum flex", "pill_label": "TRAPPED AIR PRESSURE"},
                    {"narration": "As the plane climbs higher, cabin air thins out while the air behind your eardrum stays dense.", "caps": "Cabin air *thins", "visual_action": "Pressure gauge", "pill_label": "CABIN AIR THINS"},
                    {"narration": "When you yawn or swallow, a tiny muscular valve called the Eustachian tube suddenly snaps wide open.", "caps": "Valve *snaps open", "visual_action": "Tube opens", "pill_label": "VALVE SNAPS OPEN"},
                    {"narration": "The extra trapped air escapes into your throat, flattening your eardrum back out with a sudden pop.", "caps": "Sudden *pop", "visual_action": "Eardrum levels", "pill_label": "PRESSURE EQUALIZES"},
                ],
            }
            return _DummyHTTPResponse({"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]})

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            cloud_runner.generate_with_gemini("fake-key", set(), self.slots_cfg["1"], state_mgr=self.state)

        self.assertTrue(captured_prompts)
        prompt_text = captured_prompts[0]
        self.assertIn("Curated Curriculum Fallbacks to NEVER duplicate or reword", prompt_text)
        self.assertIn("orthostatic_vision_blackout", prompt_text)
        self.assertIn(self.slots_cfg["1"]["fallbacks"][0]["topic"], prompt_text)
        self.assertIn(self.slots_cfg["2"]["fallbacks"][0]["topic"], prompt_text)

    def test_extract_first_json_payload_handles_fences_and_trailing_braces(self):
        raw = (
            "Here are the grounded results:\n"
            "```json\n"
            "{\"ideas\": [{\"topic\": \"Test Topic\", \"concept_key\": \"test_topic_key\"}]}\n"
            "```\n"
            "Citation note: {source: example.org}"
        )
        parsed = cloud_runner._extract_first_json_payload(raw)
        self.assertEqual(parsed["ideas"][0]["concept_key"], "test_topic_key")

    def test_pick_topic_for_slot_retries_script_qa_without_discarding_unique_idea(self):
        unique_idea = {
            "topic": "Why your ears pop on an airplane",
            "title": "Why Ears Pop In Flight",
            "concept_key": "eustachian_pressure_equalize",
            "core_phenomenon": "Your ears pop when the Eustachian tube opens to equalize cabin air pressure.",
        }
        too_short_script = {
            "topic": "Why your ears pop on an airplane",
            "concept_key": "eustachian_pressure_equalize",
            "core_claim": "Your ears pop when the Eustachian tube opens to equalize cabin air pressure.",
            "style": "2d-motion",
            "title": "Why Ears Pop In Flight",
            "ending_type": "payoff_punchline",
            "description": "Swallowing opens your Eustachian tube. #anatomy #body #science",
            "pinned_comment": "Do your ears pop?",
            "beats": [
                {"narration": "Too short script.", "caps": "Too *short", "visual_action": "Ear", "pill_label": "TOO SHORT"},
            ],
        }
        valid_script = {
            "topic": "Why your ears pop on an airplane",
            "concept_key": "eustachian_pressure_equalize",
            "core_claim": "Your ears pop when the Eustachian tube opens to equalize cabin air pressure.",
            "style": "2d-motion",
            "title": "Why Ears Pop In Flight",
            "ending_type": "payoff_punchline",
            "description": "Swallowing opens your Eustachian tube so trapped middle-ear air matches cabin pressure. #anatomy #body #science",
            "pinned_comment": "Do your ears pop more on takeoff or landing?",
            "beats": [
                {"narration": "That muffled pressure in your ears during takeoff is actually trapped air pushing hard against your eardrum.", "caps": "Trapped *air", "visual_action": "Eardrum flex", "pill_label": "TRAPPED AIR PRESSURE"},
                {"narration": "As the plane climbs higher, cabin air thins out while the air behind your eardrum stays dense.", "caps": "Cabin air *thins", "visual_action": "Pressure gauge", "pill_label": "CABIN AIR THINS"},
                {"narration": "When you yawn or swallow, a tiny muscular valve called the Eustachian tube suddenly snaps wide open.", "caps": "Valve *snaps open", "visual_action": "Tube opens", "pill_label": "VALVE SNAPS OPEN"},
                {"narration": "The extra trapped air escapes into your throat, flattening your eardrum back out with a sudden pop.", "caps": "Sudden *pop", "visual_action": "Eardrum levels", "pill_label": "PRESSURE EQUALIZES"},
                {"narration": "So that sharp pop means your inner ear pressure valve finally rescued your hearing balance mid-flight.", "caps": "Valve *rescued | *hearing", "visual_action": "Happy passenger", "pill_label": "INNER EAR RELIEF"},
            ],
        }
        research_calls = []
        gen_calls = []

        def fake_research(*args, **kwargs):
            research_calls.append(kwargs.get("negative_constraints", ""))
            return unique_idea, []

        def fake_generate(*args, **kwargs):
            gen_calls.append(args[3] if len(args) > 3 else kwargs.get("negative_constraints", ""))
            return dict(too_short_script) if len(gen_calls) == 1 else dict(valid_script)

        with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"}):
            with patch("cloud.cloud_runner.research_unique_topic_ideas", side_effect=fake_research):
                with patch("cloud.cloud_runner.generate_with_gemini", side_effect=fake_generate):
                    selected = cloud_runner.pick_topic_for_slot(
                        self.slots_cfg["1"], set(), slot_id="1", run_id="r-qa-retry", state_mgr=self.state
                    )

        self.assertEqual(selected["topic"], "Why your ears pop on an airplane")
        self.assertEqual(len(research_calls), 1, "Should reuse the unique research idea on script QA retry")
        self.assertEqual(len(gen_calls), 2)
        self.assertIn("SCRIPT QA FIX REQUIRED", gen_calls[1])

    def test_run_cmd_raises_on_nonzero_exit(self):
        fake_proc = MagicMock()
        fake_proc.stdout = io.StringIO("step failed\n")
        fake_proc.wait.return_value = 2
        with patch("subprocess.Popen", return_value=fake_proc):
            with self.assertRaises(RuntimeError):
                cloud_runner.run_cmd("fake cmd", cwd=self.tmp)


if __name__ == "__main__":
    unittest.main()
