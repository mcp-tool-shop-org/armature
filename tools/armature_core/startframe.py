"""The start frame's geometry: what must be inside the frame, and how it is checked.

No bpy. E11 authors the first frame of an image-to-video generation from a GLB, so the
whole product of this module is one question asked twice, two different ways:

    is the WHOLE performer inside the frame we are about to hand the model?

**Why that question needs its own module and its own andon.** `framing.solve_camera`
already reports `in_frame`, and it is not enough here. It is solved over a *landmark*
cloud plus the rest bbox's half-extents hung on the hips — `render_performer.body_cloud`
says so in its own docstring: "landmarks under-report the SILHOUETTE". Under-reporting is
harmless when it costs a few pixels of margin on a 1080p detector plate; it is not harmless
when the frame IS the conditioning image. A start frame with a shaved skull or a cropped
foot hands the model a cropped character, the model paints a cropped character for
sixty-five frames, and nothing downstream fires: the file is the right size, the render is
non-empty, the coverage fraction is healthy, and Gate L is about frame legality, not about
what is in the frame.

So the composition is solved on the silhouette rather than on landmarks, and then checked
on the silhouette *unclipped*.

**Unclipped is the load-bearing word.** `blender_scene.projected_bbox_px` drops every
vertex outside the frame before taking its bounds, which is right for comparing against a
rendered mask and wrong for asking whether anything left the frame: a figure whose arm is
200 px off the left edge comes back with `x0 = 0`, snug and innocent. The extent computed
here keeps negative and over-width coordinates, because the number this gate needs is
exactly the one clipping destroys.

The second instrument — the rendered-pixel difference against an empty plate — lives in the
tool, bounds the other direction (is anybody in the frame at all), and is not a substitute
for this one: it sees the figure's shadow on the floor as subject, so its bounds cannot say
where the *body* ends.
"""

import math

import numpy as np

from . import framing
from .errors import ArmatureError, GateFailure
from .parts import require_finite, tightened


class StartFrameGate(GateFailure):
    """The start frame is not a frame of the whole performer."""

    gate = "WHOLE"


class AlphaGate(GateFailure):
    """An authored image input does not carry the alpha the law requires."""

    gate = "ALPHA"


class BackdropGate(GateFailure):
    """What stands behind the performer is not the plate the record names."""

    gate = "BACKDROP"


class ShadowError(ArmatureError):
    """A bound on the shadow layer's own floor that the layer cannot be authored under.

    F-efd6b45c, wave 25. `shadow_ratio(cast, lit, eps=SHADOW_FLOOR_EPS)` let any caller
    replace a constant this module owns, in either direction, with no clause; see that
    function for the measured planes (`eps=0.0` and `eps=nan` both return an all-NaN ratio
    that `apply_shadow` multiplies the authored plate by; `inf` and a negative return 1.0
    everywhere).

    **Not a `GateFailure`, and deliberately not `StartFrameGate`.** The three gate classes
    above carry gate ids — WHOLE, ALPHA, BACKDROP — and each names an andon standing in
    front of an irreversible step. `shadow_ratio` is arithmetic that authors a layer; there
    is no gate here, and raising `StartFrameGate` would put "WHOLE" on a halt line about a
    shadow floor, which is a refusal naming an andon that did not pull. Same reasoning, and
    the same shape, as `channels.DepthError` / `NormalError` / `ChannelEncodeError`: halt
    record "REFUSED", `gate` null, the class name under `andon`.
    """


def composite_colour(text):
    """`"r,g,b"` linear floats -> a 3-tuple. THE ALPHA LAW's other half; no default.

    The maintainer's decision (2026-08-12): authored image inputs carry alpha, never a baked
    void, and the RGB each route submits is a **deliberate, recorded choice**. A default
    value here would defeat exactly that — the grey studio that bled through three waves of
    start frames was never chosen by anyone, which is why nobody could find the choice to
    argue with. So the caller names the colour or the render does not happen.

    Linear scene-referred floats, not sRGB bytes: `52,41,31` would be clamped nonsense and
    `0.2,0.16,0.12` is a different (much lighter) colour than the same numbers read as
    bytes. The check below catches the byte form rather than rendering it.
    """
    if not text or not str(text).strip():
        raise AlphaGate(
            f"no composite colour was named ({text!r} was supplied): under the alpha law "
            f"the render is authored RGBA and the RGB actually submitted is composited "
            f"over a NAMED background. Pass linear floats, e.g. 0.035,0.022,0.014, with a "
            f"reason",
            {"clause": "no_composite_colour_named",
             "gate": "ALPHA", "andon": "AlphaGate", "supplied": text})
    parts = [p.strip() for p in str(text).split(",")]
    if len(parts) != 3:
        raise AlphaGate(
            f"the composite colour must be three linear floats `r,g,b`, got {text!r}",
            {"clause": "composite_colour_not_three_floats",
             "gate": "ALPHA", "andon": "AlphaGate", "supplied": text})
    try:
        rgb = tuple(float(p) for p in parts)
    except ValueError:
        raise AlphaGate(f"the composite colour carries a non-number: {text!r}",
                        {"clause": "composite_colour_carries_a_non_number",
             "gate": "ALPHA", "andon": "AlphaGate", "supplied": text}) from None
    if any(not math.isfinite(c) or c < 0.0 or c > 1.0 for c in rgb):
        raise AlphaGate(
            f"composite values are linear scene-referred floats in [0,1], got {rgb}. sRGB "
            f"bytes like 52,41,31 are NOT linear floats — that form would render as a "
            f"blown white void, which is the failure this law exists to end",
            {"clause": "composite_colour_not_linear_unit_floats",
             "gate": "ALPHA", "andon": "AlphaGate", "supplied": list(rgb)})
    return rgb


