"""Prepare the user's cockroach mesh in a separate Blender process.

Run with Blender --background --factory-startup --python-exit-code 1\n--python this_file -- <stage> --config case.json. Geometry constants are CASE-SPECIFIC.
Only derived objects/files are changed. Original assets are inputs.
"""
import bpy
import bmesh
import json
import math
import os
import sys
import shutil
import hashlib
import struct
import subprocess
from pathlib import Path
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

import argparse

if not bpy.app.background:
    raise RuntimeError("Run this case recipe only in a separate background Blender")
_case_parser = argparse.ArgumentParser(description="Specific 2026-09-17 cockroach recipe; read references/cockroach-case.md")
_case_parser.add_argument("stage", choices=["source_preview","initial","simplify","cleanup","surface","ground","bake","export"])
_case_parser.add_argument("--config", required=True)
_case_args = _case_parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
CONFIG_PATH = Path(_case_args.config).resolve(strict=True)
CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
if CONFIG.get("profile") != "roach-2026-09-17":
    raise ValueError("This is a case-specific recipe, not a generic remesher")
SOURCE_BLEND = Path(CONFIG["source_blend"]).resolve(strict=True)
SOURCE_TEXTURE = Path(CONFIG["source_texture"]).resolve(strict=True)
ROOT = Path(CONFIG["run_dir"]).resolve()
if not Path(CONFIG["run_dir"]).is_absolute():
    raise ValueError("run_dir must be absolute")
actual_hash = hashlib.sha256(SOURCE_BLEND.read_bytes()).hexdigest()
if actual_hash != CONFIG["source_sha256"]:
    raise ValueError("Source snapshot hash mismatch")
signature = hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest()
marker = ROOT / "case-run.json"
if ROOT.exists():
    if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8"))["config_sha256"] != signature:
        raise FileExistsError("Existing run directory is not owned by this exact config")
else:
    ROOT.mkdir(parents=True)
    marker.write_text(json.dumps({"config_sha256":signature,"source_sha256":actual_hash}),encoding="utf-8")
ASSETS = ROOT / "outputs"
WORK = ROOT / "work"
ASSETS.mkdir(exist_ok=True)
WORK.mkdir(exist_ok=True)
_checkpoints = {"source_preview":"00_source_top.png","initial":"01_welded.blend","simplify":"04_symmetric.blend",
                "cleanup":"05_cleaned.blend","surface":"06_surface.blend","ground":"07_grounded.blend","bake":"08_textured.blend"}
if _case_args.stage in _checkpoints and (WORK / _checkpoints[_case_args.stage]).exists():
    raise FileExistsError("Stage already produced output; choose a fresh run for a different recipe")
if _case_args.stage == "export" and any(ASSETS.iterdir()):
    raise FileExistsError("Refusing to overwrite case delivery")



def log(label, data):
    print(label + "=" + json.dumps(data, ensure_ascii=False), flush=True)


def active(obj):
    bpy.ops.object.select_all(action='DESELECT')
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def components(bm):
    remaining = set(bm.verts)
    groups = []
    while remaining:
        seed = remaining.pop()
        stack, group = [seed], [seed]
        while stack:
            v = stack.pop()
            for e in v.link_edges:
                n = e.other_vert(v)
                if n in remaining:
                    remaining.remove(n)
                    stack.append(n)
                    group.append(n)
        groups.append(group)
    return sorted(groups, key=len, reverse=True)


