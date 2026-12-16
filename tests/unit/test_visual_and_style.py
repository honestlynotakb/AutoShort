"""Unit tests for cloud.style_router and cloud.visual_engine_2d."""
import ast
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from cloud.editorial_engine import pick_editorial_palette
from cloud.style_router import SUPPORTED_2D_STYLES, scaffold_styled_project, select_visual_style
from cloud.visual_engine_2d import (
    build_music_config,
    compose_video_visual_plan,
    detect_topic_focal_vector,
    detect_topic_theme,
    generate_kit2d_js,
    generate_mix_py,
    generate_shots_js_from_plan,
    pick_variation_palette,
)


class TestVisualAndStyleUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="unit_vis_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_select_visual_style_rotates_on_repeat(self):
        self.assertEqual(SUPPORTED_2D_STYLES, ("editorial-kit",))
        with self.assertRaises(ValueError):
            select_visual_style("t", [], "HISTORIC_DOCUMENTARY", requested_style="paper-atlas")
        self.assertEqual(select_visual_style("t", [], "SURVIVAL_TACTICAL"), "editorial-kit")
        self.assertEqual(
            select_visual_style("t", [], "SURVIVAL_TACTICAL", requested_style="stick-story"),
            "editorial-kit",
        )
        self.assertEqual(
            select_visual_style("t", [], "ATOMIC_PHYSICS", requested_style="literal-diagram"),
            "editorial-kit",
        )
        p1 = pick_editorial_palette("ATOMIC_PHYSICS", [])
        p2 = pick_editorial_palette("ATOMIC_PHYSICS", [p1["id"]])
        self.assertNotEqual(p1["id"], p2["id"])

    def test_visual_engine_plan_kit_shots_and_mix_syntax(self):
        lines = [
            {"text": "Why do neutron stars spin hundreds of times per second?", "caps": "Neutron *stars"},
            {"text": "Conservation of angular momentum speeds up the collapsing core.", "caps": "Angular *momentum"},
            {"text": "A city-sized sphere spins faster than a blender blade.", "caps": "City-sized *sphere", "gap": 0.2},
        ]
        theme = detect_topic_theme("neutron star spin", lines)
        self.assertEqual(theme, "COSMIC_SPACE")
        vec, _, _ = detect_topic_focal_vector("neutron star spin", lines)
        self.assertTrue(bool(vec))

        palette = pick_variation_palette(theme, [])
        plan = compose_video_visual_plan("Neutron Stars #shorts", "neutron star spin", lines, theme, asset_seed="seed-1")
        shots_js, seq, fv = generate_shots_js_from_plan(plan)
        self.assertIn("export function buildShots()", shots_js)
        self.assertGreaterEqual(len(seq), len(lines))
        self.assertTrue(bool(fv))

        kit_js = generate_kit2d_js(palette)
        self.assertIn("export const P =", kit_js)

        m_cfg = build_music_config(theme, "seed-1")
        mix_py = generate_mix_py(m_cfg)
        ast.parse(mix_py)  # Must be valid Python syntax

    def test_scaffold_all_three_styles_and_node_check_js(self):
        has_node = shutil.which("node") is not None
        self.assertTrue(has_node, "Node.js required for JS syntax checks")

        with self.assertRaises(ValueError):
            scaffold_styled_project(
                proj_dir=self.tmp / "retired",
                title="The 1919 Molasses Flood #shorts",
                topic="1919 boston harbor molasses ship flood",
                lines=[{"text": "Molasses flooded Boston.", "caps": "*Molasses flooded"}],
                recent_palette_ids=[],
                run_id="u-retired",
                requested_style="paper-atlas",
            )

        cases = [
            ("editorial-kit", "Black Hole Gravity #shorts", "black hole event horizon"),
            ("2d-motion", "Why Cracking Knuckles Pops #shorts", "why cracking knuckles pops"),
            ("stick-story", "How to Survive an Avalanche #shorts", "surviving a snow avalanche burial"),
        ]
        for idx, (style, title, topic) in enumerate(cases):
            with self.subTest(style=style):
                pdir = self.tmp / f"proj_{idx}"
                lines = [
                    {"text": f"What happens during {topic}?", "caps": "What *happens"},
                    {"text": "Pressure rises rapidly while every second counts for survival.", "caps": "Pressure *rises"},
                    {"text": "One calm decision changes the final outcome.", "caps": "Calm *decision", "gap": 0.2},
                ]
                _, _, _, chosen = scaffold_styled_project(
                    proj_dir=pdir,
                    title=title,
                    topic=topic,
                    lines=lines,
                    recent_palette_ids=[],
                    run_id=f"u-{idx}",
                    requested_style=style,
                )
                self.assertEqual(chosen, "editorial-kit")
                ast.parse((pdir / "tools" / "mix.py").read_text(encoding="utf-8"))
                self.assertGreater(len(list((pdir / "assets" / "sprites").glob("*.png"))), 0)
                for rel in ["src/core/kit_editorial.js", "src/core/anidoodle_fx.js", "src/shots.js", "src/main.js", "tools/render_cuts.mjs"]:
                    res = subprocess.run(["node", "--check", str(pdir / rel)], capture_output=True, text=True)
                    self.assertEqual(res.returncode, 0, f"{style} {rel} syntax error: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