def gate_alpha(transparent_fraction, composite_rgb, why, master_path=None,
               why_flag="--composite-why"):
    """Gate ALPHA · ANDON — the authored master really carries transparency.

    **THE REFUSAL NAMES THE FLAG THAT SUPPLIES THE MISSING THING** (F-5f8714c8, wave 28).
    "The composite colour was named but not explained" is correct, well argued, and cost
    the operator a grep: the reason comes from `render_start_frame.py`'s `--composite-why`
    (`default=None`, so this refusal is exactly what omitting the flag produces), and the
    sentence never said so. Measured over all 243 raise-with-a-message sites in the 21
    modules of this package: not one contained a literal `--flag` spelling, while the
    convention exists elsewhere in the tree — `parts.single_path_segment` writes
    `f"{flag}={text!r} is not a name…"` and puts `"flag": flag` in the evidence, and
    `framing.py` carries `"flag": "radius_bounds"`. The spelling arrives as `why_flag`
    rather than hard-coded, because a library must not import its caller and these gates
    may take a second one.

    **AND EVERY REFUSAL NAMES ITS CLAUSE** (F-f7449bc9, same wave). The three raises below
    shared one `ev` with no `clause` key at all: measured by calling this function three
    ways — `why=None`, `transparent_fraction=0.0` and `=1.0` — each raised `AlphaGate` with
    gate `ALPHA` and the IDENTICAL evidence key set, so three different failures wrote one
    receipt shape and a jury, a census or a later session could only tell them apart by
    regexing 200 characters of English prose. `assembly.gate_batch_topology` is where this
    repo settled the shape (F-8d0e4cf1, wave 18); this is the population that fix did not
    reach.

    **The andon goes on the direction the invariant does not bound.** Nothing else in the
    render path can tell a genuine RGBA render from a baked void with a fourth channel full
    of 255s: the file opens, the dimensions are right, the figure is in it, Gate WHOLE and
    Gate COVERAGE both pass. If `film_transparent` silently stopped taking effect — an
    engine change, a world node that writes alpha, a compositor added later — the law would
    read as satisfied in the provenance and be violated in the file. So the master is
    required to contain transparent pixels, and the fraction is reported either way.

    `transparent_fraction` is a measured number, so this function stays free of bpy and can
    be tested against every value it can take, including the two that matter: 0 and 1.

    **And the third value, which is neither** (F-90122505). The two clauses below are
    `<= 0.0` and `>= 1.0`, and a NaN makes BOTH False: measured 2026-09-04,
    `gate_alpha(float('nan'), (0.1, 0.1, 0.1), 'why')` RETURNED with the verdict "alpha
    authored; nan of the frame is transparent". The docstring above argues the andon has
    to bind on both saturated directions because each is silent in the other's presence;
    a NaN is silent in both, and it is exactly what a mean over an empty selection
    produces. `require_finite` refuses it before either bound is asked.
    """
    ev = {"gate": "ALPHA", "andon": "AlphaGate", "master": master_path,
          "composite_linear_rgb_raw": list(composite_rgb)}
    require_finite("transparent_fraction", transparent_fraction, AlphaGate, ev,
                   positive=False)
    ev.update({
          "transparent_fraction": float(transparent_fraction),
          "opaque_fraction": 1.0 - float(transparent_fraction),
          "composite_linear_rgb": list(composite_rgb), "composite_why": why,
          "note": ("the world background is alpha=0 and the floor plane is geometry, so an "
                   "opaque floor beneath a transparent void is the expected shape")})
    if not why:
        ev["clause"] = "composite_reason_not_given"
        ev["flag"] = why_flag
        raise AlphaGate(
            f"the composite colour was named but not explained. A choice nobody wrote down "
            f"is indistinguishable from a leftover a year later, which is the whole failure "
            f"mode this law addresses — pass one with {why_flag}=\"...\"", ev)
    if float(transparent_fraction) <= 0.0:
        ev["clause"] = "master_carries_no_transparent_pixel"
        raise AlphaGate(
            "the authored master carries NO transparent pixels, so it is not an RGBA "
            "render — it is a baked void with a fourth channel. See evidence", ev)
    if float(transparent_fraction) >= 1.0:
        ev["clause"] = "master_entirely_transparent"
        raise AlphaGate(
            "the authored master is ENTIRELY transparent — nothing was rendered into it. "
            "See evidence", ev)
    ev["verdict"] = (f"alpha authored; {float(transparent_fraction):.4f} of the frame is "
                     f"transparent")
    return ev


