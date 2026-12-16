# Anidoodle × AutoShort Integration Bridge

This directory installs [`alexgreensh/anidoodle`](https://github.com/alexgreensh/anidoodle) (Apache-2.0) into this workspace alongside the custom 368-asset TED-Ed × Life Noggin visual kit (`assets/kit/`).

## How Autonomous Pipeline Execution Works Here
Rather than requiring a separate TypeScript/esbuild/Remotion bundler in CI, Anidoodle's deterministic principles are implemented natively inside AutoShort's Python + ESM Canvas + MoviePy stack:

1. **Camera, Dolly/Lens & 3-Plane Parallax (`cloud/anidoodle_canvas.py` -> `src/core/anidoodle_fx.js`)**:
   - Implements log2-eased dolly (`zoom`) and optical `lens` interpolation (`easeInOutCubic`).
   - Projects `far` (`z = +0.55`), `hero` (`z = 0.00`), and `near` (`z = -0.18`) layers through one unified camera (`scale = lens / (D + z)`).
   - Uses deterministic smooth gradient-noise shake (`decayingShake`) and `weight(S) = S^0.35` nib attenuation on close-ups.
2. **Kit-First Hybrid Stage (`cloud/editorial_engine.py`)**:
   - Keeps the 368 pre-sliced sprites, animated GIF sprite strips (`_anim.png`), and storyboards as the hero visual anchor while weaving Anidoodle style texture layers (`blueprint`, `halftone`, `paperCraft`, `flatVector`) and draw-on callout arcs (`drawAnimatedArc`).
3. **Motion Grammar + Overlapping Shot Cuts (`tools/render_cuts.mjs` + `cloud/video_composer.py`)**:
   - Headless Chrome renders each shot with overlap handles (`pre`/`post ~0.18s`) via CDP in a single browser session.
   - `MoviePy` executes NLE transitions (`whip_slide` with directional motion blur, `zoom_push` scale-through blend, `ink_bloom` rounded morph wipe), adds subtle vignette framing, and muxes mastered `-14 LUFS` `data/mix.wav` with zero audio/caption drift.
