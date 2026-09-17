# Anything World Model Prep

This repository contains a Codex skill and Blender scripts for Anything World model preparation.

The skill checks a model before an Animate Anything upload. It can also clean, export, and verify a static mesh.

The tools keep the source model unchanged. They write repaired files, reports, and previews to new paths.

## Main checks

- Find open edges, nonmanifold geometry, loose vertices, and degenerate faces.
- Compare raw geometry with a diagnostic welded copy.
- Find separate mesh parts and nonadjacent triangle intersections.
- Check optional symmetry and grounded foot regions.
- Check UV coverage, overlap, and zero-area UV triangles.
- Count the vertices in the exported GLB data.
- Check embedded textures in isolated FBX, GLB, and BLEND imports.
- Compare an embedded texture with an expected SHA-256 value.

These checks do not prove that Anything World will make a correct rig. Review the pose, anatomy, materials, and cloud result.

## Requirements

- Blender with background Python support.
- A Codex installation or another tool that supports `SKILL.md` skills.
- `uv` and `xatlas` for the optional cockroach UV recipe.

The scripts were tested with Blender 5.2.0 LTS on Windows.

## Install the skill

1. Clone this repository into your Codex skills directory.

   ```powershell
   git clone https://github.com/EriaWalker/anything-world-model-prep.git "$env:CODEX_HOME\skills\anything-world-model-prep"
   ```

2. Start a new Codex task.

3. Ask Codex to use `$anything-world-model-prep` on a model.

Read [SKILL.md](SKILL.md) for the full agent workflow.

## Run a local audit

Run the script in a separate Blender process. Do not run it in a live Blender session.

```powershell
$blenderExe = 'D:\blender\blender.exe'
$tool = '.\scripts\aw_blender.py'

& $blenderExe --background --factory-startup --python-exit-code 1 `
  --python $tool -- audit `
  --input 'D:\models\creature.blend' `
  --report 'D:\models\checks\before.json'
```

Use `--python-exit-code 1`. This option makes Blender return a failure code after a Python error.

See [references/workflow.md](references/workflow.md) for clean, export, verify, preview, and UV commands.

## Safety limits

The generic `clean` command does not delete small parts. It does not fill all holes or apply voxel remeshing.

The cockroach recipe contains asset-specific dimensions and thresholds. Do not use it as a generic repair command.

The skill does not upload a model. It does not call the Anything World API or use a cloud generation quota.

## Validation

The synthetic Blender test suite contains nine tests. It covers geometry faults, UV faults, overwrite protection, export, and isolated imports.

The repository also documents one real cockroach repair case. The model and its textures are not part of this repository.

Read [references/validation.md](references/validation.md) for the tested scope and known limits.

## Anything World documentation

- [Prepare a 3D model](https://anything-world.gitbook.io/anything-world/api/preparing-your-3d-model)
- [Get the best results](https://anything-world.gitbook.io/anything-world/quickstart/animate-anything-quickstart/getting-the-best-possible-results-for-your-model)
- [Check current system constraints](https://app.anything.world/animation-rigging/system-constraints)