def cover_fit(src_w, src_h, width, height, anchor_x=0.5, anchor_y=0.5):
    """Geometry for putting a plate behind the performer: COVER, never contain.

    Returns the scale, the resized size and the crop box that take a source of `src_w x
    src_h` to exactly `width x height` with **no padding anywhere**. Every returned box is
    fully inside the resized image by construction, so a caller that crops to it can never
    read a pixel that does not exist.

    **The anchor is a composite choice and the caller makes it.** `anchor_y=0` keeps the top
    of the source, `1` the bottom, `0.5` centres it; `anchor_x` the same across. The default
    centres, which is the right default and the wrong thing to leave unstated: only a band of
    the target frame is ever visible behind the performer, so the anchor decides which part
    of the plate reaches the model at all, and a centred crop can spend that band on ceiling
    while the content that makes the picture a room falls outside it. Under THE ALPHA LAW the
    RGB actually submitted is a deliberate, recorded choice — this is the other half of that
    choice, so the fraction rides the record next to the colour.

    **Why cover and not contain, which is what this repo's other fitter does.**
    `fit_reference.letterbox` deliberately pads: its subject is an identity reference, the
    maintainer ruled that the whole figure must reach the model, and flat margin was the
    accepted price. A backdrop is the opposite case. Padding a backdrop puts bands of
    invented colour into the conditioning image, and this repo already has that disease on
    file twice — the grey letterbox pads on E08's reference are the standing suspect for its
    washed bands, and the baked grey void is what THE ALPHA LAW exists to end. A plate that
    does not reach the frame edge is not a world; it is a picture of a world with a border
    drawn round it, and the model paints the border too.

    So the overhang is cropped and the loss is REPORTED rather than hidden. The centred crop
    is the choice; what it discards is in the record, in both source and resized pixels, so
    a later reader can see what left the frame without re-deriving it.

    Pure arithmetic — no image library, no bpy — because the invariants worth testing here
    (the box is exactly the target size; the box is inside the resized image; nothing is
    ever padded) are testable over a sweep of aspects only if no file has to exist.
    """
    for _dim_name, _dim_val in (("src_w", src_w), ("src_h", src_h),
                                ("width", width), ("height", height)):
        if (isinstance(_dim_val, bool) or type(_dim_val).__name__ == "bool_"
                or not isinstance(_dim_val, (int, np.integer))):
            raise BackdropGate(
                f"{_dim_name}={_dim_val!r} must be an integer pixel dimension",
                {"clause": "cover_dimension_not_an_integer",
                 "gate": "BACKDROP", "andon": "BackdropGate",
                 "param": _dim_name, "value": repr(_dim_val)})
    src_w, src_h = int(src_w), int(src_h)
    width, height = int(width), int(height)
    if src_w <= 0 or src_h <= 0:
        raise BackdropGate(
            f"degenerate plate of {src_w}x{src_h}; there is no image to stand behind the "
            f"performer", {"clause": "degenerate_plate",
             "gate": "BACKDROP", "andon": "BackdropGate",
             "source_size": [src_w, src_h]})
    if width <= 0 or height <= 0:
        raise BackdropGate(
            f"degenerate target frame of {width}x{height}",
            {"clause": "degenerate_target_frame",
             "gate": "BACKDROP", "andon": "BackdropGate", "target_size": [width, height]})
    for name, v in (("anchor_x", anchor_x), ("anchor_y", anchor_y)):
        require_finite(
            name,
            repr(v) if isinstance(v, bool) or type(v).__name__ == "bool_" else v,
            BackdropGate,
            {"clause": "anchor_not_finite",
             "gate": "BACKDROP", "andon": "BackdropGate",
             "anchor_x": repr(anchor_x), "anchor_y": repr(anchor_y)},
            positive=False,
        )
        if not (0.0 <= float(v) <= 1.0):
            raise BackdropGate(
                f"{name}={v} is outside 0..1; an anchor is the fraction of the overhang "
                f"taken off the near side, and a value outside that range would place the "
                f"crop box off the resized image",
                {"clause": "anchor_outside_unit_interval",
                 "gate": "BACKDROP", "andon": "BackdropGate",
                 "anchor_x": anchor_x, "anchor_y": anchor_y})

    scale = max(width / src_w, height / src_h)
    # ceil, not round: rounding down by a single pixel would leave one row or column of the
    # crop box outside the resized image, and the caller would pad it without meaning to —
    # which is the one thing this function promises never to happen.
    nw = max(width, int(math.ceil(src_w * scale - 1e-9)))
    nh = max(height, int(math.ceil(src_h * scale - 1e-9)))
    # floor, not round: it keeps the box inside the image at anchor 1.0 and reproduces the
    # centred `//2` this function shipped with, so an existing recipe still cuts the same
    # pixels it cut before the anchor existed.
    ox = int((nw - width) * float(anchor_x))
    oy = int((nh - height) * float(anchor_y))

    return {
        "fit": "cover",
        "source_size": [src_w, src_h], "target_size": [width, height],
        "source_aspect": src_w / src_h, "target_aspect": width / height,
        "scale": scale, "upscaled": scale > 1.0,
        "resized_size": [nw, nh],
        "anchor": [float(anchor_x), float(anchor_y)],
        "crop_offset": [ox, oy],
        "crop_box": [ox, oy, ox + width, oy + height],
        "dropped_px_resized": {"x": nw - width, "y": nh - height},
        "dropped_px_source": {"x": (nw - width) / scale, "y": (nh - height) / scale},
        "kept_fraction_of_source_area": (width * height) / float(nw * nh),
        "pads": False,
        "note": ("cover fit: scale = max(width/src_w, height/src_h), then a crop placed by "
                 "the anchor. Nothing is padded; the overhang is cropped and reported"),
    }


#: Below this, a lit-reference pixel carries too little signal for a ratio to mean anything:
#: dividing two near-black values amplifies render noise into a bright speckle. Those pixels
#: are held at "unshadowed" and counted, rather than being allowed to invent a shadow.
SHADOW_FLOOR_EPS = 1.0 / 255.0