def audit(obj, label, write=True):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    groups = components(bm)
    result = dict(
        name=obj.name, vertices=len(bm.verts), edges=len(bm.edges),
        faces=len(bm.faces), triangles=sum(len(f.verts)-2 for f in bm.faces),
        boundary_edges=sum(e.is_boundary for e in bm.edges),
        nonmanifold_edges=sum(not e.is_manifold for e in bm.edges),
        nonmanifold_vertices=sum(not v.is_manifold for v in bm.verts),
        inconsistent_edges=sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
        wire_edges=sum(e.is_wire for e in bm.edges),
        loose_vertices=sum(not v.link_edges for v in bm.verts),
        degenerate_faces=sum(f.calc_area() < 1e-12 for f in bm.faces),
        components=len(groups), signed_volume=bm.calc_volume(signed=True),
        bounds_min=[min(v.co[i] for v in bm.verts) for i in range(3)],
        bounds_max=[max(v.co[i] for v in bm.verts) for i in range(3)],
        component_details=[dict(vertices=len(g),
            bounds_min=[min(v.co[i] for v in g) for i in range(3)],
            bounds_max=[max(v.co[i] for v in g) for i in range(3)]) for g in groups],
    )
    bm.free()
    if write:
        (WORK / (label + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    log(label, {k:v for k,v in result.items() if k != 'component_details'})
    return result


def save(name):
    bpy.ops.wm.save_as_mainfile(filepath=str(WORK / name), copy=True, compress=True)


def load_source():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    with bpy.data.libraries.load(str(SOURCE_BLEND), link=False) as (src, dst):
        dst.objects = [n for n in src.objects if n == CONFIG['source_object']]
    if not dst.objects or dst.objects[0] is None:
        raise ValueError('Configured source object not found')
    obj = dst.objects[0]
    if obj.type != 'MESH' or len(obj.data.vertices) != 53129 or len(obj.data.polygons) != 28334:
        raise ValueError('Source topology does not match the documented cockroach profile')
    if obj.modifiers or obj.data.shape_keys or obj.find_armature():
        raise ValueError('Rig, shape keys or modifiers are not supported by this case recipe')
    bpy.context.scene.collection.objects.link(obj)
    obj.hide_set(False)
    obj.hide_render=False
    bpy.context.view_layer.update()
    obj.data.transform(Matrix.Rotation(math.pi/2, 4, 'Z') @ Matrix.Translation((0, -1/256, 0)) @ obj.matrix_world)
    obj.matrix_world = Matrix.Identity(4)
    obj.name='Roach_Texture_Source'
    # Keep original appearance for color reprojection.
    for mat in obj.data.materials:
        if mat and mat.use_nodes:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    image=node.image
                    if not image.packed_file:
                        image.filepath=str(SOURCE_TEXTURE)
                        image.reload()
                        image.pack()
    return obj


def initial():
    src=load_source()
    audit(src, '00_source')
    obj=src.copy();obj.data=src.data.copy();obj.name='Roach_AW_Prepared'
    bpy.context.scene.collection.objects.link(obj)
    active(obj)
    bm=bmesh.new();bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-6)
    bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=1e-8)
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(obj.data);bm.free()
    audit(obj, '01_weld_fill')
    src.hide_set(True);src.hide_render=True
    save('01_welded.blend')
    rem=obj.modifiers.new('Fuse shells and remove interior surfaces', 'REMESH')
    rem.mode='VOXEL';rem.voxel_size=0.0012;rem.use_smooth_shade=True
    rem.use_remove_disconnected=False
    bpy.ops.object.modifier_apply(modifier=rem.name)
    audit(obj,'02_voxel')
    save('02_voxel.blend')


def preview(obj, prefix, texture=False):
    scene=bpy.context.scene
    for ob in scene.objects:
        if ob.type=='MESH': ob.hide_render=(ob!=obj)
    cam_data=bpy.data.cameras.new('ReviewCamera')
    cam=bpy.data.objects.new('ReviewCamera',cam_data)
    scene.collection.objects.link(cam);scene.camera=cam
    cam_data.type='ORTHO';cam_data.ortho_scale=1.45
    scene.render.engine='BLENDER_WORKBENCH'
    scene.render.resolution_x=1000;scene.render.resolution_y=1000;scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'
    scene.display.shading.light='STUDIO'
    scene.display.shading.color_type='TEXTURE' if texture else 'SINGLE'
    scene.display.shading.single_color=(0.52,0.48,0.43)
    scene.display.shading.show_cavity=True
    scene.display.shading.cavity_type='BOTH'
    scene.display.shading.show_shadows=True
    scene.display.shading.background_type='WORLD'
    if scene.world is None:scene.world=bpy.data.worlds.new('ReviewWorld')
    scene.world.color=(0.055,0.055,0.055)
    target=Vector((0,0,0.34))
    for name,pos,up in [('top',(0,0,3),'Y'),('front',(0,-3,0.34),'Y'),('side',(3,0,0.34),'Y'),('perspective',(1.6,-2.0,1.65),'Y')]:
        cam.location=pos
        cam.rotation_euler=(target-cam.location).to_track_quat('-Z',up).to_euler()
        scene.render.filepath=str(WORK/(prefix+'_'+name+'.png'))
        bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(cam,do_unlink=True)


