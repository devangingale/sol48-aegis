"""Quantized-mesh 1.0 encoding, oct-encoded vertex normals and RTIN simplification."""
from __future__ import annotations

import math
import struct

import numpy as np


MARS_A = 3_396_190.0
MARS_B = 3_376_200.0
_HEADER = struct.Struct("<3d2f4d3d")


def ecef(lat: np.ndarray, lon: np.ndarray, height: np.ndarray) -> np.ndarray:
    lat_r, lon_r = np.radians(lat), np.radians(lon)
    e2 = 1 - (MARS_B * MARS_B) / (MARS_A * MARS_A)
    n = MARS_A / np.sqrt(1 - e2 * np.sin(lat_r) ** 2)
    return np.stack(((n + height) * np.cos(lat_r) * np.cos(lon_r),
                     (n + height) * np.cos(lat_r) * np.sin(lon_r),
                     (n * (1 - e2) + height) * np.sin(lat_r)), axis=-1)


def _horizon_point(points: np.ndarray, centre: np.ndarray) -> np.ndarray:
    inv = np.array([1 / MARS_A, 1 / MARS_A, 1 / MARS_B])
    direction = centre * inv
    direction /= np.linalg.norm(direction)
    scaled = points * inv
    magnitude = np.linalg.norm(scaled, axis=1)
    magnitude = np.maximum(magnitude, 1.0)
    unit = scaled / np.maximum(np.linalg.norm(scaled, axis=1, keepdims=True), 1.0)
    cos_a = unit @ direction
    sin_a = np.linalg.norm(np.cross(unit, direction), axis=1)
    cos_b = 1.0 / magnitude
    sin_b = np.sqrt(np.maximum(magnitude * magnitude - 1.0, 0)) * cos_b
    denom = cos_a * cos_b - sin_a * sin_b
    if np.any(denom <= 0):
        return np.full(3, np.nan)
    return direction * float(np.max(1 / denom))


def oct_encode(normals: np.ndarray) -> np.ndarray:
    n = np.asarray(normals, dtype=np.float64)
    lengths = np.sum(np.abs(n), axis=1, keepdims=True)
    n = n / np.maximum(lengths, 1e-30)
    x, y, z = n[:, 0].copy(), n[:, 1].copy(), n[:, 2]
    neg = z < 0
    sx = np.where(x >= 0, 1.0, -1.0)
    sy = np.where(y >= 0, 1.0, -1.0)
    x2 = np.where(neg, (1 - np.abs(y)) * sx, x)
    y2 = np.where(neg, (1 - np.abs(x)) * sy, y)
    return np.rint(np.stack((x2 * 0.5 + 0.5, y2 * 0.5 + 0.5), axis=1) * 255).astype(np.uint8)


def oct_decode(encoded: np.ndarray) -> np.ndarray:
    f = np.asarray(encoded, dtype=np.float64) / 255 * 2 - 1
    x, y = f[:, 0], f[:, 1]
    z = 1 - np.abs(x) - np.abs(y)
    neg = z < 0
    x0, y0 = x.copy(), y.copy()
    x = np.where(neg, (1 - np.abs(y0)) * np.where(x0 >= 0, 1, -1), x0)
    y = np.where(neg, (1 - np.abs(x0)) * np.where(y0 >= 0, 1, -1), y0)
    out = np.stack((x, y, z), axis=1)
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-30)