def srgb_to_linear(a):
    """sRGB-encoded values in [0,1] -> linear. The piecewise standard, not a 2.2 power.

    Measured on this build, 2026-08-12: `bpy.types.Image.pixels` hands back the values as
    STORED — byte 128 reads as 0.50196, not as its linear 0.21586 — so every array that
    arrives from a rendered PNG is sRGB-encoded and has to be converted deliberately before
    anything multiplies it. A shadow multiplied in the encoded domain is the wrong density,
    which reads as a plausible shadow and is not the one the geometry casts.
    """
    a = np.asarray(a, dtype=np.float64)
    return np.where(a <= 0.04045, a / 12.92,
                    np.maximum((a + 0.055) / 1.055, 0.0) ** 2.4)


def linear_to_srgb(a):
    """The inverse of `srgb_to_linear`, exact at the junction."""
    a = np.clip(np.asarray(a, dtype=np.float64), 0.0, 1.0)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - 0.055)


def shadow_ratio(cast_srgb, lit_srgb, eps=SHADOW_FLOOR_EPS):
    """How much each pixel of a surface was darkened by the figure standing on it.

    Two renders of the same floor — one with the figure casting onto it, one without — and
    the ratio between them in LINEAR light is the shadow, independent of the floor's own
    colour and of its lighting gradient. This is the authored-shadow-layer route, and it is
    the route because the alternative was measured shut: `is_shadow_catcher` exists on the
    object in Blender 5.2 and EEVEE ignores it outright — a catcher render came back
    byte-identical to the ordinary opaque floor, and Cycles is not in this build's engine
    list.

    Returned per channel and clamped to [0, 1]: a ratio above 1 means the figure made the
    floor BRIGHTER, which it cannot do, so it is sampling noise. Where the lit reference is
    below `eps` the ratio is held at 1 — dividing two near-black pixels turns render noise
    into bright speckle, and a shadow layer that invents light in the dark corners is worse
    than no shadow layer.

    **`eps` is a caller-supplied bound on a module constant and it goes through the home
    that bounds those** (F-efd6b45c, wave 25). `SHADOW_FLOOR_EPS` is owned twenty lines
    above, with its reason; this keyword let any caller replace it, in either direction,
    with no clause at all. MEASURED in this worktree on `580af47`, on a black
    cast-and-lit pair:

    * `eps=0.0` -> the whole ratio plane is **nan**. `np.maximum(lit, 0.0)` is a real zero
      denominator, `0/0` is NaN, `np.clip` passes it through, and `ratio[dark] = 1.0` never
      restores it because `dark = lit < 0.0` is EMPTY. `apply_shadow` then multiplies the
      authored plate by it;
    * `eps=nan` -> **nan** the same way, with no refusal;
    * `eps=inf` and `eps=-1.0` -> returned 1.0 everywhere, the loosening direction admitting
      every pixel to the held-at-unshadowed branch (or none to it), silently.

    The sole production call site is `render_start_frame.py::main`, which passes the default
    and records `"eps": SF.SHADOW_FLOOR_EPS` at :910 — so the freedom bought nothing and
    only the loosening direction was unbounded, the same sentence `parts.py::RIGID_TRANSFORM_FRAC` already
    writes about `RIGID_TRANSFORM_FRAC`, which is why that family has ONE home.

    `parts.tightened` refuses a non-finite, a negative and a raise above the module's own in
    one call. Zero is the tightest legal request THERE and is refused HERE by its own
    clause, because zero is not a tighter floor — it is no floor, and the measured
    consequence is a plate multiplied by NaN.
    """
    eps = tightened(
        "eps", eps, SHADOW_FLOOR_EPS, ShadowError,
        {"gate": None, "andon": "ShadowError",
         "where": "shadow_ratio", "module_eps": SHADOW_FLOOR_EPS,
         "eps_requested": eps})
    if eps == 0.0:
        raise ShadowError(
            f"eps=0.0 is not a tighter shadow floor, it is no floor: the held-at-unshadowed "
            f"branch is keyed on `lit < eps`, which is EMPTY at zero, while the division "
            f"below becomes `cast / np.maximum(lit, 0.0)` — a real zero denominator. "
            f"Measured on a black lit reference: every channel of the returned ratio is "
            f"nan, `np.clip` passes it through, and `apply_shadow` multiplies the authored "
            f"start-frame plate by it. The module's own floor is "
            f"{SHADOW_FLOOR_EPS!r} and its reason is written beside it: dividing two "
            f"near-black values amplifies render noise into a bright speckle",
            {"gate": None, "andon": "ShadowError",
             "clause": "shadow_floor_eps_is_zero", "where": "shadow_ratio",
             "eps": 0.0, "module_eps": SHADOW_FLOOR_EPS})
    cast = srgb_to_linear(cast_srgb)
    lit = srgb_to_linear(lit_srgb)
    dark = lit < float(eps)
    ratio = np.divide(cast, np.maximum(lit, float(eps)))
    ratio = np.clip(ratio, 0.0, 1.0)
    ratio[dark] = 1.0
    return ratio


def apply_shadow(plate_srgb, ratio):
    """Multiply a plate by a shadow ratio, in linear, and hand it back sRGB-encoded.

    The plate arrives encoded (it is a PNG), the multiply belongs in linear, and the result
    has to go back out encoded because that is what the compositor will read it as.
    """
    lin = srgb_to_linear(plate_srgb) * np.clip(np.asarray(ratio, dtype=np.float64), 0.0, 1.0)
    return linear_to_srgb(lin)


