"""Generate triangle-corner UVs locally; no model data is sent to a service."""
import argparse
import importlib.metadata
import json
from pathlib import Path

import numpy as np
import xatlas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--resolution', type=int, default=4096)
    parser.add_argument('--padding', type=int, default=12)
    args = parser.parse_args()
    output = args.folder/'uv_output.npz'
    stats = args.folder/'atlas_stats.json'
    if output.exists() or stats.exists():
        raise FileExistsError('Atlas outputs already exist; use a fresh work directory')
    if args.resolution < 16 or args.padding < 0:
        parser.error('Invalid resolution/padding')
    with np.load(args.folder/'uv_input.npz', allow_pickle=False) as data:
        vertices = np.asarray(data['vertices'], dtype=np.float32)
        faces = np.asarray(data['faces'])
    if vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices) or not np.isfinite(vertices).all():
        raise ValueError('vertices must be a finite, nonempty N x 3 array')
    if faces.ndim != 2 or faces.shape[1] != 3 or not len(faces) or not np.issubdtype(faces.dtype, np.integer):
        raise ValueError('faces must be a nonempty integer M x 3 array')
    if faces.min() < 0 or faces.max() >= len(vertices):
        raise ValueError('Face index out of bounds')
    faces = faces.astype(np.uint32)
    atlas = xatlas.Atlas()
    atlas.add_mesh(vertices, faces)
    options = xatlas.PackOptions()
    options.resolution = args.resolution
    options.padding = args.padding
    atlas.generate(pack_options=options)
    mapping, indices, uv = atlas[0]
    if not np.array_equal(mapping[indices], faces):
        raise ValueError('Atlas changed face order; remap explicitly before using these UVs')
    corner_uv = uv[indices].reshape(-1, 2)
    if not np.isfinite(corner_uv).all():
        raise ValueError('Atlas returned invalid UVs')
    with output.open('xb') as stream:
        np.savez(stream, uv=corner_uv)
    report = {'version': importlib.metadata.version('xatlas'), 'vertices': len(mapping),
              'charts': atlas.get_mesh_chart_count(0), 'utilization': atlas.utilization,
              'width': atlas.width, 'height': atlas.height}
    with stats.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
    print('XATLAS='+json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
