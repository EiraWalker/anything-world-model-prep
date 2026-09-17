"""Local, non-overwriting Anything World preparation helpers. Run in background Blender."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile

import bpy
import bmesh
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree


def fresh_file(path):
    path = Path(path).resolve()
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def write_json(path, data):
    path = fresh_file(path)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)


def file_info(path):
    path = Path(path)
    return {'path': str(path.resolve()), 'bytes': path.stat().st_size,
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def load_model(path):
    path = Path(path).resolve(strict=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    suffix = path.suffix.lower()
    if suffix == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False)
    elif suffix == '.fbx':
        bpy.ops.import_scene.fbx(filepath=str(path), use_image_search=False)
    elif suffix in ('.glb', '.gltf'):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == '.obj':
        bpy.ops.wm.obj_import(filepath=str(path))
    else:
        raise ValueError('Supported local inputs: .blend, .fbx, .glb, .gltf, .obj')
    bpy.context.view_layer.update()


def meshes(name=None):
    found = [o for o in bpy.context.scene.objects if o.type == 'MESH' and (name is None or o.name == name)]
    if not found:
        raise ValueError(f'No mesh matches {name!r}')
    return found


def groups(bm, allowed=None):
    todo = set(bm.verts if allowed is None else allowed)
    result = []
    while todo:
        seed = todo.pop()
        group, stack = [seed], [seed]
        while stack:
            for edge in stack.pop().link_edges:
                for v in edge.verts:
                    if v in todo:
                        todo.remove(v)
                        group.append(v)
                        stack.append(v)
        result.append(group)
    return sorted(result, key=len, reverse=True)


def topology(bm):
    parts = groups(bm)
    return dict(vertices=len(bm.verts), faces=len(bm.faces),
                triangles=sum(len(f.verts)-2 for f in bm.faces), components=len(parts),
                component_sizes=[len(g) for g in parts],
                boundary_edges=sum(e.is_boundary for e in bm.edges),
                nonmanifold_edges=sum(not e.is_manifold for e in bm.edges),
                nonmanifold_vertices=sum(not v.is_manifold for v in bm.verts),
                inconsistent_edges=sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
                wire_edges=sum(e.is_wire for e in bm.edges),
                loose_vertices=sum(not v.link_edges for v in bm.verts),
                degenerate_faces=sum(f.calc_area() < 1e-12 for f in bm.faces),
                signed_volume=bm.calc_volume(signed=True),
                bounds_min=[min((v.co[i] for v in bm.verts), default=0) for i in range(3)],
                bounds_max=[max((v.co[i] for v in bm.verts), default=0) for i in range(3)])


def image_records(obj):
    result = []
    for mat in obj.data.materials:
        if not mat or not mat.use_nodes:
            continue
        for node in mat.node_tree.nodes:
            if node.type != 'TEX_IMAGE' or not node.image:
                continue
            im = node.image
            result.append({'name': im.name, 'material': mat.name, 'size': list(im.size),
                           'packed': bool(im.packed_file), 'linked': bool(node.outputs['Color'].is_linked or node.outputs['Alpha'].is_linked),
                           'sha256': hashlib.sha256(im.packed_file.data).hexdigest() if im.packed_file else None})
    return result


def uv_coverage(mesh, resolution):
    import numpy as np
    if not mesh.uv_layers.active:
        return None
    mesh.calc_loop_triangles()
    uv = mesh.uv_layers.active.data
    coverage = np.zeros((resolution, resolution), np.uint32)
    degenerate = outside = 0
    for tri in mesh.loop_triangles:
        q = np.array([uv[i].uv[:] for i in tri.loops], dtype=float)
        outside += int(bool(((q < 0) | (q > 1)).any()))
        q *= resolution
        x0, y0 = np.maximum(0, np.floor(q.min(axis=0)).astype(int))
        x1, y1 = np.minimum(resolution-1, np.ceil(q.max(axis=0)).astype(int))
        den = (q[1, 1]-q[2, 1])*(q[0, 0]-q[2, 0])+(q[2, 0]-q[1, 0])*(q[0, 1]-q[2, 1])
        if abs(den) < 1e-15:
            degenerate += 1
            continue
        if x1 < x0 or y1 < y0:
            continue
        xx, yy = np.meshgrid(np.arange(x0, x1+1)+.5, np.arange(y0, y1+1)+.5)
        aa = ((q[1, 1]-q[2, 1])*(xx-q[2, 0])+(q[2, 0]-q[1, 0])*(yy-q[2, 1]))/den
        bb = ((q[2, 1]-q[0, 1])*(xx-q[2, 0])+(q[0, 0]-q[2, 0])*(yy-q[2, 1]))/den
        coverage[y0:y1+1, x0:x1+1] += (aa > 1e-5) & (bb > 1e-5) & (aa+bb < 1-1e-5)
    return {'resolution': resolution, 'covered_pixels': int((coverage > 0).sum()),
            'overlapping_pixels': int((coverage > 1).sum()), 'degenerate_uv_triangles': degenerate,
            'out_of_unit_square_triangles': outside, 'method': 'pixel_centers_not_subpixel_proof'}


def audit_object(obj, args):
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.transform(obj.matrix_world)
        raw = topology(bm)
        if args.weld_distance:
            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=args.weld_distance)
        welded = topology(bm)
        result = {'name': obj.name, 'raw': raw, 'diagnostic_welded': welded,
                  'weld_distance': args.weld_distance, 'images': image_records(obj),
                  'uv_layers': [u.name for u in obj.data.uv_layers],
                  'modifiers': [m.type for m in obj.modifiers], 'shape_keys': bool(obj.data.shape_keys)}
        if args.symmetry_axis and bm.verts:
            index = 'XYZ'.index(args.symmetry_axis)
            kd = KDTree(len(bm.verts))
            for i, v in enumerate(bm.verts):
                kd.insert(v.co, i)
            kd.balance()
            errors = []
            for v in bm.verts:
                point = v.co.copy()
                point[index] = 2*args.symmetry_plane-point[index]
                errors.append(kd.find(point)[2])
            result['symmetry_max'] = max(errors)
        if args.foot_band is not None:
            feet = groups(bm, [v for v in bm.verts if v.co.z < args.foot_band])
            result['foot_candidates'] = [dict(vertices=len(g), min_z=min(v.co.z for v in g)) for g in feet if len(g) >= args.foot_min_vertices]
        bmesh.ops.triangulate(bm, faces=list(bm.faces))
        bm.faces.ensure_lookup_table()
        bm.faces.index_update()
        if bm.faces:
            tree = BVHTree.FromBMesh(bm, epsilon=0)
            intersections = [(a, b) for a, b in tree.overlap(tree) if a < b and not set(bm.faces[a].verts).intersection(bm.faces[b].verts)]
        else:
            intersections = []
        result['nonadjacent_intersections'] = len(intersections)
        result['intersection_examples'] = intersections[:20]
        if args.uv_resolution:
            result['uv'] = uv_coverage(obj.data, args.uv_resolution)
        return result
    finally:
        bm.free()


def glb_info(path):
    data = Path(path).read_bytes()
    if data[:4] != b'glTF' or len(data) < 20:
        raise ValueError('Not a GLB')
    length, kind = struct.unpack_from('<II', data, 12)
    if kind != 0x4E4F534A:
        raise ValueError('GLB JSON chunk missing')
    meta = json.loads(data[20:20+length])
    counts = [meta['accessors'][p['attributes']['POSITION']]['count'] for m in meta.get('meshes', []) for p in m['primitives']]
    external = [v['uri'] for k in ('images', 'buffers') for v in meta.get(k, []) if 'uri' in v and not v['uri'].startswith('data:')]
    return {'position_counts': counts, 'exported_vertices': sum(counts), 'external_uris': external}


def collect(args, source):
    return {'source': file_info(source), 'blender_version': bpy.app.version_string,
            'scene_objects': [{'name': o.name, 'type': o.type} for o in bpy.context.scene.objects],
            'meshes': [audit_object(o, args) for o in meshes(args.object)],
            'glb': glb_info(source) if Path(source).suffix.lower() == '.glb' else None,
            'manual_review_required': ['head -Y and up +Z', 'neutral pose and anatomical limb count',
                                       'limb spacing, enclosed internal shells, adjacent folds',
                                       'texture appearance and silhouette', 'current category and cloud rig results']}


def failures(report, args):
    bad = []
    if len(report['meshes']) != 1 or any(o['type'] != 'MESH' for o in report['scene_objects']):
        bad.append('Delivery must contain one static mesh and no other scene objects')
    if len(report['scene_objects']) != 1:
        bad.append('Delivery includes additional objects')
    if report['source']['bytes'] > args.max_file_bytes:
        bad.append('File size budget exceeded')
    raw_count = sum(o['raw']['vertices'] for o in report['meshes'])
    count = report['glb']['exported_vertices'] if report['glb'] else raw_count
    if count > args.vertex_limit:
        bad.append(f'Exported vertex budget exceeded: {count}')
    if report['glb'] and report['glb']['external_uris']:
        bad.append('GLB has external dependencies')
    found_hashes = set()
    for obj in report['meshes']:
        topo = obj['diagnostic_welded']
        if not topo['vertices'] or not topo['faces']:
            bad.append('Empty geometry')
        for key in ('boundary_edges', 'nonmanifold_edges', 'nonmanifold_vertices', 'inconsistent_edges', 'wire_edges', 'loose_vertices', 'degenerate_faces'):
            if topo[key]:
                bad.append(f"{obj['name']}: {key}={topo[key]}")
        if obj['modifiers'] or obj['shape_keys']:
            bad.append('Unevaluated modifiers or shape keys require explicit preparation')
        if obj['nonadjacent_intersections']:
            bad.append('Nonadjacent triangle intersections detected')
        if args.expected_components is not None and topo['components'] != args.expected_components:
            bad.append('Unexpected connected component count')
        if args.symmetry_axis and obj.get('symmetry_max', math.inf) > args.symmetry_tolerance:
            bad.append('Symmetry tolerance exceeded')
        if args.expected_feet is not None:
            feet = obj.get('foot_candidates', [])
            if len(feet) != args.expected_feet or any(abs(f['min_z']) > args.ground_tolerance for f in feet) or topo['bounds_min'][2] < -args.ground_tolerance:
                bad.append('Foot candidate/ground check failed; inspect anatomy')
        linked_images = [i for i in obj['images'] if i['linked']]
        if args.require_texture and (not linked_images or not obj['uv_layers']):
            bad.append('Required linked texture/UV missing')
        if any(not i['packed'] or min(i['size']) <= 0 for i in linked_images):
            bad.append('A linked image has no embedded data or valid pixels')
        found_hashes.update(i['sha256'] for i in linked_images if i['sha256'])
        if args.require_unique_uv:
            uv = obj.get('uv')
            if not uv or not uv['covered_pixels'] or uv['overlapping_pixels'] or uv['degenerate_uv_triangles'] or uv['out_of_unit_square_triangles']:
                bad.append('Unique UV raster check failed')
    if not set(args.texture_sha256).issubset(found_hashes):
        bad.append('Expected embedded texture SHA-256 missing')
    return bad


def single_static(args):
    found = meshes(args.object)
    if len(found) != 1:
        raise ValueError('Select exactly one mesh with --object')
    obj = found[0]
    if obj.modifiers or obj.data.shape_keys or obj.find_armature() or obj.animation_data:
        raise ValueError('Rig/modifiers/shape keys/animation present; prepare an evaluated static copy explicitly')
    if any(mat and mat.use_nodes and any(n.type == 'GROUP' for n in mat.node_tree.nodes) for mat in obj.data.materials):
        raise ValueError('Nested material nodes require baking/review before export')
    return obj


def select_only(obj):
    bpy.ops.object.select_all(action='DESELECT')
    obj.hide_set(False)
    obj.hide_viewport = False
    obj.hide_render = False
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def clean(args):
    target = fresh_file(args.output)
    if target.suffix.lower() != '.blend':
        raise ValueError('clean output must be a new .blend')
    load_model(args.input)
    obj = single_static(args)
    obj.data = obj.data.copy()
    transform = Matrix.Rotation(math.radians(args.rotate_z), 4, 'Z') @ obj.matrix_world
    obj.parent = None
    obj.data.transform(transform)
    obj.matrix_world = Matrix.Identity(4)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    if args.merge_distance:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=args.merge_distance)
    if args.dissolve_distance:
        bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=args.dissolve_distance)
    if args.recalculate_normals:
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(obj.data)
    bm.free()
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True)
    return {'output': file_info(target), 'status': 'CLEANED_NOT_VERIFIED'}


def export(args):
    folder = Path(args.output_dir).resolve()
    if folder.exists():
        raise FileExistsError(f'Output directory must be new: {folder}')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.stem):
        raise ValueError('stem must contain ASCII letters, numbers, underscores or hyphens')
    load_model(args.input)
    obj = single_static(args)
    folder.mkdir(parents=True)
    image_folder = folder/'textures'
    image_folder.mkdir()
    images = {n.image for m in obj.data.materials if m and m.use_nodes for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image}
    for index, im in enumerate(sorted(images, key=lambda i: i.name)):
        if im.source not in {'FILE', 'GENERATED'}:
            raise ValueError(f'Bake unsupported image source first: {im.name} {im.source}')
        # Packed images can be lazily loaded after opening a .blend.
        dimensions = list(im.size)
        if min(dimensions) <= 0 or len(im.pixels) == 0:
            raise ValueError(f'Missing texture pixels: {im.name}')
        if im.source == 'GENERATED':
            im.filepath_raw = str(image_folder/f'image_{index:03d}.png')
            im.file_format = 'PNG'
            im.save()
            im.pack()
        else:
            if not im.packed_file:
                im.pack()
            blob = bytes(im.packed_file.data)
            ext = '.png' if blob.startswith(b'\x89PNG') else '.jpg' if blob.startswith(b'\xff\xd8') else None
            if ext is None:
                raise ValueError(f'Convert texture to PNG/JPEG first: {im.name}')
            dest = image_folder/f'image_{index:03d}{ext}'
            with dest.open('xb') as stream:
                stream.write(blob)
            im.filepath = str(dest)
    world_matrix = obj.matrix_world.copy()
    obj.parent = None
    obj.matrix_world = world_matrix
    for other in list(bpy.data.objects):
        if other != obj:
            bpy.data.objects.remove(other, do_unlink=True)
    select_only(obj)
    bpy.context.preferences.filepaths.save_version = 0
    blend = folder/(args.stem+'.blend')
    fbx = folder/(args.stem+'_embedded.fbx')
    glb = folder/(args.stem+'.glb')
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    bpy.ops.export_scene.fbx(filepath=str(fbx), use_selection=True, object_types={'MESH'}, axis_forward='-Z', axis_up='Y', path_mode='COPY', embed_textures=True, bake_anim=False, add_leaf_bones=False)
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=True, export_animations=False, export_materials='EXPORT', export_image_format='AUTO')
    result = {'status': 'EXPORTED_NOT_VERIFIED', 'source': file_info(args.input), 'files': [file_info(p) for p in (blend, fbx, glb)], 'textures': image_records(obj), 'glb': glb_info(glb)}
    write_json(folder/'manifest.json', result)
    return result


def preview(args):
    folder = Path(args.output_dir).resolve()
    if folder.exists():
        raise FileExistsError(folder)
    load_model(args.input)
    objects = meshes(args.object)
    bounds = [o.matrix_world @ Vector(corner) for o in objects for corner in o.bound_box]
    lower = Vector([min(p[i] for p in bounds) for i in range(3)])
    upper = Vector([max(p[i] for p in bounds) for i in range(3)])
    center = (lower+upper)/2
    size = max((upper-lower).length, .001)
    folder.mkdir(parents=True)
    scene = bpy.context.scene
    for ob in scene.objects:
        if ob.type == 'MESH':
            ob.hide_render = ob not in objects
    camera = bpy.data.objects.new('AW_Preview', bpy.data.cameras.new('AW_Preview'))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = 'ORTHO'
    camera.data.ortho_scale = size*1.1
    camera.data.clip_end = size*10+1
    camera.data.clip_start = size*.001
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.render.resolution_x = scene.render.resolution_y = 1000
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.display.shading.color_type = 'TEXTURE'
    scene.display.shading.light = 'STUDIO'
    scene.display.shading.show_cavity = True
    scene.world = scene.world or bpy.data.worlds.new('AW_PreviewWorld')
    scene.world.color = (.06, .06, .06)
    for name, direction in [('top',(0,0,1)), ('front',(0,-1,0)), ('side',(1,0,0)), ('perspective',(1.6,-2,1.3))]:
        camera.location = center+Vector(direction).normalized()*size*3
        camera.rotation_euler = (center-camera.location).to_track_quat('-Z','Y').to_euler()
        scene.render.filepath = str(folder/(name+'.png'))
        bpy.ops.render.render(write_still=True)
    return {'status': 'PREVIEWS_WRITTEN', 'directory': str(folder)}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['audit','clean','export','verify','preview'])
    p.add_argument('--input', required=True)
    p.add_argument('--object')
    p.add_argument('--report')
    p.add_argument('--output')
    p.add_argument('--output-dir')
    p.add_argument('--stem', default='aw_ready')
    p.add_argument('--weld-distance', type=float, default=1e-7)
    p.add_argument('--symmetry-axis', choices=['X','Y','Z'])
    p.add_argument('--symmetry-plane', type=float, default=0)
    p.add_argument('--symmetry-tolerance', type=float, default=1e-5)
    p.add_argument('--foot-band', type=float)
    p.add_argument('--foot-min-vertices', type=int, default=6)
    p.add_argument('--expected-feet', type=int)
    p.add_argument('--ground-tolerance', type=float, default=1e-6)
    p.add_argument('--expected-components', type=int)
    p.add_argument('--uv-resolution', type=int, default=0)
    p.add_argument('--vertex-limit', type=int, default=20000)
    p.add_argument('--max-file-bytes', type=int, default=30000000)
    p.add_argument('--require-texture', action='store_true')
    p.add_argument('--texture-sha256', action='append', default=[])
    p.add_argument('--require-unique-uv', action='store_true')
    p.add_argument('--merge-distance', type=float, default=0)
    p.add_argument('--dissolve-distance', type=float, default=0)
    p.add_argument('--recalculate-normals', action='store_true')
    p.add_argument('--rotate-z', type=float, default=0)
    return p


def main(argv=None):
    if not bpy.app.background:
        raise RuntimeError('Use a separate --background Blender process, never the live MCP session')
    p = parser()
    args = p.parse_args(argv)
    if args.expected_feet is not None and args.foot_band is None:
        p.error('--expected-feet requires --foot-band')
    if args.require_unique_uv and not args.uv_resolution:
        p.error('--require-unique-uv requires --uv-resolution')
    if not 0 <= args.uv_resolution <= 8192 or min(args.weld_distance, args.merge_distance, args.dissolve_distance) < 0:
        p.error('Invalid UV resolution or negative distance')
    if args.command in ('audit','verify'):
        if not args.report:
            p.error('--report required')
        fresh_file(args.report)
        if args.command == 'verify':
            source = Path(args.input).resolve(strict=True)
            if source.suffix.lower() not in ('.blend','.fbx','.glb'):
                p.error('Single-file isolation verification supports BLEND/FBX/GLB only')
            with tempfile.TemporaryDirectory(prefix='aw-isolated-') as folder:
                isolated = Path(folder)/source.name
                shutil.copy2(source, isolated)
                load_model(isolated)
                report = collect(args, source)
            report['failures'] = failures(report, args)
            report['status'] = 'FAIL' if report['failures'] else 'LOCAL_CHECKS_PASS'
        else:
            load_model(args.input)
            report = collect(args, args.input)
            report['status'] = 'AUDITED_NOT_VERIFIED'
        write_json(args.report, report)
        print(json.dumps({'status': report['status'], 'report': str(Path(args.report).resolve()), 'failures': report.get('failures', [])}), flush=True)
        if report.get('failures'):
            raise RuntimeError('Local verification failed; see JSON report')
    else:
        if args.command == 'clean' and not args.output:
            p.error('--output required')
        if args.command in ('export','preview') and not args.output_dir:
            p.error('--output-dir required')
        print(json.dumps(globals()[args.command](args), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