def band_source_rows(target_rows, geom):
    """Which rows of the ORIGINAL plate end up inside a visible band of the target frame.

    Only where the authored master is transparent does a plate show at all, so the band is
    the whole of what a plate contributes — and the band is defined on the target frame
    while the picture being chosen is at its own size. Without this map the two are
    different coordinate systems, and "what the band carries" is a claim about the wrong
    pixels.
    """
    y0, y1 = target_rows
    oy, s = geom["crop_offset"][1], geom["scale"]
    return [(y0 + oy) / s, (y1 + oy) / s]


def gate_backdrop(void_vs_plate_255, plate_vs_flat_255, transparent_fraction, why,
                  tol_255, min_separation_255, plate=None, plate_sha256=None,
                  why_flag="--plate-why"):
    """Gate BACKDROP · ANDON — the plate really reached the submitted composite.

    `why_flag` and the four clause words below are `gate_alpha`'s treatment applied to this
    gate's four refusals; see that function for the two findings (F-5f8714c8, F-f7449bc9)
    and the measurement behind them. The flag here is `render_start_frame.py`'s
    `--plate-why`, also `default=None`.

    **The andon goes on the direction the invariant does not bound.** Every other check in
    this module looks at the performer: Gate WHOLE says the body is inside the frame, Gate
    COVERAGE says somebody is in it, Gate ALPHA says the master carries real transparency.
    None of them looks at what fills the transparent part, and that is the whole variable of
    a scene-bearing start frame. If a compositor node fails to wire, if the plate loads at
    the wrong colour space, if a later edit renders the flat-colour path by mistake, the
    file still opens, is still the right size, still contains the whole performer, still has
    healthy coverage — and the run is conditioned on the void the plate was meant to end,
    while the provenance records a plate. That is the exact failure shape THE ALPHA LAW was
    written for, one layer further in.

    Two measured numbers, because one of them alone can be fooled:

    * `void_vs_plate_255` — mean absolute difference, over the master's transparent region,
      between the submitted composite and the plate itself. Near zero when the plate
      arrived.
    * `plate_vs_flat_255` — mean absolute difference, over the same region, between the
      plate and the flat-colour composite this route would otherwise have submitted. This
      is the **vacuity guard**: if a plate is indistinguishable from the flat fallback there,
      then the first number is near zero whether the compositing worked or not, and a green
      verdict would be proving nothing. *A check that cannot fail is not a check*, so this
      raises and says so rather than passing.

    Both are measured quantities, so this function stays free of bpy and of any image
    library and can be tested against every value it can take.

    **Including the value that is not a quantity at all** (F-90122505). Both clauses below
    are one-sided comparisons — `< min_separation_255` and `> tol_255` — and a NaN reads
    False in both: measured 2026-09-04, `gate_backdrop(float('nan'), float('nan'), 0.5,
    'why', tol_255=1.0, min_separation_255=5.0)` returned the verdict "the plate is behind
    the performer: nan/255 from the plate, nan/255 from the flat fallback it replaces".
    Both inputs are means taken over the master's transparent region ONLY, and that region
    is empty in precisely the baked-void case this gate exists to catch, so 0/0 is the
    ordinary way to reach here with a NaN rather than an exotic one. The two tolerances are
    checked as well, because a non-finite bound is a bound nothing can fail.
    """
    ev = {"gate": "BACKDROP", "andon": "BackdropGate",
          "plate": plate, "plate_sha256": plate_sha256}
    for _name, _v, _pos in (("void_vs_plate_255", void_vs_plate_255, False),
                            ("plate_vs_flat_255", plate_vs_flat_255, False),
                            ("transparent_fraction", transparent_fraction, False),
                            ("tol_255", tol_255, False),
                            ("min_separation_255", min_separation_255, False)):
        require_finite(_name, _v, BackdropGate, ev, positive=_pos)
    ev.update({
          "void_vs_plate_255": float(void_vs_plate_255),
          "plate_vs_flat_255": float(plate_vs_flat_255),
          "tol_255": float(tol_255), "min_separation_255": float(min_separation_255),
          "transparent_fraction": float(transparent_fraction), "why": why,
          "measured_over": ("the master's transparent region only — the part of the frame "
                            "the performer and the floor do not occupy")})
    if not why:
        ev["clause"] = "plate_reason_not_given"
        ev["flag"] = why_flag
        raise BackdropGate(
            f"the plate was named but not explained. A backdrop nobody wrote down a reason "
            f"for is indistinguishable from a leftover a year later, which is the failure "
            f"mode THE ALPHA LAW addresses — pass one with {why_flag}=\"...\"", ev)
    if float(transparent_fraction) <= 0.0:
        ev["clause"] = "master_carries_no_transparent_region_for_a_plate"
        raise BackdropGate(
            "the authored master has NO transparent region, so there is nowhere for a plate "
            "to be and nothing for this gate to measure. A green verdict here would be a "
            "check that cannot fail", ev)
    if float(plate_vs_flat_255) < float(min_separation_255):
        ev["clause"] = "plate_indistinguishable_from_the_flat_fallback"
        raise BackdropGate(
            f"the plate and the flat-colour fallback differ by only "
            f"{float(plate_vs_flat_255):.3f}/255 over the transparent region, below the "
            f"{float(min_separation_255)} needed for the check below to mean anything. "
            f"Either this plate is the void it was meant to replace, or the plate never "
            f"loaded — and in both cases a PASS would prove nothing", ev)
    if float(void_vs_plate_255) > float(tol_255):
        ev["clause"] = "submitted_composite_is_not_the_plate"
        raise BackdropGate(
            f"behind the performer the submitted composite differs from the plate by "
            f"{float(void_vs_plate_255):.3f}/255 (tolerance {float(tol_255)}). The image "
            f"about to condition the generation is not the plate this record names", ev)
    ev["verdict"] = (f"the plate is behind the performer: {float(void_vs_plate_255):.3f}/255 "
                     f"from the plate, {float(plate_vs_flat_255):.3f}/255 from the flat "
                     f"fallback it replaces")
    return ev