def padded_grid_normals(sample, south: float, north: float, west: float, east: float,
                        posts: int) -> np.ndarray:
    """Compute ECEF vertex normals from one-post padded terrain samples."""
    spacing = (east - west) / (posts - 1)
    lat = np.linspace(south - spacing, north + spacing, posts + 2)
    lon = np.linspace(west - spacing, east + spacing, posts + 2)
    lat_g, lon_g = np.meshgrid(np.clip(lat, -90, 90), lon, indexing="ij")
    if callable(sample):
        h = np.asarray(sample(lat_g, lon_g), dtype=np.float64)
    else:
        h = np.asarray(sample, dtype=np.float64)
    if not np.isfinite(h).any():
        h[:] = 0
    else:
        h = np.where(np.isfinite(h), h, np.nanmean(h))
    p = ecef(lat_g, lon_g, h)
    east_tangent = p[1:-1, 2:] - p[1:-1, :-2]
    north_tangent = p[2:, 1:-1] - p[:-2, 1:-1]
    normals = np.cross(east_tangent, north_tangent).reshape(-1, 3)
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    radial = p[1:-1, 1:-1].reshape(-1, 3)
    radial /= np.maximum(np.linalg.norm(radial, axis=1, keepdims=True), 1e-30)
    return np.where(lengths > 1e-9, normals / np.maximum(lengths, 1e-30), radial).reshape(posts, posts, 3)


def _full_grid_triangles(posts: int) -> np.ndarray:
    row, col = np.indices((posts - 1, posts - 1))
    a = (row * posts + col).ravel()
    b, d = a + 1, a + posts
    return np.stack((np.stack((a, b, d), axis=1),
                     np.stack((b, d + 1, d), axis=1)), axis=1).reshape(-1, 3)


class Martini:
    """Martini RTIN mesh generator; grid size must be 2^n + 1."""

    def __init__(self, posts: int = 65):
        if posts < 3 or (posts - 1) & (posts - 2):
            raise ValueError("posts must be 2^n + 1")
        self.size = posts
        span = posts - 1
        self.n_tri = span * span * 2 - 2
        self.n_parent = self.n_tri - span * span
        self.coords = np.zeros((self.n_tri, 4), np.int32)
        for i in range(self.n_tri):
            tid = i + 2
            ax = ay = bx = by = cx = cy = 0
            if tid & 1:
                bx = by = cx = span
            else:
                ax = ay = cy = span
            tid >>= 1
            while tid > 1:
                mx, my = (ax + bx) >> 1, (ay + by) >> 1
                if tid & 1:
                    bx, by, ax, ay = ax, ay, cx, cy
                else:
                    ax, ay, bx, by = bx, by, cx, cy
                cx, cy = mx, my
                tid >>= 1
            self.coords[i] = (ax, ay, bx, by)

    def errors(self, heights: np.ndarray) -> np.ndarray:
        s, values = self.size, np.asarray(heights).reshape(-1)
        err = np.zeros(s * s, dtype=np.float64)
        for i in range(self.n_tri - 1, -1, -1):
            ax, ay, bx, by = self.coords[i]
            mx, my = (ax + bx) >> 1, (ay + by) >> 1
            cx, cy = mx + my - ay, my + ax - mx
            mid = my * s + mx
            err[mid] = max(err[mid], abs((values[ay * s + ax] + values[by * s + bx]) / 2 - values[mid]))
            if i < self.n_parent:
                lc = ((ay + cy) >> 1) * s + ((ax + cx) >> 1)
                rc = ((by + cy) >> 1) * s + ((bx + cx) >> 1)
                err[mid] = max(err[mid], err[lc], err[rc])
        return err

    def mesh(self, errors: np.ndarray, max_error: float) -> np.ndarray:
        s, m, triangles = self.size, self.size - 1, []

        def split(ax, ay, bx, by, cx, cy):
            mx, my = (ax + bx) >> 1, (ay + by) >> 1
            if abs(ax - cx) + abs(ay - cy) > 1 and errors[my * s + mx] > max_error:
                split(cx, cy, ax, ay, mx, my)
                split(bx, by, cx, cy, mx, my)
            else:
                triangles.append((ay * s + ax, by * s + bx, cy * s + cx))
        split(0, 0, m, m, m, 0)
        split(m, m, 0, 0, 0, m)
        return np.asarray(triangles, dtype=np.int64)


def _zigzag_delta(values: np.ndarray) -> np.ndarray:
    delta = np.diff(np.concatenate(([0], np.asarray(values, dtype=np.int64))))
    return ((delta << 1) ^ (delta >> 63)).astype(np.uint16)


def _unzigzag_delta(values: np.ndarray) -> np.ndarray:
    delta = (values.astype(np.int64) >> 1) ^ -(values.astype(np.int64) & 1)
    return np.cumsum(delta)


