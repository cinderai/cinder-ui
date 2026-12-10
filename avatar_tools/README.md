# Cinder avatar atlas

These tools build the puppet atlas the live avatar page draws: a cut-out `base.png` plus mouth visemes, eye states and a blush overlay, all registered to the base pixel for pixel. Ear, tail and hair polygons are also included so the viewer can sway them.

Output goes to `/srv/cinder/avatar/` on the bot host. A small copy of `atlas.json`, a preview and the QA sheet live in `avatar_assets/` in this repo.

## Files

- `avatar_server.py`: a scratch image server on 127.0.0.1:7895. It loads the Animagine checkpoint through a copy of `services/image_server.py`, attaches the `cinderlook` LoRA once, and offers `/t2i` and `/inpaint`. Inpaint uses `StableDiffusionXLInpaintPipeline` built from the same components, so no inpainting model needs downloading.
- `start_server.sh`: copies the server code to `/srv/cinder/tmp/avatar` and starts it in a `systemd-run` scope capped at 4500M RAM and 2000M swap. It refuses to start unless at least 3500 MB of RAM and 8 GB of VRAM are free.
- `candidates.py`: renders candidate portraits for a list of seeds and writes `sheet.jpg`. It holds the base prompt and waits while the live server (7870) is busy or RAM is under 2.5 GB.
- `build_atlas.py`: does the rest, driven by `rig.json`.
- `rig.json`: the chosen candidate and seed, the clean-up inpaints, every rect and polygon, the variant prompts, strengths and seeds, and which seed won for each variant (`picks`).

## Regenerating

On the bot host, from a copy of this folder at `/srv/cinder/tmp/avatar/avatar_tools`:

```
bash start_server.sh
/srv/cinder/venv-services/bin/python candidates.py /srv/cinder/tmp/avatar/cand 11 23 37 41
```

Look at `cand/sheet.jpg`, then set `source` and `seed` in `rig.json`. The v2 base is `cand4/seed223.png` after two CPU touch-ups: `python3 ear_recolor.py seed223.png seed223_ears.png` turns the gray ear fur black and keeps the pink inside, then `python3 iris_paint.py seed223_ears.png seed223_clean.png` repaints both irises as smooth amber with a soft pupil and a highlight (the checkpoint keeps drawing flame-pattern irises). Polygons and iris ellipses in both scripts are for seed 223. Run `python3 ear_tone.py base.png base_toned.png` on the packed `base.png` (or on the source before `cut`) to give the ears a cool blue-black fur ramp, dusty pink inside and the hair's dark outline tone, while leaving light hair pixels over the ear base alone. That palette swap flattened the drawn shading and left a light strip and a seam where the ears meet the hair, so the live base now comes from `python3 ear_blend.py seed223.png base.png out.png` instead: it takes the ear pixels from the raw render (same line art and highlights as the hair), flood-fills each ear inside `ZONE` so hair over the ear base is never touched, and multiplies the fur toward charcoal by distance from the ear's base line (`FADE_START`/`FADE_END`), so the tips are dark and the base is the hair's own gray. Pink and dark lines keep their raw colors. Alpha and every pixel outside the ears stay the same, so the atlas does not need repacking. Then run:

```
py=/srv/cinder/venv-avatar/bin/python
$py build_atlas.py fix
U2NET_HOME=/srv/cinder/tmp/u2net $py build_atlas.py cut
$py build_atlas.py overlay
$py build_atlas.py variants
$py build_atlas.py pack
$py build_atlas.py qa
$py build_atlas.py preview /path/to/cinder/repo
```

What each step does:

- `fix` repaints the polygons listed under `fixes` (it was used to remove an orange hair streak) and writes `build/base_rgb.png`.
- `cut` removes the background with rembg's `isnet-anime` model.
- `overlay` writes `build/overlay.jpg`, which shows every rect, polygon and pivot. Iterate on `rig.json` until they sit right.
- `variants` inpaints each rect with the prompt changed for every listed seed. Pass names to redo only some of them, for example `variants laugh closed`.
- `pack` picks the seed from `picks` and crops each rect. It rejects any crop whose border ring differs from the base by more than 6 levels on average, then writes the atlas.
- `qa` writes `qa_sheet.jpg` and `demo.gif` to `/srv/cinder/avatar/`.

When the server is no longer needed, stop it with `sudo systemctl stop <scope>`. `systemctl list-units 'run-*.scope'` lists the scopes.

The venv `/srv/cinder/venv-avatar` holds rembg, OpenCV, scikit-image and Pillow. Install with `TMPDIR=/srv/cinder/tmp` and `--cache-dir /srv/cinder/pipcache`.

## Atlas contract notes

- All coordinates are in `base.png` pixels. Rect format is `[x, y, w, h]`.
- Every variant file is exactly the size of its rect. Draw it at the rect's position over the base with a feathered mask of `feather` px.
- The eyes are a single image covering both eyes (`"split": false`, union rect in `eyes.rect`). `eyes.rects.left` and `eyes.rects.right` are image-left and image-right, so `left` is her right eye. The viewer can use them to mask one side if it wants to wink.
- `eyes.mask` (`eyes_mask.png`, RGBA with RGB = alpha, size of `eyes.rect`) is white only on the eye openings and black on the bangs and strands that cross them. Draw eye states through it so hair stays on top. Run `$py eye_mask.py` after every `pack`: it keeps the packed states in `eyes_orig/`, cleans `closed`, draws `happy` as ^_^ arcs, copies base pixels outside the mask into every state and writes the mask. Socket polygons, strand lines and arcs are `eyes.mask` in `rig.json`.
- `blush.png` is a real overlay: its alpha is how much the blushed render differs from the base, so it only tints the cheeks.
- The mouth and eye crops are opaque inside the face. Their alpha is copied from the base.
- `hair.exclude` is the face polygon. Keep it unwarped when bouncing the hair.
- `tail.tip` is a hint for which end swings most.
- Only SFW, fully clothed, grown-up looking art belongs here. The prompts include `mature female` through `look.txt`, and the negatives block suggestive content.

## Outfits that change the garment

`outfits.py` only recolors the hoodie. `fit.py` and `fit_outfits.json` draw whole new clothes: `fit.py run` inpaints the full 896x1152 frame through the scratch server (`bare` mode, no look LoRA) inside an edit mask (everything solid below y 708 that is not hair, tail or the bell), `fit.py fix` heals background green and a second bell the model likes to draw, and every pixel outside the mask plus the alpha stays identical to `base.png`. Thumbnails are 240x195 crops in `ui/outfits/`, listed in `ui/outfits/outfits.json`. Stop the scratch server as soon as the run is done.