def _require_finite_cloud(points, where):
    """Validate that every 3D point coordinate in `points` is a finite number."""
    ev = {"gate": "WHOLE", "andon": "StartFrameGate",
          "clause": "point_cloud_not_finite", "where": where}
    out = []
    for i, p in enumerate(points):
        coords = None
        if not isinstance(p, (str, bytes, dict)):
            try:
                coords = tuple(p)
            except TypeError:
                coords = None
        if coords is None or len(coords) < 3:
            require_finite(
                f"point[{i}]", repr(p), StartFrameGate, dict(ev, index=i),
                positive=False)
        out.append(tuple(
            require_finite(
                f"point[{i}][{axis_i}]",
                repr(raw) if isinstance(raw, bool) else raw,
                StartFrameGate, dict(ev, index=i), positive=False)
            for axis_i, raw in enumerate(coords[:3])))
    return out


def framing_cloud(points, cap=1500):
    """Reduce a vertex cloud to at most `cap` points, keeping every axis extreme.

    `framing.solve_camera` projects its whole cloud inside three nested bisections, so a
    40,000-vertex mesh is tens of millions of pure-Python projections. Striding is the
    obvious reduction and the obvious reduction is the dangerous one: a stride can drop the
    single topmost vertex, the solve then fits a figure shorter than the real one, and the
    composition comes out slightly too large with no symptom anywhere.

    So the extremes are carried across the reduction by construction — the six per-axis
    argmin/argmax vertices are always kept. The guarantee is a testable one and it is
    tested: for every axis, `min`/`max` of the result equal `min`/`max` of the input.

    The reduction is deterministic (a fixed stride, then a sorted merge), because a
    composition that changes between two runs of the same tool is not a recipe.
    """
    raw_pts = list(points)
    if not raw_pts:
        raise StartFrameGate(
            f"no vertices to frame (n_points={len(raw_pts)}); a camera solved against nothing "
            f"frames the origin and the render would be of an empty room",
            {"clause": "no_vertices_to_frame",
             "gate": "WHOLE", "andon": "StartFrameGate", "n_points": 0})
    pts = _require_finite_cloud(raw_pts, "framing_cloud")
    if (isinstance(cap, bool) or type(cap).__name__ == "bool_"
            or not isinstance(cap, (int, np.integer))):
        raise StartFrameGate(
            f"cap={cap!r} must be an integer >= 8",
            {"clause": "cap_not_an_integer",
             "gate": "WHOLE", "andon": "StartFrameGate", "cap": repr(cap)})
    cap = int(cap)
    if cap < 8:
        raise StartFrameGate(
            f"cap={cap} is below the floor of 8 needed to retain up to 6 per-axis "
            f"argmin/argmax extreme vertices plus stride samples",
            {"clause": "cap_below_the_bbox_corners",
             "gate": "WHOLE", "andon": "StartFrameGate", "cap": cap})
    if len(pts) <= cap:
        return list(pts)

    keep = set()
    for axis in (0, 1, 2):
        keep.add(min(range(len(pts)), key=lambda i: pts[i][axis]))
        keep.add(max(range(len(pts)), key=lambda i: pts[i][axis]))

    room = cap - len(keep)
    stride = max(1, len(pts) // max(1, room))
    for i in range(0, len(pts), stride):
        if len(keep) >= cap:
            break
        keep.add(i)
    return [pts[i] for i in sorted(keep)]


def silhouette_extent(points, target, radius, azimuth_deg, elevation_deg,
                      lens_mm, sensor_mm, width, height, ortho_scale=None):
    """Unclipped pixel bounds of a projected cloud, plus what fell behind the camera.

    Returns `{x0, x1, y0, y1, n_behind, n_points}` in PIXELS, with values free to be
    negative or larger than the frame — see the module docstring for why that matters.

    A point behind the camera is counted rather than projected: the perspective divide
    mirrors it into frame, so including it would move the bounds to a place the figure
    never occupied. Any point behind the lens is itself a framing failure, so the count is
    reported and the caller's gate raises on it.

    `ortho_scale` is passed straight through to `framing.project_points`: `None` is the
    perspective path this function has always taken, and a scale selects parallel
    projection (S04). The bounds are still measured in pixels of the same frame, so Gate
    WHOLE reads an ortho extent exactly as it reads a perspective one.

    **These bounds are the PROJECTED CLOUD's, not the rendered subject's.** The cloud is
    decimated to `framing_cloud`'s cap, so this is a lower bound on the true silhouette and
    Gate CROP — which measures rendered alpha — is what binds the gap.
    """
    if isinstance(points, np.ndarray):
        if points.ndim == 0:
            pts_raw = [points]
        elif len(points) == 0:
            pts_raw = []
        elif (points.ndim == 2 and points.shape[1] >= 3
              and points.dtype.kind in ("f", "i", "u")
              and np.isfinite(points[:, :3]).all()):
            pts_raw = None
            pts_arr = np.asarray(points[:, :3], dtype=np.float64)
        else:
            pts_raw = points
    else:
        pts_raw = list(points)
    if pts_raw is not None:
        if len(pts_raw) == 0:
            raise StartFrameGate(
                f"no points were given (n_points=0, n_behind=0), so "
                f"there is no silhouette to measure. This is the subject selection "
                f"returning nothing, not a camera pointed the wrong way",
                {"gate": "WHOLE", "andon": "StartFrameGate",
                 "clause": "no_points_given",
                 "n_points": 0, "n_behind": 0})
        pts_arr = np.asarray(_require_finite_cloud(pts_raw, "silhouette_extent"),
                             dtype=np.float64)
    n_points = int(pts_arr.shape[0])
    fx, fy, ok = framing.project_points(
        pts_arr, target, radius, azimuth_deg, elevation_deg,
        lens_mm, sensor_mm, width, height, ortho_scale=ortho_scale)
    behind = int(n_points - np.count_nonzero(ok))
    if behind == n_points:
        raise StartFrameGate(
            f"every one of {n_points} points is behind the camera; there is no "
            f"silhouette to measure", {"gate": "WHOLE", "andon": "StartFrameGate",
             "clause": "every_point_behind_the_camera",
             "n_points": n_points, "n_behind": behind})
    xs_px = fx[ok] * float(width)
    ys_px = fy[ok] * float(height)
    return {"x0": float(np.min(xs_px)), "x1": float(np.max(xs_px)),
            "y0": float(np.min(ys_px)), "y1": float(np.max(ys_px)),
            "n_behind": behind, "n_points": n_points}


def gate_whole(extent, width, height, margin_px):
    """Gate WHOLE · ANDON — the entire silhouette is inside the frame, with margin.

    Raises unless every side clears the border by `margin_px`. Reports the achieved margin
    per side either way, because "it passed" and "it passed by one pixel" are different
    facts about a composition and the second one is a warning.

    **Both sides are measured in the coordinate space `silhouette_extent` produces.** That
    function returns `fx * width` / `fy * height`, so an in-frame point spans the
    continuous range 0..width, not 0..width-1. The far-side margins were computed against
    `width - 1` / `height - 1` - one pixel apart from the near sides - which understated
    the right/bottom clearance by 1 px and made `margins_px` asymmetric for a perfectly
    centred subject. `turnaround.gate_view_crop` keeps `width - 1` because its input is an
    INCLUSIVE integer pixel bbox, which is a different space.

    **It binds on both directions of the same edge.** Too large is the failure this exists
    for (a cropped character conditioning the whole clip); too *small* is not caught here
    and is not silent — the figure's height fraction is reported and the maintainer sees the
    frame. The andon is placed where nothing else looks.

    **A non-finite extent is refused before either direction is asked** (wave 10, rule 4;
    swept here because the rule is about the shape, not about the two functions
    F-90122505 names). `short = {side: m for side, m in ... if m < margin_px}` is EMPTY
    when every margin is a NaN, so an extent that came back non-finite — a degenerate
    camera, a projection through zero — passed this gate with the verdict "whole
    silhouette in frame; smallest margin nan px". `margin_px` is checked too: a
    non-finite border is a border nothing can fail to clear.

    **The sweep stopped two numbers short of its own denominators** (F-cd1cbd18, wave 12).
    Five of the seven numbers were checked; `width` and `height` — which appear in
    `margins_px['right'] = float(width) - extent['x1']`, `margins_px['bottom']`,
    `height_frac` and `width_frac` — were used raw, and the docstring above says the sweep
    was done "because the rule is about the shape, not about the two functions F-90122505
    names". It stopped at the arguments the closed finding happened to name. Measured
    2026-09-04 on an extent that passes at 1024x1024: `gate_whole(ext, nan, 1024, 16.0)`
    RETURNED "whole silhouette in frame; smallest margin 100.0 px" with
    `margins_px['right'] = nan` and `width_frac = nan`; `inf` returned PASS with
    `right: inf`; `gate_whole(ext, 1024, 0, 16.0)` raised a bare `ZeroDivisionError` from
    inside the gate, which the halt contract records as an unhandled error at exit 1 rather
    than as a refusal at exit 2. Both are now checked with the DEFAULT `positive=True`: a
    resolution cannot be zero or negative, and this frame IS the conditioning image for a
    whole generation, so a PASS beside a measurement that is not a number certifies
    nothing.

    **The parser half is CLOSED, and this paragraph said otherwise in the present tense**
    (F-dc4cf57e, corrected 2026-09-04). It read: "`tools/render_start_frame.py:142-143`
    declares `--width`/`--height` as `type=int` with no positivity bound — the parser half
    is filed for that domain". Both halves are false on the merged tree. The anchor had
    drifted onto a docstring line about the render engine, and the bound EXISTS:
    `tools/render_start_frame.py::require_frame_size` refuses a `--width`/`--height` that is
    not a positive int (`not isinstance(v, int) or isinstance(v, bool) or v <= 0`), added in
    wave 12 as F-34a858f5. What is still true is the part worth keeping: this gate refuses
    regardless of who calls it, because a gate that trusts its caller's parser is a gate
    with a skip flag one import away.
    """
    def _no_bool(val):
        return repr(val) if isinstance(val, bool) or type(val).__name__ == "bool_" else val

    ev = {
        "gate": "WHOLE", "andon": "StartFrameGate",
        "margin_px": _no_bool(margin_px),
        "resolution": [_no_bool(width), _no_bool(height)],
    }
    required_extent_keys = ("x0", "x1", "y0", "y1")
    missing_extent_keys = (
        [k for k in required_extent_keys if k not in extent]
        if isinstance(extent, dict) else list(required_extent_keys)
    )
    if not isinstance(extent, dict) or missing_extent_keys:
        if not isinstance(extent, dict):
            bbox_hint = (
                " (got a 4-element sequence; pass a silhouette_extent dict "
                "{x0, x1, y0, y1, n_points, n_behind}, or use turnaround.gate_view_crop "
                "for integer pixel bboxes)"
                if isinstance(extent, (tuple, list)) and len(extent) == 4 else ""
            )
            ext_msg = (
                f"gate_whole expects a silhouette_extent dict with keys "
                f"{list(required_extent_keys)}, got {type(extent).__name__}{bbox_hint}"
            )
        else:
            ext_msg = (
                f"gate_whole silhouette_extent dict is missing required key(s) "
                f"{missing_extent_keys}; expected {list(required_extent_keys)}"
            )
        raise StartFrameGate(
            ext_msg,
            {"gate": "WHOLE", "andon": "StartFrameGate",
             "clause": "extent_not_a_bounds_dict",
             "got_type": type(extent).__name__,
             "missing": missing_extent_keys,
             "margin_px": _no_bool(margin_px),
             "resolution": [_no_bool(width), _no_bool(height)]})
    for _side in ("x0", "x1", "y0", "y1"):
        require_finite("extent_" + _side, _no_bool(extent[_side]), StartFrameGate, ev,
                       positive=False)
    require_finite("margin_px", _no_bool(margin_px), StartFrameGate, ev, positive=False)
    require_finite("width", _no_bool(width), StartFrameGate, ev)
    require_finite("height", _no_bool(height), StartFrameGate, ev)
    ev.update({
        "extent_px": {k: extent[k] for k in ("x0", "x1", "y0", "y1")},
        "n_points": extent.get("n_points"), "n_behind": extent.get("n_behind"),
        "margins_px": {
            "left": extent["x0"], "right": float(width) - extent["x1"],
            "top": extent["y0"], "bottom": float(height) - extent["y1"]},
        "height_frac": (extent["y1"] - extent["y0"]) / float(height),
        "width_frac": (extent["x1"] - extent["x0"]) / float(width),
    })
    # `n_points` rode the evidence and gated nothing (F-3bc3659d): the clause below reads
    # `n_behind` and an extent dict built with zero points would have reached a PASS —
    # bounds over an empty cloud, certified as a whole silhouette. `silhouette_extent`
    # cannot produce one today, which is exactly why the andon goes here: the direction
    # the invariant does not bound.
    if not extent.get("n_points"):
        ev["clause"] = "extent_over_zero_points"
        raise StartFrameGate(
            f"the extent reports {extent.get('n_points')!r} silhouette point(s), so its "
            f"bounds describe nothing and a PASS would certify that nothing is whole and "
            f"inside the frame", ev)
    if extent.get("n_behind"):
        ev["clause"] = "points_behind_the_camera"
        raise StartFrameGate(
            f"{extent['n_behind']} of {extent['n_points']} silhouette points are behind "
            f"the camera; the perspective divide mirrors those into frame, so any bounds "
            f"computed with them would describe a place the figure never was", ev)

    short = {side: m for side, m in ev["margins_px"].items() if m < margin_px}
    if short:
        ev["clause"] = "silhouette_does_not_clear_the_border"
        raise StartFrameGate(
            "the performer's silhouette does not clear the frame border by "
            f"{margin_px} px on: "
            + ", ".join(f"{side} ({m:.1f} px)" for side, m in sorted(short.items()))
            + ". This frame IS the conditioning image, so a body cut by the border is a "
              "cut body for the whole generation — and every downstream check passes on "
              "it: the file is the right size, the render is not empty, the coverage "
              "fraction is healthy and Gate L only asks whether the frame is legal",
            ev)
    ev["verdict"] = ("whole silhouette in frame; smallest margin "
                     f"{min(ev['margins_px'].values()):.1f} px")
    return ev


def mask_bbox(mask_rows):
    """Inclusive `(x0, y0, x1, y1)` of a boolean row-major mask, or None if empty.

    Kept here rather than inlined in the tool so the tool's own measurement of what it
    rendered is testable without Blender, which is the only way the empty case — the
    render nobody is in — gets exercised at all.
    """
    xs0 = ys0 = None
    xs1 = ys1 = -1
    for y, row in enumerate(mask_rows):
        hit = [x for x, v in enumerate(row) if v]
        if not hit:
            continue
        lo, hi = hit[0], hit[-1]
        xs0 = lo if xs0 is None else min(xs0, lo)
        xs1 = max(xs1, hi)
        ys0 = y if ys0 is None else ys0
        ys1 = y
    if xs0 is None:
        return None
    return (xs0, ys0, xs1, ys1)