def simplify():
    bpy.ops.wm.open_mainfile(filepath=str(WORK/'02_voxel.blend'))
    obj=bpy.data.objects['Roach_AW_Prepared'];active(obj)
    bm=bmesh.new();bm.from_mesh(obj.data)
    groups=components(bm)
    removed=sum(len(g) for g in groups[1:])
    bmesh.ops.delete(bm,geom=[v for g in groups[1:] for v in g],context='VERTS')
    bm.to_mesh(obj.data);bm.free()
    log('discarded_remesh_specks',removed)
    smooth=obj.modifiers.new('Relax voxel stair steps','SMOOTH');smooth.factor=0.65;smooth.iterations=3
    bpy.ops.object.modifier_apply(modifier=smooth.name)
    dec=obj.modifiers.new('Intermediate surface simplification','DECIMATE')
    dec.ratio=0.025
    bpy.ops.object.modifier_apply(modifier=dec.name)
    audit(obj,'03_simplified')
    bm=bmesh.new();bm.from_mesh(obj.data)
    bmesh.ops.bisect_plane(bm,geom=list(bm.verts)+list(bm.edges)+list(bm.faces),dist=1e-7,plane_co=(0,0,0),plane_no=(1,0,0),clear_outer=True,clear_inner=False)
    for v in bm.verts:
        if abs(v.co.x)<1e-6: v.co.x=0
    bm.to_mesh(obj.data);bm.free()
    mir=obj.modifiers.new('Exact bilateral anatomy','MIRROR');mir.use_clip=True;mir.merge_threshold=1e-5
    bpy.ops.object.modifier_apply(modifier=mir.name)
    dec=obj.modifiers.new('Upload vertex budget','DECIMATE');dec.ratio=0.19
    dec.use_symmetry=True;dec.symmetry_axis='X';dec.use_collapse_triangulate=True
    bpy.ops.object.modifier_apply(modifier=dec.name)
    bm=bmesh.new();bm.from_mesh(obj.data)
    bmesh.ops.dissolve_degenerate(bm,edges=list(bm.edges),dist=1e-7)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(obj.data);bm.free()
    for p in obj.data.polygons:p.use_smooth=True
    audit(obj,'04_symmetric')
    save('04_symmetric.blend')
    preview(obj,'04_symmetric')


