# Wan 2.1 prompt guide — distilled notes (secondary rendition)

> [!NOTE]
> **Superseded as the primary video-prompting reference, 2026-08-12 (same day):** the
> official-docs translation landed in
> [wan-video-prompt-guide-notes.md](wan-video-prompt-guide-notes.md). This rendition stays
> for its fuller camera/atmosphere/style vocabulary.

**Provenance.** Retrieved by the maintainer on 2026-08-12 as a local text export
(`Wan 2.1 Prompt Guide.txt`) of a web rendition titled "Wan 2.1 Prompt Guide (Official
Reference)" — byline "Wan AI Team", page-dated 2025-03-19, self-linking to a `wan2-2`
site path. This is **not** the official DingTalk guide; the earlier direct retrieval
attempt hit a JS-rendered page, and the English translation of the official DingTalk
guide subsequently landed in [`docs/wan-video-prompt-guide-notes.md`](wan-video-prompt-guide-notes.md)
on 2026-08-12. Treat everything below as a secondary source's account, distilled in our own words.

**Version scope.** Written for Wan 2.1. Our routes run Wan 2.2-family tiers. Per the
posture's dated-field-check rule, every technique here is **ADVISORY until measured on
the tier that would use it**. Nothing below is a measured armature result.

## The formula family (as the rendition states it)

- **Basic:** `Subject + Scene + Motion`.
- **Advanced:** `Subject(+description) + Scene(+description) + Motion(+description) +
  Camera Language + Atmosphere + Styling`.
- **Camera-led:** for camera-driven shots, the camera-movement description moves to the
  **front** of the prompt, ahead of subject and scene.
- **Transformation:** `Subject A(+state) + transformation process + Subject B(+state) +
  scene / motion / camera / atmosphere / styling`.
- The rendition's own claim (theirs, unmeasured here): the more complete, precise, and
  detailed the prompt, the closer the output tracks intent.

## The dimension vocabulary

- **Shot types:** extreme close-up · close-up · medium shot · long shot · bird's-eye.
- **Angles:** low angle · overhead · first-person / FPV drone.
- **Lenses:** fisheye · wide angle.
- **Camera moves:** dolly in · dolly out · pan · tracking shot · orbit.
- **Speed:** slow motion · fast motion · time-lapse.
- **Atmosphere / style:** single-phrase mood anchors (vibrant, mysterious, lonely,
  tense, majestic) and style anchors (cyberpunk, wasteland, line-art, felt, pixel,
  named-painter styles), used as dedicated prompt slots.

## Techniques the rendition carries

- **Layered prompts:** a primary clause plus secondary layers (background actors
  reacting, the scene evolving, day turning to night).
- **Emotion as visual behavior:** moods written as what is seen (falling leaves, golden
  light), not abstractions.
- **A narrative arc inside one clip:** beginning, middle, end written into the prompt.

## Untested connections to the measured record (each needs its own arm before use)

- E11 wave 1 measured an **uncommanded push-in** on the plain tier. The camera-language
  slot suggests the cheap prompt-side probe: an explicit static-camera clause.
  **UNTESTED.**
- The camera-led ordering rhymes with consult #7's narration shelf (beats → camera →
  chaining → area-scheduling). Any test of it belongs to that shelf's recorded order.
  **UNTESTED.**
- Our submitted prompts already carry subject + scene + motion implicitly; the delta
  this rendition names is the **explicit camera clause and atmosphere slot**.
  **UNTESTED.**

## Source quality note

Sections 3.6–5.x of the export are generic filler (feedback surveys, collaboration
advice, community workshops) with no operative prompting content — recorded here so
nobody re-mines them.
