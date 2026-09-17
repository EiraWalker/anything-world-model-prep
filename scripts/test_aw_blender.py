"""Synthetic regression tests; run with Blender --background --python-exit-code 1."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

import bpy
import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
import aw_blender as aw
import export_textured_fbx as textured_fbx


class PreparationTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.temp = tempfile.TemporaryDirectory(prefix='aw-skill-test-')
        self.folder = Path(self.temp.name)
        self.args = aw.parser().parse_args(['audit', '--input', str(self.folder/'source.blend')])

    def tearDown(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.temp.cleanup()

    def cube(self):
        bpy.ops.mesh.primitive_cube_add(size=2)
        return bpy.context.object

    def test_closed_cube_and_real_hole(self):
        obj = self.cube()
        self.assertEqual(aw.audit_object(obj, self.args)['raw']['boundary_edges'], 0)
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.delete(bm, geom=[next(iter(bm.faces))], context='FACES')
        bm.to_mesh(obj.data)
        bm.free()
        self.assertEqual(aw.audit_object(obj, self.args)['diagnostic_welded']['boundary_edges'], 4)

    def test_split_seams_are_diagnostic_only(self):
        obj = self.cube()
        coords, faces = [], []
        for poly in obj.data.polygons:
            face = []
            for index in poly.vertices:
                face.append(len(coords))
                coords.append(obj.data.vertices[index].co[:])
            faces.append(face)
        mesh = bpy.data.meshes.new('Split')
        mesh.from_pydata(coords, [], faces)
        obj.data = mesh
        result = aw.audit_object(obj, self.args)
        self.assertEqual(result['raw']['vertices'], 24)
        self.assertEqual(result['diagnostic_welded']['vertices'], 8)
        self.assertEqual(result['diagnostic_welded']['boundary_edges'], 0)
        self.assertEqual(len(obj.data.vertices), 24)

    def test_intersections_and_symmetry(self):
        obj = self.cube()
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        extra = bmesh.ops.create_cube(bm, size=2)['verts']
        bmesh.ops.translate(bm, verts=extra, vec=(.4,.3,.2))
        bm.to_mesh(obj.data)
        bm.free()
        self.args.symmetry_axis = 'X'
        result = aw.audit_object(obj, self.args)
        self.assertGreater(result['nonadjacent_intersections'], 0)
        self.assertGreater(result['symmetry_max'], .1)

    def test_uv_overlap(self):
        mesh = bpy.data.meshes.new('UV')
        mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0),(0,0,1),(1,0,1),(0,1,1)], [], [(0,1,2),(3,4,5)])
        uv = mesh.uv_layers.new()
        for index, co in enumerate([(0,0),(1,0),(0,1)]*2):
            uv.data[index].uv = co
        self.assertGreater(aw.uv_coverage(mesh, 64)['overlapping_pixels'], 0)

    def test_reject_overwrite(self):
        path = self.folder/'kept.json'
        aw.write_json(path, {'keep': True})
        before = path.read_bytes()
        with self.assertRaises(FileExistsError):
            aw.write_json(path, {'keep': False})
        self.assertEqual(path.read_bytes(), before)

    def test_zero_area_uv_is_not_a_clean_atlas(self):
        mesh = bpy.data.meshes.new('CollapsedUV')
        mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0)], [], [(0,1,2)])
        uv = mesh.uv_layers.new()
        for loop in uv.data:
            loop.uv = (.25,.25)
        result = aw.uv_coverage(mesh, 64)
        self.assertEqual(result['degenerate_uv_triangles'], 1)
        self.assertEqual(result['overlapping_pixels'], 0)

    def test_budget_and_external_dependency_checks(self):
        self.cube()
        source = self.folder/'cube.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        report = aw.collect(self.args, source)
        self.assertEqual(aw.failures(report, self.args), [])
        report['glb'] = {'exported_vertices': 20001, 'external_uris': ['missing.png']}
        errors = aw.failures(report, self.args)
        self.assertIn('Exported vertex budget exceeded: 20001', errors)
        self.assertIn('GLB has external dependencies', errors)
        self.args.require_texture = True
        self.assertIn('Required linked texture/UV missing', aw.failures(report, self.args))

    def test_clean_source_unchanged_and_rig_guard(self):
        obj = self.cube()
        obj.shape_key_add(name='Basis')
        with self.assertRaises(ValueError):
            aw.single_static(self.args)
        obj.shape_key_clear()
        source = self.folder/'source.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        out = self.folder/'clean.blend'
        aw.main(['clean','--input',str(source),'--output',str(out),'--recalculate-normals','--rotate-z','90'])
        self.assertEqual(before, hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertTrue(out.is_file())

    def test_export_and_isolated_roundtrip(self):
        obj = self.cube()
        mat = bpy.data.materials.new('Color')
        mat.use_nodes = True
        im = bpy.data.images.new('TestImage', width=16, height=16)
        im.generated_color = (.25,.12,.06,1)
        node = mat.node_tree.nodes.new('ShaderNodeTexImage')
        node.image = im
        mat.node_tree.links.new(node.outputs['Color'], mat.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
        obj.data.materials.append(mat)
        im.pack()
        source = self.folder/'source.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        output = self.folder/'delivery'
        aw.main(['export','--input',str(source),'--output-dir',str(output),'--stem','cube'])
        manifest = json.loads((output/'manifest.json').read_text(encoding='utf-8'))
        digest = manifest['textures'][0]['sha256']
        self.assertGreater(manifest['glb']['exported_vertices'], 8)
        for name in ('cube.blend','cube_embedded.fbx','cube.glb'):
            report = self.folder/(name+'.json')
            aw.main(['verify','--input',str(output/name),'--report',str(report),
                     '--require-texture','--texture-sha256',digest,'--expected-components','1'])
            self.assertEqual(json.loads(report.read_text(encoding='utf-8'))['status'], 'LOCAL_CHECKS_PASS')
        with self.assertRaises(FileExistsError):
            aw.main(['export','--input',str(source),'--output-dir',str(output)])
        bad = self.folder/'bad_hash.json'
        with self.assertRaises(RuntimeError):
            aw.main(['verify','--input',str(output/'cube.glb'),'--report',str(bad),'--texture-sha256','0'*64])
        self.assertIn('Expected embedded texture SHA-256 missing', json.loads(bad.read_text(encoding='utf-8'))['failures'])

    def textured_cube(self):
        obj = self.cube()
        material = bpy.data.materials.new('LinkedColor')
        material.use_nodes = True
        image = bpy.data.images.new('Pattern', width=8, height=8, alpha=False)
        image.pixels[:] = [channel for y in range(8) for x in range(8)
                          for channel in (x/7, y/7, .25, 1)]
        texture = material.node_tree.nodes.new('ShaderNodeTexImage')
        texture.image = image
        material.node_tree.links.new(texture.outputs['Color'], material.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
        obj.data.materials.append(material)
        return obj, image

    def test_single_fbx_content_and_independent_importers(self):
        obj, image = self.textured_cube()
        obj.location = (.3, -.4, .2)
        obj.rotation_euler = (.2, .3, 0)
        obj.scale = (.7, 1.1, .9)
        source = self.folder/'textured.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        digest = aw.file_info(source)['sha256']
        output, report = self.folder/'single.fbx', self.folder/'single.json'
        textured_fbx.main(['--input', str(source), '--output', str(output), '--report', str(report)])
        result = json.loads(report.read_text(encoding='utf-8'))
        expected = {im['sha256'] for im in result['textures']}
        self.assertTrue(expected)
        self.assertTrue(expected.issubset({im['sha256'] for im in result['embedded_fbx']['images']}))
        for check in result['importers'].values():
            self.assertEqual(check['status'], 'LOCAL_CHECKS_PASS')
            self.assertLess(check['max_world_position_error'], 1e-5)
        self.assertEqual(aw.file_info(source)['sha256'], digest)
        before = output.read_bytes()
        with self.assertRaises(FileExistsError):
            textured_fbx.main(['--input', str(source), '--output', str(output), '--report', str(self.folder/'repeat.json')])
        self.assertEqual(output.read_bytes(), before)

    def test_textured_export_rejects_missing_texture_without_publishing(self):
        self.cube()
        source = self.folder/'untextured.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(source))
        output = self.folder/'should_not_exist.fbx'
        with self.assertRaises(ValueError):
            textured_fbx.main(['--input', str(source), '--output', str(output), '--report', str(self.folder/'failed.json')])
        self.assertFalse(output.exists())

    def test_external_texture_does_not_count_as_embedded(self):
        obj, image = self.textured_cube()
        texture_records = textured_fbx.prepare_images(obj, self.folder)
        output = self.folder/'external.fbx'
        bpy.ops.export_scene.fbx(filepath=str(output), use_selection=True, object_types={'MESH'},
                                 bake_anim=False, path_mode='ABSOLUTE', embed_textures=False)
        reference = self.folder/'reference.json'
        aw.write_json(reference, {'textures': texture_records})
        # The external image is still reachable; it must not let this check pass.
        with self.assertRaisesRegex(ValueError, 'FBX Content'):
            textured_fbx.main(['--validate', '--input', str(output), '--reference', str(reference),
                               '--report', str(self.folder/'external_check.json')])


if __name__ == '__main__':
    if not bpy.app.background:
        raise RuntimeError('Run in background Blender only')
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PreparationTests))
    if not result.wasSuccessful():
        raise RuntimeError('Skill regression tests failed')
