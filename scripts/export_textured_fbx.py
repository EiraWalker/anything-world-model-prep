"""Export one prepared static mesh with embedded textures and isolated FBX checks."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import bpy
from mathutils import Vector
from mathutils.kdtree import KDTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import aw_blender as aw


def embedded_images(path):
    from io_scene_fbx import parse_fbx
    tree, version = parse_fbx.parse(str(path))
    records = []
    def visit(element):
        if element.id == b'Content':
            for value in element.props:
                if isinstance(value, bytes) and value:
                    records.append({'bytes': len(value), 'sha256': hashlib.sha256(value).hexdigest()})
        for child in element.elems:
            visit(child)
    visit(tree)
    return {'version': version, 'images': records}


def linked_images(obj):
    images = set()
    for material in obj.data.materials:
        if not material or not material.use_nodes:
            raise ValueError('Use a prepared node material for every material slot')
        bsdf = next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            raise ValueError('Bake unsupported shaders to a Principled material first')
        base = bsdf.inputs['Base Color']
        if base.is_linked and base.links[0].from_node.type != 'TEX_IMAGE':
            raise ValueError('Bake procedural/mixed Base Color to an image first')
        for node in material.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image and any(s.is_linked for s in node.outputs):
                images.add(node.image)
    if not images or not obj.data.uv_layers.active:
        raise ValueError('This command requires linked image textures and an active UV map')
    return sorted(images, key=lambda im: im.name)


def prepare_images(obj, directory):
    records = []
    for index, image in enumerate(linked_images(obj)):
        if image.source not in {'FILE', 'GENERATED'} or min(image.size) <= 0 or not len(image.pixels):
            raise ValueError(f'Missing or unsupported image: {image.name}')
        if image.source == 'GENERATED' or image.is_dirty:
            image.filepath_raw = str(directory / f'texture_{index:03d}.png')
            image.file_format = 'PNG'
            image.save()
            # Refresh packed bytes after saving painted/generated pixels.
            image.pack()
        elif not image.packed_file:
            image.pack()
        data = bytes(image.packed_file.data)
        suffix = '.png' if data.startswith(b'\x89PNG') else '.jpg' if data.startswith(b'\xff\xd8') else None
        if suffix is None:
            raise ValueError(f'Convert texture to PNG/JPEG first: {image.name}')
        path = directory / f'embedded_{index:03d}{suffix}'
        path.write_bytes(data)
        image.filepath = str(path)
        records.append({'name': image.name, 'size': list(image.size), 'bytes': len(data),
                        'sha256': hashlib.sha256(data).hexdigest()})
    return records


def positions(obj):
    return [list(obj.matrix_world @ vertex.co) for vertex in obj.data.vertices]


def surface_distance(a, b):
    tree = KDTree(len(b))
    for index, point in enumerate(b):
        tree.insert(Vector(point), index)
    tree.balance()
    return max(tree.find(Vector(point))[2] for point in a)


def validate(args):
    reference = json.loads(Path(args.reference).read_text(encoding='utf-8'))
    source = Path(args.input).resolve(strict=True)
    expected = {im['sha256'] for im in reference['textures']}
    container = embedded_images(source)
    if not expected.issubset({im['sha256'] for im in container['images']}):
        raise ValueError('FBX Content does not contain the expected texture bytes')
    with tempfile.TemporaryDirectory(prefix='aw-fbx-isolated-') as folder:
        isolated = Path(folder) / source.name
        shutil.copy2(source, isolated)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if args.importer == 'legacy':
            bpy.ops.import_scene.fbx(filepath=str(isolated), use_image_search=False, use_anim=False)
        else:
            bpy.ops.wm.fbx_import(filepath=str(isolated), use_anim=False, use_custom_props=False)
        bpy.context.view_layer.update()
        # Some importer versions extract embedded bytes instead of packing images.
        # Pack only files inside the isolated directory whose bytes match FBX Content.
        for image in bpy.data.images:
            if image.packed_file:
                continue
            image_path = Path(bpy.path.abspath(image.filepath)).resolve()
            if image_path.is_file() and image_path.is_relative_to(Path(folder).resolve()):
                if hashlib.sha256(image_path.read_bytes()).hexdigest() in expected:
                    image.pack()
        check_args = aw.parser().parse_args(['verify', '--input', str(source), '--require-texture',
                                             '--vertex-limit', str(args.vertex_limit)])
        check_args.texture_sha256 = sorted(expected)
        report = aw.collect(check_args, source)
        errors = aw.failures(report, check_args)
        mesh_objects = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        error = None
        if len(mesh_objects) == 1:
            actual = positions(mesh_objects[0])
            error = max(surface_distance(actual, reference['positions']),
                        surface_distance(reference['positions'], actual))
            if error > reference['position_tolerance']:
                errors.append('World-space mesh positions changed in FBX roundtrip')
            if sum(len(p.vertices)-2 for p in mesh_objects[0].data.polygons) != reference['triangles']:
                errors.append('Triangle count changed in FBX roundtrip')
        report.update(importer=args.importer, embedded_fbx=container, failures=errors,
                      max_world_position_error=error, status='FAIL' if errors else 'LOCAL_CHECKS_PASS',
                      geometry_or_materials_repaired_after_import=False)
        aw.write_json(args.report, report)
        if errors:
            raise RuntimeError('; '.join(errors))


def export(args):
    source = Path(args.input).resolve(strict=True)
    output = aw.fresh_file(args.output)
    report_path = aw.fresh_file(args.report)
    if output.suffix.lower() != '.fbx' or output == report_path:
        raise ValueError('Use a new .fbx output and a separate JSON report')
    source_info = aw.file_info(source)
    aw.load_model(source)
    obj = aw.single_static(args)
    aw.select_only(obj)
    source_positions = positions(obj)
    size = max(max(p[i] for p in source_positions)-min(p[i] for p in source_positions) for i in range(3))
    importers = ['legacy']
    try:
        bpy.ops.wm.fbx_import.get_rna_type()
    except (AttributeError, RuntimeError):
        if args.require_native:
            raise RuntimeError('Native FBX importer is unavailable in this Blender version')
    else:
        importers.append('native')
    with tempfile.TemporaryDirectory(prefix='aw-fbx-stage-', dir=output.parent) as folder:
        staging = Path(folder)
        pending = staging / output.name
        with tempfile.TemporaryDirectory(prefix='aw-fbx-images-') as image_folder:
            textures = prepare_images(obj, Path(image_folder))
            reference = {'source': source_info, 'textures': textures, 'positions': source_positions,
                         'triangles': sum(len(p.vertices)-2 for p in obj.data.polygons),
                         'position_tolerance': max(size*1e-6, 1e-6)}
            bpy.ops.export_scene.fbx(
                filepath=str(pending), use_selection=True, object_types={'MESH'},
                global_scale=1.0, apply_unit_scale=True, apply_scale_options='FBX_SCALE_UNITS',
                axis_forward='-Z', axis_up='Y', bake_space_transform=False,
                use_mesh_modifiers=True, use_tspace=False, use_triangles=True,
                add_leaf_bones=False, bake_anim=False, path_mode='COPY', embed_textures=True,
                use_custom_props=False)
        # The exact paths encoded by the exporter are now absent. A child cannot
        # pass by finding the staging images instead of reading embedded Content.
        container = embedded_images(pending)
        if not {im['sha256'] for im in textures}.issubset({im['sha256'] for im in container['images']}):
            raise RuntimeError('Expected texture bytes were not embedded')
        metadata = staging / 'reference.json'
        aw.write_json(metadata, reference)
        checks = {}
        for importer in importers:
            check_report = staging / f'{importer}.json'
            command = [bpy.app.binary_path, '--background', '--factory-startup', '--threads', '4',
                       '--python-exit-code', '1', '--python', str(Path(__file__).resolve()), '--',
                       '--validate', '--input', str(pending), '--reference', str(metadata),
                       '--report', str(check_report), '--importer', importer,
                       '--vertex-limit', str(args.vertex_limit)]
            process = subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                                     errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if process.returncode:
                print(process.stdout, flush=True)
                print(process.stderr, flush=True)
                raise RuntimeError(f'{importer} FBX validation failed; final file was not published')
            checks[importer] = json.loads(check_report.read_text(encoding='utf-8'))
        if aw.file_info(source)['sha256'] != source_info['sha256']:
            raise RuntimeError('Source file changed during export')
        # Refuse overwrites even if another task created the target during checks.
        with output.open('xb') as dest, pending.open('rb') as src:
            shutil.copyfileobj(src, dest)
        for check in checks.values():
            check['source'] = aw.file_info(output)
        result = {'status': 'LOCAL_CHECKS_PASS_VISUAL_REVIEW_REQUIRED', 'source': source_info,
                  'source_unchanged': True, 'output': aw.file_info(output), 'textures': textures,
                  'embedded_fbx': container, 'importers': checks,
                  'native_importer_available': 'native' in importers,
                  'export_settings': {'path_mode': 'COPY', 'embed_textures': True,
                                      'axis_forward': '-Z', 'axis_up': 'Y',
                                      'apply_scale_options': 'FBX_SCALE_UNITS', 'bake_anim': False},
                  'cloud_rigging_tested': False}
        aw.write_json(report_path, result)
        print(json.dumps({'status': result['status'], 'output': str(output),
                          'report': str(report_path), 'importers': importers}), flush=True)


def main(argv=None):
    if not bpy.app.background:
        raise RuntimeError('Run in a separate background Blender process')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True)
    parser.add_argument('--output')
    parser.add_argument('--report', required=True)
    parser.add_argument('--object')
    parser.add_argument('--vertex-limit', type=int, default=20000)
    parser.add_argument('--require-native', action='store_true')
    parser.add_argument('--validate', action='store_true')
    parser.add_argument('--reference')
    parser.add_argument('--importer', choices=['legacy', 'native'], default='legacy')
    args = parser.parse_args(argv)
    if args.validate:
        if not args.reference:
            parser.error('--validate requires --reference')
        validate(args)
    else:
        if not args.output:
            parser.error('--output required')
        export(args)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
