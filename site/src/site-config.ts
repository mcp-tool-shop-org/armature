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
  handbookUrl: withBase('handbook/'),
  packageUrl: 'https://pypi.org/project/armature-studio/',
  packageLabel: 'PyPI · armature-studio',
  footerText:
    'MIT Licensed — built by <a href="https://mcp-tool-shop.github.io/" class="site-footer-link">MCP Tool Shop</a>. Founded 2026-08-10; the record is the repo’s docs tree.',

  hero: {
    badge: 'v0.12.1 · 14 experiments closed · 60 core modules · 19 CLI commands',
    headline: 'armature —',
    headlineAccent: 'You block the shot. The model shoots it.',
    description:
      'Image-to-video with a GLB instead of an image. Spatial previz, control sequences, and gates for video diffusion across film, cutscenes, character performance, and any shot at all. A game is one consumer, never the boundary.',
    primaryCta: { href: '#quickstart', label: 'First shot in 3 commands' },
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
      title: 'External rigs, grasp, zero-clip IK, Wan 2.2 local mocap & procedural motion (v0.7.0–v0.12.1)',
      subtitle:
        'Zero-bpy inspection, closed-form grasp, zero-clip auditing, local Wan 2.2 mocap, .pmbank canons, and symbolic SO(3) procedural motion distillation connecting facet assets straight into Blender 5.2 LTS and game engines.',
      features: [
        {
          title: 'Multi-limb, hero, rig-audit & zero-clip scanning',
          desc: 'external_rig, rig_audit, pose_check, and glb_clip_scanner inspect and stress-test multi-limb creatures, 30-phalange heroes, and deformed LBS triangle/floor intersections with BIN SHA-256 immutability and zero NaN matrices.',
        },
        {
          title: 'Closed-form 5-finger grasp, self-collision IK & garment drape',
          desc: 'grasp.py enforces 6 mm double-wall hand skinning and cylindrical phalanx wrapping (654/654 exact 2H HEMA frames, 0.0005 mm pommel lock), self_collision_ik.py adds parallel-leaf arm twist and rigid armor purification, garment_sim.py compiles 24-bone Verlet coats with VRMC_springBone export, and foot_head_stabilizer.py compiles 3-rocker boots.',
        },
        {
          title: 'Wan 2.2 local mocap, Review Desk & multi-morphology .pmbank math',
          desc: 'wan22_local_driver.py emits Split-Expert Wan 2.2 A14B graphs (4n+1 frames), mocap_quality_gate.py, arachnid_mocap.py, and multimorph_mocap.py compile geodesic rigs and synthesize humanoid (1,584 B), arachnid (1,052 B), quadruped (1,280 B), serpent (1,184 B), and winged-biped (1,408 B) .pmbank clips, and review_desk.py serves localhost MP4 review.',
        },
      ],
    },

    {
      kind: 'data-table',
      id: 'where-this-is',
      title: 'Where this is',
      subtitle:
        'armature was founded on 2026-08-10. The thesis it exists to test — does a CG-rendered control sequence hold a character through a video model — is now measured at product level across fourteen closed experiments (E01–E14, with E05 withdrawn un-run on a falsified premise), judged by the maintainer’s eye, and a negative result remains a full success here. The counters below are dated; README.md in the repo carries the live ones.',
      columns: ['Counter', 'As of v0.12.1'],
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
          'v0.12.1 ships armature_core on PyPI (armature-studio) and npm (@mcptoolshop/armature-studio launcher with --launcher-json), exposing a 19-subcommand CLI over 60 SURFACE modules (59 pure CPython + blender_scene; 61 total in armature_core including cli.py) and an 80-tool tools/ shelf. Recent releases cover CWE-502 pickle-free SOMA77 .npz loading, Review Desk GET Host-header protection and stat-cached media allowlists, cKDTree + lazy AABB clip scanning, procedural (symbolic SO(3) motion distillation & CUBICSPLINE compilation under Gate PROCEDURAL), pmbank_inspect, multimorph_mocap, garment_sim, glb_clip_scanner, self_collision_ik, foot_head_stabilizer, mocap_quality_gate, wan22_local_driver, arachnid_mocap, and review_desk alongside external_rig, creature_arc, grasp, shotdiag, and the spend/routing/licence gates. See handbook/cli-and-workflow/ for the complete command and module reference.',
        ],
        [
          'Health & feature passes',
          'The suite progressed from v0.4.0 (28 dogfood-swarm waves, 832 findings fixed, 7,538 tests) through v0.6.0–v0.12.0 (shot diagnostics, 16-wave health pass, fuzz/ corpus, OpenSSF Scorecard #17830, external GLB ingestion, weapon grasp, Wan 2.2 local driver, arachnid & multi-morphology mocap, garment_sim, glb_clip_scanner, self_collision_ik, and Arc 0 + Arc 1 symbolic SO(3) procedural motion distillation). v0.12.1 hardens SOMA77 .npz loading (allow_pickle=False) and Review Desk loopback Host checks, accelerates Review Desk & Clip Scanner hot paths, and parallelizes CI with pytest-xdist + Astro site verification (8,772 passed, 85.89% coverage). See handbook/roadmap/ for the full per-version ledger.',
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