def detail_audit(obj):
    mesh=obj.data;mesh.calc_loop_triangles()
    coords=[v.co.copy() for v in mesh.vertices]
    tris=[tuple(t.vertices) for t in mesh.loop_triangles]
    tree=BVHTree.FromPolygons(coords,tris,all_triangles=True,epsilon=0.0)
    overlaps=[(a,b) for a,b in tree.overlap(tree) if a<b and not set(tris[a]).intersection(tris[b])]
    kd=KDTree(len(coords))
    for i,p in enumerate(coords):kd.insert(p,i)
    kd.balance()
    distances=sorted(kd.find(Vector((-p.x,p.y,p.z)))[2] for p in coords)
    bm=bmesh.new();bm.from_mesh(mesh)
    bad=[dict(a=list(e.verts[0].co),b=list(e.verts[1].co),faces=len(e.link_faces)) for e in bm.edges if not e.is_manifold]
    low=set(v for v in bm.verts if v.co.z<0.10)
    groups=[]
    while low:
        v=low.pop();stack=[v];g=[v]
        while stack:
            v=stack.pop()
            for e in v.link_edges:
                n=e.other_vert(v)
                if n in low:low.remove(n);stack.append(n);g.append(n)
        groups.append(g)
    feet=[dict(vertices=len(g),center=list(sum((v.co for v in g),Vector())/len(g)),min_z=min(v.co.z for v in g)) for g in groups if len(g)>5]
    bm.free()
    result=dict(nonadjacent_intersections=len(overlaps),intersection_examples=[dict(a=a,b=b,center=list(sum((coords[i] for i in tris[a]),Vector())/3)) for a,b in overlaps[:30]],symmetry_max=distances[-1],symmetry_p95=distances[int(.95*len(distances))],nonmanifold=bad,feet=feet)
    (WORK/'05_detail.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    log('detail',result)
    return result


def cleanup():
    bpy.ops.wm.open_mainfile(filepath=str(WORK/'04_symmetric.blend'))
    obj=bpy.data.objects['Roach_AW_Prepared'];active(obj)
    bm=bmesh.new();bm.from_mesh(obj.data)
    groups=components(bm)
    bmesh.ops.delete(bm,geom=[v for g in groups[1:] for v in g],context='VERTS')
    bmesh.ops.symmetrize(bm,input=list(bm.verts)+list(bm.edges)+list(bm.faces),direction='-X',dist=1e-6)
    bmesh.ops.dissolve_degenerate(bm,edges=list(bm.edges),dist=1e-7)
    bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=1e-7)
    bmesh.ops.holes_fill(bm,edges=[e for e in bm.edges if e.is_boundary],sides=0)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(obj.data);bm.free()
    audit(obj,'05_cleaned');detail_audit(obj)
    save('05_cleaned.blend')


def resolve_surface():
    bpy.ops.wm.open_mainfile(filepath=str(WORK/'05_cleaned.blend'))
    obj=bpy.data.objects['Roach_AW_Prepared'];active(obj)
    # A final signed-volume union eliminates mirror seam fragments and narrow folds.
    rem=obj.modifiers.new('Final watertight surface union','REMESH')
    rem.mode='VOXEL';rem.voxel_size=0.002;rem.use_smooth_shade=True
    rem.use_remove_disconnected=False
    bpy.ops.object.modifier_apply(modifier=rem.name)
    bm=bmesh.new();bm.from_mesh(obj.data)
    groups=components(bm)
    bmesh.ops.delete(bm,geom=[v for g in groups[1:] for v in g],context='VERTS')
    bm.to_mesh(obj.data);bm.free()
    smooth=obj.modifiers.new('Relax fold edges','SMOOTH');smooth.factor=0.6;smooth.iterations=4
    bpy.ops.object.modifier_apply(modifier=smooth.name)
    dec=obj.modifiers.new('Final upload budget','DECIMATE')
    dec.ratio=10000/len(obj.data.vertices);dec.use_collapse_triangulate=True
    bpy.ops.object.modifier_apply(modifier=dec.name)
    for p in obj.data.polygons:p.use_smooth=True
    audit(obj,'06_surface');detail_audit(obj)
    save('06_surface.blend')
    preview(obj,'06_surface')


def ground():
    bpy.ops.wm.open_mainfile(filepath=str(WORK/'06_surface.blend'))
    obj=bpy.data.objects['Roach_AW_Prepared'];active(obj)
    bm=bmesh.new();bm.from_mesh(obj.data)
    bmesh.ops.symmetrize(bm,input=list(bm.verts)+list(bm.edges)+list(bm.faces),direction='-X',dist=1e-7)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(obj.data);bm.free()
    def region(p):
        return (1 if p.x>0 else -1, 'front' if p.y<-.16 else 'rear' if p.y>.20 else 'middle')
    tips={}
    for v in obj.data.vertices:
        if v.co.z<.10 and abs(v.co.x)>.2:
            r=region(v.co);tips[r]=min(tips.get(r,999),v.co.z)
    for v in obj.data.vertices:
        if v.co.z<.15 and abs(v.co.x)>.2:
            dz=tips[region(v.co)]
            t=min(1,max(0,(.15-v.co.z)/(.15-dz)))
            v.co.z-=dz*t*t*(3-2*t)
    log('foot_grounding_offsets',{str(k):v for k,v in tips.items()})
    audit(obj,'07_grounded');detail_audit(obj)
    save('07_grounded.blend')
    preview(obj,'07_grounded')


