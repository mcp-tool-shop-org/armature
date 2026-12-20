import type { DefaultSiteConfig } from '@mcptoolshop/site-theme';

export const basePath = import.meta.env.BASE_URL.endsWith('/')
  ? import.meta.env.BASE_URL
  : `${import.meta.env.BASE_URL}/`;

/** Prefix an internal site path with Astro's configured base path. */
export function withBase(path = ''): string {
  return `${basePath}${path.replace(/^\/+/, '')}`;
}

// Every claim on this page traces to docs/research-grounding.md, docs/license-map.md,
// docs/ROADMAP.md or README.md in this repo — or it says plainly that it has not been
// measured.

export const config: DefaultSiteConfig = {
  template: 'default',
  title: 'armature — You block the shot. The model shoots it.',
  description:
    'Image-to-video with a GLB instead of an image. Spatial previz, control sequences, and gates for video diffusion across film, cutscenes, character performance, and any shot at all — every instrument refuses by name.',
  logoBadge: 'AR',
  brandName: 'armature',
  repoUrl: 'https://github.com/mcp-tool-shop-org/armature',
  packageUrl: 'https://pypi.org/project/armature-studio/',
  packageLabel: 'PyPI · armature-studio',
  footerText:
    'MIT Licensed — built by <a href="https://mcp-tool-shop.github.io/" style="color:var(--color-muted);text-decoration:underline">MCP Tool Shop</a>. Founded 2026-08-10; the record is the repo’s docs tree.',

  hero: {
    badge: 'v0.8.0 · 14 experiments closed · 8,615+ tests',
    headline: 'armature —',
    headlineAccent: 'You block the shot. The model shoots it.',
    description:
      'Image-to-video with a GLB instead of an image. Spatial previz, control sequences, and gates for video diffusion across film, cutscenes, character performance, and any shot at all. A game is one consumer, never the boundary.',
    primaryCta: { href: '#where-this-is', label: 'Where this actually is' },
    secondaryCta: { href: withBase('handbook/'), label: 'Read the handbook' },
    previews: [
      { label: 'PyPI · armature-studio', code: 'pip install armature-studio' },
      { label: 'npm launcher', code: 'npm install -g @mcptoolshop/armature-studio' },
      { label: 'Verify install', code: 'armature check' },
    ],
  },

  sections: [
    {
      kind: 'features',
      id: 'the-problem',
      title: 'The problem',
      features: [
        {
          title: 'A video model gives you what no renderer can',
          desc: 'Motion, light, weight, the way a coat swings and a face catches a lamp. That is the expensive half of animation, and a video model produces it directly.',
        },
        {
          title: 'It cannot be told who is on screen',
          desc: 'Or where they are standing. Prompt a character and you get a character; prompt again and you get a different one. There is no handle for this person, here, facing that way, in frame 47.',
        },
        {
          title: 'armature is the handle',
          desc: 'The previz scene is ground truth. A canonical mesh is staged and animated, and the render becomes a per-frame control sequence the video model works inside. Fourteen experiments in, the idea holds at product level — and every claim behind that sentence traces to a numbered experiment in the repo.',
        },
      ],
    },

    {
      kind: 'features',
      id: 'how-it-works',
      title: 'How it works',
      subtitle:
        'Three steps. Structure comes from geometry you own; life comes from the model.',
      features: [
        {
          title: '1 — Stage',
          desc: 'A canonical GLB mesh is staged, posed, animated, and framed in headless Blender. You block the shot — position, motion, and camera — for film, cutscenes, character performance, or any shot at all.',
        },
        {
          title: '2 — Render the control sequence',
          desc: 'Per-frame control channels come out of the staged scene — depth, normal, mask, edge, and optionally a skeleton drawn from bone transforms that are already known. Rendered from geometry, never estimated from footage.',
        },
        {
          title: '3 — Generate inside the structure',
          desc: 'The control sequence and a reference stack go to a video model, which generates within them. Identity is meant to be a named, versioned thing that rides in the prompt and the references — not an accident of a lucky frame.',
        },
      ],
    },

    {
      kind: 'features',
      id: 'external-handoff',
      title: 'External GLB rigs & C1 creature arcs (v0.7.0–v0.8.0)',
      subtitle:
        'Zero-bpy inspection, safe container adaptation, and C1-continuous motion trajectories connecting facet v0.11.0 assets straight into Blender 5.2.6 LTS staging.',
      features: [
        {
          title: 'Multi-limb, hero & socket inspection',
          desc: 'armature_core.external_rig inspects and adapts creature_multi_limb (arachnid, serpentine, multi_arm, tentacled), armature_sitelist (30 phalanges, jaw, eye sockets, 6 morph targets), and socket_asset GLBs (ships and rigid wearables) without modifying geometry.',
        },
        {
          title: 'Byte-identical BIN & padding guards',
          desc: 'adapt_rigged_glb enforces BIN SHA-256 immutability (ExternalRigError bin_sha256_mismatch) and 4-byte 0x20 JSON chunk padding, measured live in Gate C3 on 39-joint arachnid and 52-joint hero captain assets.',
        },
        {
          title: 'Eight C1-continuous arc presets',
          desc: 'armature_core.creature_arc provides idle_breathe, head_look_greet, creature_roar_tail_sweep, wing_flare_hover, serpentine_slither, arachnid_skitter, multi_arm_guard, and ship_gentle_roll — returning smoothly to origin with zero NaN matrices in Blender 5.2.6 LTS.',
        },
      ],
    },

    {
      kind: 'data-table',
      id: 'where-this-is',
      title: 'Where this is',
      subtitle:
        'armature was founded on 2026-08-10. The thesis it exists to test — does a CG-rendered control sequence hold a character through a video model — is now measured at product level across fourteen closed experiments (E01–E14, with E05 withdrawn un-run on a falsified premise), judged by the maintainer’s eye, and a negative result remains a full success here. The counters below are dated; README.md in the repo carries the live ones.',
      columns: ['Counter', 'As of v0.8.0'],
      rows: [
        [
          'Experiments',
          '14 closed (one more withdrawn un-run on a falsified premise); E13 ran its full arc — dispatch, zero-spend halt, repair, re-arm, four generations, close — inside 2026-08-13, and E14, the LoRA scene-lever bake-off, closed behind it the same date: both style LoRAs bind on the derivative weights, the character holds on technically_color and fails on the photo-real pair, at zero partner credits',
        ],
        [
          'Routes',
          'Three, measured: driven (rig-rendered pose → Animate; proven at shot level, parked, licence-clear for its unpark), free (authored start frame → camera tier at the 6.0 / uni_pc baseline, its LoRA scene-lever priced live by E14), composed (authored references into a hosted identity-lock tier — graduated by E13)',
        ],
        [
          'Spend',
          'Founding arc: 22 probes at 4 credits each; the E08–E12 arc metered 0 at every submission (GPU-hour billing) under per-experiment ceilings; E13’s four generations are the repo’s first partner-credit spend, inside their pre-stated bracket; E14’s two metered 0 partner credits at a ceiling reached exactly',
        ],
        [
          'License map',
          'Every adopted dependency carries a retrieved licence document; UNVERIFIED is treated as NO; third-party-tier routes carry per-route disclosure (ruled 2026-08-12)',
        ],
        [
          'Research grounding',
          '24 findings; 34 of 34 citations resolved against a retrieval oracle, zero fabricated',
        ],
        [
          'The founding thesis',
          'MEASURED — identity holds driven (E08), unanchored (E11), and through a hosted human-trained tier fed only authored references (E13); the camera obeys authored control to one pixel (E11); a handed world holds on two seeds (E12); reference grounds steer model-decided worlds (E13)',
        ],
        [
          'What exists today',
          'v0.8.0 — armature_core on PyPI (armature-studio) and npm (@mcptoolshop/armature-studio, a zero-dependency launcher forwarding to Python with --launcher-json), the 11-subcommand installed CLI (check, modules, where, gates, canon, verify, spec, donor, weights, shot, routes), external multi-limb/exotic/hero/socket GLB rig ingestion (external_rig) and C1 creature/ship motion arcs (creature_arc), the three measured routes, the 80-tool tools/ shelf (58 plain-CPython tools — 58/58 on run_tool_main — plus 22 Blender-reaching tools: 21 top-level bpy scripts and stage_render.py, with all 80 serving --help/-h), shotdiag / measure_shot / measure_weights diagnostics (Gate MEASURE_WEIGHT), structured CONDITIONAL rulings, the spend and routing gates (Gate CANON via canon_spend, Gate SUBMIT via build_submit_payload.py, Gate UPLOAD via build_uploads_payload.py, and Gate ROUTES via build_routes_payload.py), cross-platform verify.py and curl resolution, Python/Atheris fuzz/ corpus, OpenSSF Scorecard and Best Practices (#17830) / OSPS evidence map, the licence map, the experiment record E01–E14, and this page',
        ],
        [
          'Health & feature passes',
          'v0.4.0 closed 28 dogfood-swarm waves (2026-09-03 → 09-06: 832 findings fixed, one strict-JSON halt contract, 7,538 tests); v0.5.0 (2026-09-07) landed Stage D visual polish and the feature pass (8,051 passed / 59 skipped at the v0.5.0 tag); v0.6.0 (2026-12-04) folds post-v0.5.0 shot diagnostics, structured CONDITIONAL rulings, upload/route dispatchers, a 16-wave Stages A–D health pass (207 findings fixed), and 15 Law-8 features (8,602 passing tests, identical under -O); v0.6.1 (2026-12-08) added Python/Atheris fuzz/ harnesses and OpenSSF Scorecard (#17830); v0.6.2 (2026-12-19) adds cross-platform curl resolution, stdlib verify.py, GOVERNANCE.md / CODE_OF_CONDUCT.md, 80% CI coverage ratchet, and front-door parity tests (8,631 passed, 78 skipped, 83.01% line coverage); v0.7.0 (2026-12-19) adds external multi-limb GLB rig ingestion (external_rig) and C1 creature motion arcs (creature_arc) (8,591 passed / 132 skipped in Linux CI, 83.15% line coverage); v0.8.0 (2026-12-20) adds exotic subtypes, 30-phalange/face/morph inspection, socket-asset support, BIN SHA-256 guards, and four C1 exotic/ship presets (8,615 passed / 132 skipped in Linux CI, 83.23% line coverage; 1,117 passed / 8 skipped under -O)',
        ],
      ],
    },

    {
      kind: 'features',
      id: 'established',
      title: 'What is already established',
      subtitle:
        'Three things here are evidenced. None of them was measured in this repo — they were measured elsewhere and retrieved, and that is exactly why they are the only things stated as fact.',
      features: [
        {
          title: 'The closest published precedent',
          desc: 'Champ (Zhu et al. 2024, arXiv:2403.14781) compared dense 3D-parametric guidance — depth, normal and semantic maps rendered from a posed body model — against a 2D skeleton alone. FVD 192.34 to 170.20, SSIM 0.672 to 0.773, LPIPS 0.296 to 0.235. Dropping the skeleton entirely still beat skeleton-only on FVD, at 184.24. That is armature’s thesis, measured by someone else, on someone else’s subject matter.',
        },
        {
          title: 'The licensing finding',
          desc: 'OpenPose — the most widely used pose extractor in the ControlNet ecosystem — is CMU non-commercial, and is banned here. Depth Anything V2 Small is Apache 2.0 while Large is CC-BY-NC: same family, same page layout, different licence. Rendering control from geometry removes that entire tier by construction rather than by substitution.',
        },
        {
          title: 'What nobody has measured',
          desc: 'No quantitative curve exists anywhere for control strength against identity drift. No study compares per-character LoRA against zero-shot conditioning on stylized game art. No head-to-head of depth versus pose versus segmentation on one identity metric. Those gaps are why this repo has an experiment arc instead of a feature list.',
        },
      ],
    },

    {
      kind: 'data-table',
      id: 'how-this-repo-works',
      title: 'How this repo works',
      subtitle:
        'Three roles, and the separation is the point: the session that designs an experiment does not grade its results, and the session that runs it does not decide their meaning. Every non-trivial change runs as a numbered experiment — spec written before the work, report written after, advisor ruling last. Metrics are diagnostics; the maintainer’s eye is the judge.',
      columns: ['Role', 'Does', 'Must not'],
      rows: [
        ['Maintainer', 'Sets direction; judges every artifact by eye', '—'],
        [
          'Advisor',
          'Writes specs, rules on reports, folds findings into the repo',
          'Execute, or grade its own rulings',
        ],
        [
          'Executor',
          'Runs the spec, measures, reports evidence',
          'Decide what results mean, or judge quality',
        ],
      ],
    },
  ],
};
