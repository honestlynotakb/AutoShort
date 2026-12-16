"""Unit tests for cloud.video_composer (MoviePy NLE cuts) and cloud.anidoodle_canvas."""
import json
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from cloud.anidoodle_canvas import generate_anidoodle_fx_js, select_anidoodle_texture_style
from cloud.video_composer import compose_short_with_moviepy, plan_nle_timeline


def _write_test_wav(path: Path, dur_s: float, sr: int = 48000):
    n = int(round(dur_s * sr))
    buf = bytearray()
    for i in range(n):
        val = int(10000 * math.sin(2.0 * math.pi * 220.0 * (i / sr)))
        buf.extend(struct.pack("<hh", val, val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


class TestVideoComposerAndAnidoodle(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="unit_nle_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_plan_nle_timeline_zero_drift(self):
        total_dur = 12.0
        cuts = [
            {"index": 0, "id": "S01", "start": 0.0, "end": 3.0, "cut_type": "hook_open", "direction": "left", "actual_render_start": 0.0, "actual_render_end": 3.20},
            {"index": 1, "id": "S02a", "start": 3.0, "end": 5.5, "cut_type": "whip_slide", "direction": "left", "actual_render_start": 2.84, "actual_render_end": 5.70},
            {"index": 2, "id": "S02b", "start": 5.5, "end": 8.5, "cut_type": "zoom_push", "direction": "in", "actual_render_start": 5.34, "actual_render_end": 8.70},
            {"index": 3, "id": "S03", "start": 8.5, "end": 12.0, "cut_type": "ink_bloom", "direction": "right", "actual_render_start": 8.30, "actual_render_end": 12.0},
        ]
        tl = plan_nle_timeline(cuts, total_dur=total_dur, fps=30)
        segs = tl["segments"]
        self.assertGreaterEqual(len(segs), 7)
        kinds = [s["kind"] for s in segs]
        self.assertEqual(kinds.count("transition"), 3)
        self.assertEqual(segs[0]["t_start"], 0.0)
        for idx in range(len(segs) - 1):
            self.assertAlmostEqual(segs[idx]["t_end"], segs[idx + 1]["t_start"], places=4)
        self.assertAlmostEqual(segs[-1]["t_end"], total_dur, places=4)
        total_sum = sum(s["duration"] for s in segs)
        self.assertAlmostEqual(total_sum, total_dur, places=3)

    def test_anidoodle_canvas_texture_and_fx_syntax(self):
        tex = select_anidoodle_texture_style("ATOMIC_PHYSICS", 3)
        self.assertIn(tex, ("blueprint", "halftone", "paperCraft", "flatVector"))
        js = generate_anidoodle_fx_js({"id": "editorial_navy", "is_light": False, "primary": "#00D4FF"})
        mod_path = self.tmp / "anidoodle_fx.js"
        lib_path = self.tmp / "lib.js"
        lib_path.write_text("export const ctx=null,W=1080,H=1920,clamp=(x)=>x,lerp=(a,b,t)=>a+(b-a)*t,seg=()=>0;\n", encoding="utf-8")
        mod_path.write_text(js, encoding="utf-8")
        res = subprocess.run(["node", "--check", str(mod_path)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_compose_short_with_moviepy_end_to_end(self):
        pdir = self.tmp / "proj_nle"
        cuts_dir = pdir / "renders" / "cuts"
        data_dir = pdir / "data"
        cuts_dir.mkdir(parents=True)
        data_dir.mkdir(parents=True)

        total_dur = 4.0
        specs = [
            (0, "S01", 0.0, 1.0, "hook_open", "left", 0.0, 1.2, "0x0F172A"),
            (1, "S02a", 1.0, 2.0, "whip_slide", "left", 0.84, 2.2, "0x00D4FF"),
            (2, "S02b", 2.0, 3.0, "zoom_push", "in", 1.84, 3.2, "0x10B981"),
            (3, "S03", 3.0, 4.0, "ink_bloom", "right", 2.80, 4.0, "0xFFB800"),
        ]
        manifest_cuts = []
        for idx, cid, st, en, ctype, cdir, rs, re_t, color in specs:
            clip_rel = f"renders/cuts/cut_{idx:02d}.mp4"
            dur_c = re_t - rs
            subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c={color}:s=360x640:r=30:d={dur_c:.3f}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(pdir / clip_rel),
                ],
                check=True,
                timeout=30,
            )
            manifest_cuts.append({
                "index": idx, "id": cid, "start": st, "end": en,
                "duration": round(en - st, 4),
                "cut_type": ctype, "direction": cdir,
                "actual_render_start": rs, "actual_render_end": re_t,
                "clip_file": clip_rel,
            })

        (cuts_dir / "manifest.json").write_text(
            json.dumps({"fps": 30, "total_duration": total_dur, "cuts": manifest_cuts}),
            encoding="utf-8",
        )
        _write_test_wav(data_dir / "mix.wav", total_dur)

        out_mp4 = pdir / "renders" / "final_test.mp4"
        res = compose_short_with_moviepy(pdir, out_mp4)
        self.assertTrue(out_mp4.exists())
        self.assertTrue(res["has_audio"])
        self.assertAlmostEqual(res["duration_sec"], total_dur, delta=0.1)
        self.assertEqual(res["transitions"].get("whip_slide"), 1)
        self.assertEqual(res["transitions"].get("zoom_push"), 1)
        self.assertEqual(res["transitions"].get("ink_bloom"), 1)

        probe = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out_mp4)],
                timeout=15,
            ).decode()
        )
        v_streams = [s for s in probe["streams"] if s["codec_type"] == "video"]
        a_streams = [s for s in probe["streams"] if s["codec_type"] == "audio"]
        self.assertEqual(len(v_streams), 1)
        self.assertEqual(len(a_streams), 1)
        self.assertEqual(v_streams[0]["width"], 360)
        self.assertEqual(v_streams[0]["height"], 640)


if __name__ == "__main__":
    unittest.main()