def uv_coverage(mesh,res=4096):
    import numpy as np
    uv=mesh.uv_layers.active.data
    coverage=np.zeros((res,res),np.uint16);owner=np.full((res,res),-1,np.int32);bad=set()
    for face in mesh.polygons:
        q=np.array([uv[li].uv[:] for li in face.loop_indices],dtype=float)*res
        x0,y0=np.maximum(0,np.floor(q.min(axis=0)).astype(int));x1,y1=np.minimum(res-1,np.ceil(q.max(axis=0)).astype(int))
        if x1<x0 or y1<y0:continue
        xx,yy=np.meshgrid(np.arange(x0,x1+1)+.5,np.arange(y0,y1+1)+.5)
        den=(q[1,1]-q[2,1])*(q[0,0]-q[2,0])+(q[2,0]-q[1,0])*(q[0,1]-q[2,1])
        if abs(den)<1e-15:continue
        aa=((q[1,1]-q[2,1])*(xx-q[2,0])+(q[2,0]-q[1,0])*(yy-q[2,1]))/den
        bb=((q[2,1]-q[0,1])*(xx-q[2,0])+(q[0,0]-q[2,0])*(yy-q[2,1]))/den
        mask=(aa>1e-5)&(bb>1e-5)&(aa+bb<1-1e-5)
        previous=owner[y0:y1+1,x0:x1+1];hit=mask&(previous>=0)
        if hit.any():bad.add(face.index);bad.update(int(i) for i in previous[hit])
        previous[mask]=face.index
        coverage[y0:y1+1,x0:x1+1]+=mask
    return {'raster_resolution':res,'covered_pixels':int((coverage>0).sum()),'overlapping_pixels':int((coverage>1).sum())},bad