def _edge(indices: np.ndarray, key: np.ndarray) -> bytes:
    ordered = indices[np.argsort(key[indices], kind="stable")]
    return struct.pack("<I", len(ordered)) + ordered.astype("<u2").tobytes()


def skirt_edge_indices(u: np.ndarray, v: np.ndarray) -> dict[str, np.ndarray]:
    """Quantized-mesh boundary indices in protocol order, sorted along each edge."""
    u, v = np.asarray(u), np.asarray(v)
    return {"west": np.flatnonzero(u == 0)[np.argsort(v[u == 0], kind="stable")],
            "south": np.flatnonzero(v == 0)[np.argsort(u[v == 0], kind="stable")],
            "east": np.flatnonzero(u == 32767)[np.argsort(v[u == 32767], kind="stable")],
            "north": np.flatnonzero(v == 32767)[np.argsort(u[v == 32767], kind="stable")]} 


def encode_mesh(lat: np.ndarray, lon: np.ndarray, heights: np.ndarray,
                triangles: np.ndarray | tuple[np.ndarray, ...] | None = None,
                grid_normals: np.ndarray | None = None) -> bytes:
    """Encode a regular tile grid as quantized-mesh 1.0 + octvertexnormals."""
    h = np.asarray(heights, dtype=np.float64)
    if h.ndim != 2 or h.shape[0] != h.shape[1] or h.shape[0] < 2:
        raise ValueError("heights must be a square 2-D grid")
    if not np.isfinite(h).all():
        raise ValueError("heights must be finite before encoding")
    posts = h.shape[0]
    lat_g, lon_g = np.asarray(lat), np.asarray(lon)
    if lat_g.shape != h.shape or lon_g.shape != h.shape:
        raise ValueError("lat/lon grids must match heights")
    tris = _full_grid_triangles(posts) if triangles is None else np.asarray(triangles, dtype=np.int64)
    if tris.ndim == 3:
        tris = tris.reshape(-1, 3)
    if tris.ndim != 2 or tris.shape[1] != 3 or not len(tris):
        raise ValueError("triangles must be a non-empty array of vertex triplets")
    all_points = ecef(lat_g, lon_g, h).reshape(-1, 3)
    row, col = np.divmod(np.arange(posts * posts), posts)
    cross = (col[tris[:, 1]] - col[tris[:, 0]]) * (row[tris[:, 2]] - row[tris[:, 0]]) - \
            (row[tris[:, 1]] - row[tris[:, 0]]) * (col[tris[:, 2]] - col[tris[:, 0]])
    tris = np.where((cross < 0)[:, None], tris[:, [0, 2, 1]], tris)
    flat = tris.ravel()
    mapping = np.full(posts * posts, -1, np.int64)
    order = []
    for idx in flat:
        if mapping[idx] < 0:
            mapping[idx] = len(order)
            order.append(int(idx))
    order = np.asarray(order, dtype=np.int64)
    mesh_indices = mapping[flat]
    if len(order) > 65536:
        index_dtype = "<u4"
    else:
        index_dtype = "<u2"
    high_water, codes = 0, np.empty(len(mesh_indices), dtype=np.uint32)
    for i, index in enumerate(mesh_indices):
        codes[i] = high_water - index
        if index == high_water:
            high_water += 1
    hv, points = h.ravel()[order], all_points[order]
    u = np.rint(col[order] * 32767 / (posts - 1)).astype(np.int64)
    v = np.rint(row[order] * 32767 / (posts - 1)).astype(np.int64)
    hmin, hmax = float(hv.min()), float(hv.max())
    hq = np.zeros_like(u) if hmax == hmin else np.rint((hv - hmin) / (hmax - hmin) * 32767).astype(np.int64)
    low, high = points.min(0), points.max(0)
    centre = (low + high) / 2
    radius = float(np.max(np.linalg.norm(points - centre, axis=1)))
    head = _HEADER.pack(*centre, hmin, hmax, *centre, radius, *_horizon_point(points, centre))
    body = struct.pack("<I", len(order)) + _zigzag_delta(u).tobytes() + _zigzag_delta(v).tobytes() + _zigzag_delta(hq).tobytes()
    body += struct.pack("<I", len(mesh_indices) // 3) + codes.astype(index_dtype).tobytes()
    edges = skirt_edge_indices(u, v)
    for key in ("west", "south", "east", "north"):
        edge_key = v if key in ("west", "east") else u
        body += _edge(edges[key], edge_key)
    if grid_normals is None:
        face_indices = mesh_indices.reshape(-1, 3)
        face = np.cross(points[face_indices[:, 1]] - points[face_indices[:, 0]],
                        points[face_indices[:, 2]] - points[face_indices[:, 0]])
        normals = np.zeros_like(points)
        for j in range(3):
            np.add.at(normals, face_indices[:, j], face)
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        radial = points / np.maximum(np.linalg.norm(points, axis=1, keepdims=True), 1e-30)
        normals = np.where(lengths > 0, normals / np.maximum(lengths, 1e-30), radial)
    else:
        normals = np.asarray(grid_normals).reshape(-1, 3)[order]
    encoded_normals = oct_encode(normals)
    body += struct.pack("<BI", 1, len(encoded_normals) * 2) + encoded_normals.tobytes()
    return head + body


def decode_mesh(data: bytes) -> dict:
    """Decode fields needed by tests and tile QA from quantized-mesh bytes."""
    view = memoryview(data)
    if len(view) < _HEADER.size + 4:
        raise ValueError("truncated quantized-mesh data")
    header = _HEADER.unpack_from(view)
    cursor = _HEADER.size
    (count,) = struct.unpack_from("<I", view, cursor); cursor += 4
    if count < 3 or cursor + count * 6 > len(view):
        raise ValueError("invalid quantized-mesh vertex count")
    u = _unzigzag_delta(np.frombuffer(view[cursor:cursor + count * 2], dtype="<u2")); cursor += count * 2
    v = _unzigzag_delta(np.frombuffer(view[cursor:cursor + count * 2], dtype="<u2")); cursor += count * 2
    qh = _unzigzag_delta(np.frombuffer(view[cursor:cursor + count * 2], dtype="<u2")); cursor += count * 2
    (tri_count,) = struct.unpack_from("<I", view, cursor); cursor += 4
    dtype = np.dtype("<u2" if count <= 65536 else "<u4")
    index_count = tri_count * 3
    coded = np.frombuffer(view[cursor:cursor + index_count * dtype.itemsize], dtype=dtype).astype(np.int64)
    cursor += index_count * dtype.itemsize
    # The protocol's high-water mark advances exactly when a code is zero.
    # A cumulative count reproduces the sequential decoder without a Python
    # loop, which matters when validating hundreds of thousands of existing tiles.
    decoded_indices = np.cumsum(coded == 0, dtype=np.int64) - 1 - coded
    edges = {}
    for key in ("west", "south", "east", "north"):
        (n,) = struct.unpack_from("<I", view, cursor); cursor += 4
        edges[key] = np.frombuffer(view[cursor:cursor + n * 2], dtype="<u2").copy(); cursor += n * 2
    extensions = []
    while cursor < len(view):
        ext_id = view[cursor]; (length,) = struct.unpack_from("<I", view, cursor + 1); cursor += 5
        payload = bytes(view[cursor:cursor + length]); cursor += length
        extensions.append({"id": ext_id, "data": payload})
    hmin, hmax = header[3], header[4]
    heights = hmin + qh / 32767 * (hmax - hmin)
    normal = [e for e in extensions if e["id"] == 1]
    return {"vertex_count": count, "triangle_count": tri_count, "indices": decoded_indices.reshape(-1, 3),
            "u": u, "v": v, "quantized_heights": qh, "heights": heights,
            "height_min": hmin, "height_max": hmax, "edges": edges,
            "extensions": extensions, "normals": oct_decode(np.frombuffer(normal[0]["data"], dtype=np.uint8).reshape(-1, 2)) if normal else None}

