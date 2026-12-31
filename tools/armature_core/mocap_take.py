"""Offline VACE control takes for the video-to-rig pipeline.

A take binds declared actor and clip inputs to the *actual* ordered control
images and text wired into a graph. It never submits a job. A hash identifies
an input, it cannot prove that a renderer used that input or approve acting.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import tempfile

from . import gates, glb, route_gates
from .errors import ArmatureError


MODELS = {"vace-14b": "wan2.1_vace_14B_fp16.safetensors",
          "vace-1.3b": "wan2.1_vace_1.3B_fp16.safetensors"}
FORMAT = "armature.mocap-take.v1"


def _refuse(clause, message):
    raise ArmatureError(message, {"gate": None, "andon": "ArmatureError", "clause": clause})


def _digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n"


def _take_id(spec):
    return hashlib.sha256(_json(spec).encode()).hexdigest()


def _graph(spec):
    """Comfy API graph. Preserve order across the 50-input autogrow boundary."""
    width, height = spec["size"]
    count = len(spec["frames"])
    gates.g1_generator_legality(width, height, count, "wan-vace")
    prefix = "armature/" + _take_id(spec)[:20]
    nodes = {}

    def add(key, kind, **inputs):
        nodes[key] = {"class_type": kind, "inputs": inputs}
        return [key, 0]

    unet = add("1", "UNETLoader", unet_name=MODELS[spec["model"]], weight_dtype="default")
    vae = add("2", "VAELoader", vae_name="wan_2.1_vae.safetensors")
    text = add("3", "CLIPLoader", clip_name="umt5_xxl_fp16.safetensors", type="wan", device="default")
    model = add("4", "ModelSamplingSD3", shift=8., model=unet)
    positive = add("5", "CLIPTextEncode", clip=text, text=spec["prompt"])
    negative = add("6", "CLIPTextEncode", clip=text, text="")
    images = [add(str(100 + i), "LoadImage", image=f"{prefix}/{i:04d}.png") for i in range(count)]

    def batch(key, links):
        return add(str(key), "BatchImagesNode", **{f"images.image{i}": v for i, v in enumerate(links)})

    parts = [batch(20 + i // 50, images[i:i + 50]) for i in range(0, count, 50)]
    controls = parts[0] if len(parts) == 1 else batch(22, parts)
    add("7", "WanVaceToVideo", control_video=controls, width=width, height=height, length=count,
        batch_size=1, strength=spec["strength"], positive=positive, negative=negative, vae=vae)
    latent = add("8", "KSampler", model=model, seed=spec["seed"], steps=30, cfg=6.,
                 sampler_name="uni_pc", scheduler="simple", denoise=1.,
                 positive=["7", 0], negative=["7", 1], latent_image=["7", 2])
    trimmed = add("9", "TrimVideoLatent", samples=latent, trim_amount=["7", 3])
    pixels = add("10", "VAEDecode", samples=trimmed, vae=vae)
    add("11", "SaveImage", filename_prefix=prefix + "/result", images=pixels)
    add("12", "SaveImage", filename_prefix=prefix + "/controls", images=controls)
    video = add("13", "CreateVideo", images=pixels, fps=spec["fps"], bit_depth=8)
    add("14", "SaveVideo", video=video, filename_prefix=prefix + "/take", format="auto", codec="auto")
    return nodes


def _frames(folder):
    rows = []
    for path in Path(folder).iterdir():
        if path.suffix.lower() == ".png":
            match = re.fullmatch(r"(.*?)([0-9]+)", path.stem)
            if not match or not path.is_file() or path.is_symlink():
                _refuse("frame_name", "Use numbered local PNG files with one shared prefix")
            rows.append((int(match[2]), match[1], path))
    rows.sort()
    if not 5 <= len(rows) <= gates.WAN_MAX_FRAMES:
        _refuse("frame_count", f"Expected 5 to {gates.WAN_MAX_FRAMES} temporal controls")
    start, prefix, _ = rows[0]
    if any(n != start + i or stem != prefix for i, (n, stem, _) in enumerate(rows)):
        _refuse("frame_order", "Sequence contains missing, duplicate or mixed-prefix frames")
    return [p for _, _, p in rows]


def _clip(path, name):
    doc, binary = glb.read_chunks(path)
    matches = [a for a in doc.get("animations", []) if a.get("name") == name]
    if not name or len(matches) != 1 or not matches[0].get("channels"):
        _refuse("clip_selection", "Select one uniquely named animated clip")
    samplers = matches[0]["samplers"]
    end = 0.
    for index in {channel["sampler"] for channel in matches[0]["channels"]}:
        if type(index) is not int or not 0 <= index < len(samplers):
            _refuse("clip_sampler", "Invalid animation sampler index")
        keys, kind = glb._accessor_values(doc, binary, samplers[index]["input"], path)
        times = [row[0] for row in keys]
        if (kind != "SCALAR" or times[0] < 0 or not all(map(math.isfinite, times))
                or any(b <= a for a, b in zip(times, times[1:]))):
            _refuse("clip_clock", "Expected finite, strictly increasing animation times")
        end = max(end, times[-1])
    return {"name": name, "duration_s": end, "source_sha256": _digest(path)}


def _validate(spec):
    if (spec["model"] not in MODELS or not isinstance(spec["prompt"], str)
            or not spec["prompt"].strip() or not isinstance(spec["camera"], str)
            or not spec["camera"].strip() or spec["control"] not in ("depth", "pose", "edge")):
        _refuse("take_input", "Expected a VACE model, control type, camera ID and positive prompt")
    if (type(spec["seed"]) is not int or not 0 <= spec["seed"] < 2**64
            or not 0 < spec["strength"] <= 1 or not 1 <= spec["fps"] <= 120):
        _refuse("take_settings", "Check seed, control strength (0,1] and FPS [1,120]")
    count = len(spec["frames"])
    if not 5 <= count <= gates.WAN_MAX_FRAMES or len(set(spec["frames"])) < 2:
        _refuse("static_control", "Temporal control requires a sequence with visible change")
    last = spec["start_s"] + (count - 1) / spec["fps"]
    if not 0 <= spec["start_s"] or not last <= spec["clip"]["duration_s"] + 1e-6:
        _refuse("clip_window", "The requested frame times extend outside the named clip")
    graph = _graph(spec)
    checks = route_gates.verify(graph, family="wan", frame=(*spec["size"], count))
    return graph, checks

def _encode_graph(graph):
    # BatchImagesNode consumes input *order*. Lexical sorting puts 10 before 2.
    return json.dumps(graph, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def prepare(*, actor, motion, clip, frames, out, prompt, model, camera, control,
            fps, start_s, strength, seed):
    """Stage a private, replayable control bundle. No network or model execution."""
    from PIL import Image

    out = Path(out)
    if out.exists():
        _refuse("take_exists", "Choose a new take directory")
    try:
        files = _frames(frames)
        actor_doc, _ = glb.read_chunks(actor)
        if not actor_doc.get("meshes"):
            _refuse("actor_mesh", "Actor GLB has no mesh")
        source = _clip(motion, clip)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as scratch:
            stage = Path(scratch) / "take"
            images = stage / "input" / "armature" / "frames"
            images.mkdir(parents=True)
            digests = []
            for i, file in enumerate(files):
                with Image.open(file) as image:
                    if image.format != "PNG" or image.mode not in ("RGB", "L", "RGBA") or image.is_animated:
                        _refuse("frame_format", "Use 8-bit grayscale or RGB PNG controls")
                    if image.mode == "RGBA" and image.getextrema()[3] != (255, 255):
                        _refuse("frame_alpha", "Composite transparent controls before preparing a take")
                    if i == 0:
                        size = image.size
                        gates.g1_generator_legality(*size, len(files), "wan-vace")
                    if image.size != size:
                        _refuse("frame_size", "All controls must have identical dimensions")
                    target = images / f"{i:04d}.png"
                    rgb = image.convert("RGB")
                    rgb.info.clear()
                    rgb.save(target)
                    digests.append(_digest(target))
            spec = {"format": FORMAT, "actor_sha256": _digest(actor), "clip": source,
                    "control": control, "camera": camera, "start_s": start_s, "fps": fps,
                    "size": list(size), "frames": digests, "model": model, "prompt": prompt,
                    "strength": strength, "seed": seed}
            graph, checks = _validate(spec)
            uid = _take_id(spec)
            images.rename(images.with_name(uid[:20]))
            (stage / "graph.json").write_bytes(_encode_graph(graph).encode())
            (stage / "take.json").write_bytes(_json(spec).encode())
            (stage / "route.json").write_bytes(_json(checks).encode())
            stage.rename(out)
        return {"id": uid, "frames": len(files), "status": "prepared", "model": model,
                "clip": clip, "route": checks["verdict"]}
    except (OSError, KeyError, TypeError, ValueError, AttributeError, Image.DecompressionBombError) as exc:
        _refuse("take_read", f"Cannot prepare take: {exc}")


def verify(folder):
    """Reconstruct model inputs from the record, including autogrow order."""
    path = Path(folder)
    try:
        spec = json.loads((path / "take.json").read_bytes())
        if spec["format"] != FORMAT:
            _refuse("take_version", "Unknown take format")
        graph, _ = _validate(spec)
        if (path / "graph.json").read_bytes() != _encode_graph(graph).encode():
            _refuse("take_graph_changed", "The graph differs from the recorded take")
        inputs = path / "input" / "armature" / _take_id(spec)[:20]
        for i, digest in enumerate(spec["frames"]):
            if _digest(inputs / f"{i:04d}.png") != digest:
                _refuse("take_frame_changed", f"Control {i} differs from the recorded take")
        return spec
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        _refuse("take_read", f"Cannot verify take: {exc}")


def compare(left, right):
    """Report changes in the four declared inputs separately from shot settings."""
    a, b = verify(left), verify(right)
    changed = [key for key in ("actor_sha256", "clip", "model", "prompt") if a[key] != b[key]]
    settings = [key for key in ("control", "camera", "fps", "start_s", "size", "strength", "seed")
                if a[key] != b[key]]
    if len(a["frames"]) != len(b["frames"]):
        settings.append("frame_count")
    new_controls = a["frames"] != b["frames"]
    should_change = bool({"actor_sha256", "clip"}.intersection(changed))
    return {"left": _take_id(a), "right": _take_id(b), "changed_inputs": changed,
            "changed_settings": settings, "controls_changed": new_controls,
            "paired": len(changed) == 1 and not settings and new_controls == should_change}
