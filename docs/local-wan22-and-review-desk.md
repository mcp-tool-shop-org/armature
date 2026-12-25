# Local Split-Expert Wan 2.2 A14B & MP4 Review Desk

Reference for emitting local watchdog-safe Split-Expert `Wan 2.2 A14B` ComfyUI graphs (`armature wan22 emit-graph`) and judging rendered MP4 dailies in the localhost-only Review Desk (`armature review`).

Both commands run offline with zero third-party HTTP dependencies. See [tools.md](tools.md) for the full CLI index and [license-map.md](license-map.md) for weight and LoRA rulings.

## 1. Local Split-Expert Wan 2.2 A14B (`armature wan22 emit-graph`)

Module: `armature_core.wan22_local_driver` (pure stdlib, default ComfyUI endpoint `http://127.0.0.1:8188`).

To keep two 14B FP8 experts from co-residing in RAM/VRAM on a single workstation GPU, the driver splits every pass into two sequential graphs with explicit memory eviction between them:

1. **High-noise 14B expert** (steps `0 -> split_step`) -> `SaveLatent`.
2. `POST /free` (`{"unload_models": true, "free_memory": true}`) to unload the high-noise model.
3. **Low-noise 14B expert** (`LoadLatent`, steps `split_step -> steps`) -> `VAEDecodeTiled` -> `SaveImage`.
4. `POST /free` to clear VRAM/RAM after decoding.

### Modes, Shifts, & Frame Legality

| Mode | Pass Structure | Default `ModelSamplingSD3` `shift` | Output @ 16 fps (with `length=81`) |
|---|---|---|---|
| `t2v` | 1 pass (T2V) | `8.0` | 81 frames (`5.06 s`) |
| `i2v` | 1 pass (I2V from `--start-image`) | `5.0` | 81 frames (`5.06 s`) |
| `t2v_10s` | Pass 1 T2V + Pass 2 I2V bridged from last frame | `8.0` (P1), `5.0` (P2) | 161 frames (`10.06 s`, duplicate seam frame dropped) |
| `i2v_10s` | Pass 1 I2V + Pass 2 I2V bridged from last frame | `5.0` (P1 & P2) | 161 frames (`10.06 s`, duplicate seam frame dropped) |

Frame and step constraints enforced before emitting:

- `width` and `height` must be positive multiples of `16` (default `832 x 480`).
- `length` must satisfy `4n + 1` with `length >= 5` (default `81`).
- `steps >= 2` and `0 < split_step < steps` (default `steps=4`, `split_step=2`).

### Negative Prompts at `CFG = 1.0`

With 4-step LightX2V distillation at `CFG = 1.0`, classifier-free guidance multiplies the negative conditioning delta by `cfg - 1.0 == 0`. Put framing, full-body, and anti-crop requirements **positively** in `--prompt`. The emitted JSON records `"cfg1_ignores_negative_prompt": true` when `CFG = 1.0`.

> [!NOTE]
> `docs/license-map.md` marks the 4-step LightX2V speed-LoRAs as Apache-2.0 (`commercial: YES`) but **methodology-excluded** on cloud control-strength sweeps (where a 4-step `CFG=1.0` trajectory confounds strength curves). They are used here only for local motion-reference dailies emitted via `wan22_local_driver`.

### Dry-Run Graph Emission

Emit and validate a workflow bundle without touching a GPU or ComfyUI:

```sh
# 81-frame T2V bundle
armature wan22 emit-graph --mode t2v \
  --prompt "full body character walking steadily on level ground, head and boots visible" \
  --out build/wan22_t2v.json

# 161-frame (10.06 s) I2V bundle bridged from start.png
armature wan22 emit-graph --mode i2v_10s \
  --start-image start.png \
  --prompt "full body character turning and stepping forward, neutral backdrop" \
  --width 832 --height 480 --length 81 --seed 880501 \
  --out build/wan22_i2v_10s.json
```

Pass `--json` to print the `armature.wan22_split_expert.v1` bundle directly to stdout. Note that `emit-graph` runs offline; sending graphs to local ComfyUI requires calling the Python driver (`wan22_local_driver`) against a running loopback instance.

## 2. MP4 Review Desk (`armature review`)

Module: `armature_core.review_desk` (pure stdlib HTTP server, default `http://127.0.0.1:8792`).

Key properties:

- **Loopback only:** refuses non-loopback `--host` values (permits `127.0.0.1`, `localhost`, `::1`), enforces a `Host` header DNS-rebinding guard, and restricts `/media/...` reads strictly inside `--desk`.
- **Atomic persistence:** saves verdicts (`UNJUDGED`, `PASS`, `POLISH`, `FAIL`, `REASSIGN`), 0–5 ratings, issue/tag chips, alt-slot labels, and notes to `review_ledger.json` (temp file + `fsync` + `os.replace`) and appends an audit event to `review_events.jsonl`.
- **Media scrubbing & exports:** serves MP4/WebM/MOV/image files with HTTP `Range` support, and exports JSON (`/api/export.json`), CSV (`/api/export.csv`, formula-escaped), and Markdown (`/api/export.md`).

### CLI Usage

```sh
# Validate catalog.json, media containment, and review_ledger.json
armature review --desk path/to/dailies --check

# Export Markdown summary (omit --out to write to stdout)
armature review --desk path/to/dailies --export-md --include-unjudged --out summary.md

# Launch the local review server (use --port 0 for an ephemeral port)
armature review --desk path/to/dailies --host 127.0.0.1 --port 8792
```

### Keyboard Shortcuts & Review Controls

| Key | Action |
|---|---|
| `Space` | Play / Pause |
| `,` / `.` | Step backward / forward one frame |
| `1` / `2` / `3` / `4` | Set verdict: `PASS` / `POLISH` / `FAIL` / `REASSIGN` |
| `[` / `]` | Previous / next clip in filtered queue |
| `N` | Jump to next `UNJUDGED` clip |
| `B` | Toggle / record a frame bookmark on the active clip (Wave 14) |

Wave 14 adds **side-by-side A/B comparison** (compare the active clip against a second cataloged clip at matched timecode/speed) and **`B` frame bookmarks** (pin defect frames during scrubbing so frame indices travel with review notes).