def bake():
    bpy.ops.wm.open_mainfile(filepath=str(WORK/'07_grounded.blend'))
    obj=bpy.data.objects['Roach_AW_Prepared'];active(obj)
    bm=bmesh.new();bm.from_mesh(obj.data)
    bmesh.ops.dissolve_degenerate(bm,edges=list(bm.edges),dist=1e-6)
    bmesh.ops.triangulate(bm,faces=list(bm.faces))
    # Collapse simplification can fold a tiny patch around a leg spine.
    # Relax only intersecting patches and their immediate neighbours.
    for iteration in range(12):
        bm.faces.ensure_lookup_table();bm.faces.index_update()
        tree=BVHTree.FromBMesh(bm,epsilon=0)
        pairs=[(a,b) for a,b in tree.overlap(tree) if a<b and not set(bm.faces[a].verts).intersection(bm.faces[b].verts)]
        if not pairs:break
        affected={v for a,b in pairs for f in (bm.faces[a],bm.faces[b]) for v in f.verts}
        affected.update({e.other_vert(v) for v in list(affected) for e in v.link_edges})
        bmesh.ops.smooth_vert(bm,verts=list(affected),factor=.35,use_axis_x=True,use_axis_y=True,use_axis_z=True)
        log('relaxed_intersection_patches',{'iteration':iteration,'pairs':len(pairs),'vertices':len(affected)})
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(obj.data);bm.free()
    result=audit(obj,'08_bake_geometry')
    assert all(result[k]==0 for k in ['boundary_edges','nonmanifold_edges','nonmanifold_vertices','degenerate_faces','inconsistent_edges'])
    assert result['components']==1 and result['vertices']<20000
    detail=detail_audit(obj)
    assert detail['nonadjacent_intersections']==0
    # Mirror the texture projection source so both neutral legs sample the same anatomy.
    src=bpy.data.objects['Roach_Texture_Source'];src.hide_set(False);src.hide_render=False
    bm=bmesh.new();bm.from_mesh(src.data)
    bmesh.ops.symmetrize(bm,input=list(bm.verts)+list(bm.edges)+list(bm.faces),direction='-X',dist=1e-7)
    bm.to_mesh(src.data);bm.free()
    oldmat=src.data.materials[0]
    source_image=next(n.image for n in oldmat.node_tree.nodes if n.type=='TEX_IMAGE' and n.image)
    source_mat=bpy.data.materials.new('Roach_Texture_Projection');source_mat.use_nodes=True
    nodes=source_mat.node_tree.nodes;nodes.clear()
    out=nodes.new('ShaderNodeOutputMaterial');em=nodes.new('ShaderNodeEmission');tex=nodes.new('ShaderNodeTexImage');tex.image=source_image
    source_mat.node_tree.links.new(tex.outputs['Color'],em.inputs['Color'])
    source_mat.node_tree.links.new(em.outputs[0],out.inputs['Surface'])
    src.data.materials.clear();src.data.materials.append(source_mat)
    # New UVs remove dependence on the fragmented original layout.
    active(obj)
    while obj.data.uv_layers:obj.data.uv_layers.remove(obj.data.uv_layers[0])
    obj.data.uv_layers.new(name='AW_UV')
    # Reserve room in the upload budget for the vertices duplicated at UV seams.
    mesh=obj.data
    import numpy as np
    np.savez(WORK/'uv_input.npz',vertices=np.array([v.co[:] for v in mesh.vertices],dtype=np.float32),faces=np.array([p.vertices[:] for p in mesh.polygons],dtype=np.uint32))
    subprocess.run([CONFIG.get('uv_executable','uv'),'run','--python','3.12','--with','xatlas==0.0.11','--with','numpy','python',str(Path(__file__).with_name('atlas_roach.py')),str(WORK)],check=True)
    atlas_uv=np.load(WORK/'uv_output.npz')['uv']
    mesh.uv_layers.active.data.foreach_set('uv',atlas_uv.ravel())
    # Check at the actual texture resolution and isolate any tiny folded UV faces.
    uv=mesh.uv_layers.active.data
    uv_report,bad=uv_coverage(mesh)
    repaired=0
    if bad:
        log('isolating_folded_uv_faces',len(bad))
        assert len(bad)<100
        for loop in uv:loop.uv.y=loop.uv.y*.96+.04
        for j,fi in enumerate(sorted(bad)):
            face=mesh.polygons[fi];p=[mesh.vertices[i].co for i in face.vertices]
            a=p[1]-p[0];b=p[2]-p[0];ax=a.normalized()
            q=np.array([[0,0],[a.length,0],[b.dot(ax),a.cross(b).length/a.length]])
            q-=q.min(axis=0);q*=.006/max(q.max(),1e-12)
            q+=np.array([.003+(j%100)*.009,.015])
            for li,co in zip(face.loop_indices,q):uv[li].uv=co
        repaired=len(bad)
        uv_report,bad=uv_coverage(mesh)
    uv_report.update(uv_split_vertices=len({(l.vertex_index,round(uv[l.index].uv.x,7),round(uv[l.index].uv.y,7)) for l in mesh.loops}),isolated_folded_faces=repaired)
    log('uv_validation',uv_report)
    (WORK/'08_uv_validation.json').write_text(json.dumps(uv_report,indent=2),encoding='utf-8')
    assert uv_report['overlapping_pixels']==0, 'UV overlap detected'
    assert uv_report['uv_split_vertices']<20000, 'UV split vertex budget exceeded'
    mat=bpy.data.materials.new('Roach_AW_Material');mat.use_nodes=True
    mat.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value=.52
    mat.node_tree.nodes.get('Principled BSDF').inputs['Metallic'].default_value=0
    img=bpy.data.images.new('Roach_AW_BaseColor',width=4096,height=4096,alpha=False)
    img.generated_color=(.15,.06,.02,1)
    node=mat.node_tree.nodes.new('ShaderNodeTexImage');node.image=img
    mat.node_tree.nodes.active=node
    obj.data.materials.clear();obj.data.materials.append(mat)
    for face in obj.data.polygons:face.material_index=0;face.use_smooth=True
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=1;scene.cycles.device='CPU'
    scene.render.bake.use_selected_to_active=True
    scene.render.bake.cage_extrusion=.03
    scene.render.bake.max_ray_distance=.08
    scene.render.bake.margin=6
    active(obj);src.select_set(True)
    bpy.ops.object.bake(type='EMIT')
    img.filepath_raw=str(WORK/'cockroach_aw_ready_basecolor.png');img.file_format='PNG';img.save();img.pack()
    mat.node_tree.links.new(node.outputs['Color'],mat.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
    src.hide_set(True);src.hide_render=True
    active(obj)
    save('08_textured.blend')
    preview(obj,'08_textured',texture=True)


def export():
    bpy.ops.wm.open_mainfile(filepath=str(WORK/'08_textured.blend'))
    obj=bpy.data.objects['Roach_AW_Prepared'];active(obj)
    obj.name='Cockroach_AW_Ready';obj.data.name='Cockroach_AW_Watertight'
    for other in list(bpy.data.objects):
        if other!=obj:bpy.data.objects.remove(other,do_unlink=True)
    mat=obj.data.materials[0]
    img=next(n.image for n in mat.node_tree.nodes if n.type=='TEX_IMAGE')
    img.filepath_raw=str(ASSETS/'cockroach_aw_ready_basecolor.png');img.file_format='PNG';img.save()
    if not img.packed_file:img.pack()
    obj['source_file']='cockroach+3d+model.fbx'
    obj['preparation']='Anything World: head -Y, up +Z, bilateral mesh, six grounded feet, one watertight surface'
    obj['source_baseline_commit']=CONFIG.get('source_baseline_commit','not-specified')
    obj['requested_model_type']='cockroach'
    obj['requested_subcategory']='Beetle & Co'
    for area in (bpy.context.screen.areas if bpy.context.screen else []):
        if area.type=='VIEW_3D':
            sp=area.spaces.active;sp.shading.type='MATERIAL'
            sp.region_3d.view_location=Vector((0,0,.34))
            sp.region_3d.view_rotation=Vector((1.6,-2,1.31)).to_track_quat('Z','Y')
            sp.region_3d.view_distance=1.85
            sp.region_3d.view_perspective='ORTHO'
    bpy.context.scene.render.engine='CYCLES'
    blend=ASSETS/'roach_anything_world_ready.blend'
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(blend),compress=True)
    fbx=ASSETS/'cockroach_aw_ready_embedded.fbx'
    bpy.ops.export_scene.fbx(filepath=str(fbx),use_selection=True,object_types={'MESH'},
        axis_forward='-Z',axis_up='Y',apply_unit_scale=True,use_space_transform=True,
        path_mode='COPY',embed_textures=True,bake_anim=False,add_leaf_bones=False,
        use_mesh_modifiers=True,mesh_smooth_type='OFF')
    glb=ASSETS/'cockroach_aw_ready.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb),export_format='GLB',use_selection=True,
        export_animations=False,export_materials='EXPORT',export_image_format='AUTO')
    report=ROOT/'Reports'/'AnythingWorld';report.mkdir(parents=True,exist_ok=True)
    for name in ['00_source.json','08_bake_geometry.json','05_detail.json','08_uv_validation.json',
                 '00_source_top.png','00_source_side.png','00_source_perspective.png',
                 '08_textured_top.png','08_textured_side.png','08_textured_front.png','08_textured_perspective.png']:
        if (WORK/name).is_file():
            shutil.copy2(WORK/name,report/name)
    data=glb.read_bytes();length,kind=struct.unpack_from('<II',data,12)
    meta=json.loads(data[20:20+length])
    counts=[meta['accessors'][p['attributes']['POSITION']]['count'] for m in meta['meshes'] for p in m['primitives']]
    result={'blender_vertices':len(obj.data.vertices),'glb_vertex_counts':counts,
        'files':[{'path':str(p),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in [blend,fbx,glb,ASSETS/'cockroach_aw_ready_basecolor.png']]}
    (report/'delivery_manifest.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')
    log('delivery',result)


if __name__ == '__main__':
    stage=_case_args.stage
    if stage=='initial': initial()
    elif stage=='simplify': simplify()
    elif stage=='source_preview': preview(load_source(),'00_source',texture=True)
    elif stage=='cleanup': cleanup()
    elif stage=='surface': resolve_surface()
    elif stage=='ground': ground()
    elif stage=='bake': bake()
    elif stage=='export': export()
