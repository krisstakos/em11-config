#!/usr/bin/python3
"""Builds em11/mouse.model, the 3D model of the mouse. Needs numpy and scipy; the app does not.

Coordinates follow the reference drawing in em11/picture.py: x to the right and y towards the
wrist as seen from above, z up from the desk. The body is a distance field made of two stacks of
cross-sections (the body and the thumb wing), turned into a mesh with surface nets. Button outlines are not modelled:
they are stored as small distance-field textures that the shader projects onto the body, which
keeps their edges sharp on a light mesh.
"""
import json
import os
import re
import struct
import sys
import zlib
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicSpline, PchipInterpolator
from scipy.ndimage import distance_transform_edt, gaussian_filter, map_coordinates

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from em11.picture import HOTSPOTS  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "em11" / "mouse.model"
STEP = 2.4
TALL = 0.885  # the reference drawing is stretched: the real mouse is 153.9 x 85.8 x 74.9 mm
ORIGIN = np.array([88.0, 86.0, -9.0])
SHAPE = (118, 195, 98)
BODY, SCROLL_WHEEL, THUMB_WHEEL = 0, 1, 2


def smooth_max(a, b, k):
    h = np.clip(0.5 + 0.5 * (a - b) / k, 0, 1)
    return b + (a - b) * h + k * h * (1 - h)


def smooth_min(a, b, k):
    return -smooth_max(-a, -b, k)


def to_distance(f):
    """Scale an implicit function so that it is roughly a distance near its surface."""
    g = np.sqrt(sum(d ** 2 for d in np.gradient(f, STEP)))
    return f / np.maximum(g, 1e-3)


# Cross-sections of the body from front to back, each from the desk on the thumb side, over the
# crease along the top (the 8th point), and down the finger side to the desk again. (y, points)
SECTIONS = [
    (100, [(217, 0), (215, 12), (210, 50), (206, 100), (202, 135), (199, 165), (200, 176), (205, 182),
           (216, 176), (224, 160), (229, 130), (232, 60), (234, 12), (234, 0)]),
    (118, [(217, 0), (215, 12), (207, 50), (196, 100), (187, 138), (181, 166), (182, 182), (189, 193),
           (218, 181), (238, 160), (250, 130), (256, 60), (258, 12), (258, 0)]),
    (147, [(224, 0), (221, 12), (208, 50), (193, 100), (181, 145), (174, 180), (179, 199), (198, 213),
           (225, 192), (247, 163), (263, 127), (273, 60), (280, 12), (280, 0)]),
    (180, [(236, 0), (234, 12), (224, 50), (211, 100), (195, 148), (177, 185), (184, 209), (209, 226),
           (235, 201), (257, 168), (274, 127), (287, 60), (296, 12), (296, 0)]),
    (215, [(240, 0), (238, 12), (232, 50), (224, 100), (209, 150), (183, 188), (190, 214), (216, 234),
           (242, 208), (265, 173), (283, 130), (300, 60), (311, 12), (311, 0)]),
    (257, [(240, 0), (238, 12), (230, 50), (222, 100), (212, 150), (189, 190), (195, 217), (217, 239),
           (245, 211), (270, 174), (291, 128), (311, 55), (324, 12), (324, 0)]),
    (273, [(142, 0), (142, 12), (148, 50), (145, 100), (138, 148), (145, 176), (181, 209), (216, 239),
           (245, 211), (271, 172), (294, 124), (316, 50), (329, 12), (329, 0)]),
    (300, [(139, 0), (139, 12), (148, 50), (149, 100), (143, 150), (149, 183), (181, 212), (213, 236),
           (243, 206), (271, 162), (299, 107), (323, 45), (338, 12), (338, 0)]),
    (327, [(131, 0), (131, 12), (145, 45), (153, 95), (151, 148), (156, 188), (179, 212), (205, 231),
           (237, 196), (266, 143), (291, 88), (318, 38), (343, 12), (343, 0)]),
    (348, [(126, 0), (126, 12), (142, 42), (153, 88), (160, 135), (166, 174), (175, 201), (190, 214),
           (222, 180), (256, 122), (286, 76), (318, 33), (346, 11), (346, 0)]),
    (365, [(117, 0), (117, 12), (134, 38), (149, 76), (162, 114), (174, 145), (184, 163), (199, 170),
           (226, 145), (258, 104), (290, 64), (322, 28), (347, 11), (347, 0)]),
    (382, [(112, 0), (112, 11), (130, 35), (147, 66), (164, 95), (180, 116), (194, 128), (209, 131),
           (234, 115), (263, 86), (294, 54), (324, 25), (347, 11), (347, 0)]),
    (414, [(109, 0), (109, 10), (128, 28), (148, 50), (168, 69), (188, 82), (204, 86), (219, 86),
           (242, 81), (268, 64), (297, 41), (325, 20), (344, 10), (344, 0)]),
    (446, [(115, 0), (115, 10), (134, 20), (154, 34), (174, 45), (194, 52), (209, 53), (222, 53),
           (243, 50), (268, 41), (294, 28), (318, 16), (336, 10), (336, 0)]),
    (474, [(124, 0), (124, 9), (143, 14), (160, 21), (178, 27), (196, 31), (210, 32), (223, 32),
           (243, 30), (265, 25), (288, 18), (307, 12), (326, 9), (326, 0)]),
    (501, [(141, 0), (141, 9), (160, 11), (173, 14), (187, 16), (201, 18), (212, 18), (224, 18),
           (240, 18), (257, 16), (275, 13), (289, 11), (305, 9), (305, 0)]),
    (535, [(180, 0), (180, 8), (188, 10), (196, 11), (204, 12), (212, 13), (219, 13), (226, 13),
           (235, 13), (245, 12), (255, 11), (264, 10), (272, 8), (272, 0)]),
]
# The thumb wing in front of the point where it joins the body: outer face, top edge, inner face.
WING = [
    (180, [(126, 0), (126, 12), (132, 60), (130, 105), (126, 143), (130, 153), (152, 154), (168, 110),
           (180, 45), (203, 16), (238, 14)]),
    (218, [(134, 0), (134, 12), (140, 60), (137, 108), (131, 147), (135, 158), (157, 160), (173, 110),
           (185, 45), (205, 16), (238, 14)]),
    (250, [(139, 0), (139, 12), (145, 55), (142, 105), (136, 148), (141, 165), (166, 172), (181, 115),
           (192, 45), (208, 16), (238, 14)]),
    (290, [(144, 0), (144, 12), (150, 50), (149, 100), (143, 148), (149, 178), (172, 190), (186, 120),
           (194, 45), (208, 16), (238, 14)]),
]
SHOULDER = 5  # the edge between the outer face of the wing and the top
CREASE = 7
# Outlines as (y, z), seen from the thumb side: the whole mouse, and the wing in front of it.
SIDE = [(156, -30), (155, 0), (136, 10), (121, 31), (112, 70), (107, 119), (107, 157), (117, 184),
        (142, 206), (180, 222), (229, 234), (261, 237), (294, 236), (327, 227), (347, 213), (356, 192),
        (362, 173), (381, 129), (414, 87), (446, 54), (474, 33), (501, 19), (517, 14), (560, 12),
        (560, -30)]
WING_SIDE = [(236, -30), (234, 4), (218, 18), (199, 48), (189, 86), (186, 118), (190, 140), (201, 151),
             (229, 159), (261, 165), (310, 184), (337, 200), (352, 214), (380, 214), (380, -30)]
# Outline from above.
TOP = [(215, 102), (240, 106), (267, 128), (288, 163), (310, 212), (329, 272), (343, 327), (347, 381),
       (338, 440), (326, 470), (308, 495), (279, 518), (226, 531), (171, 518), (140, 495), (122, 470), (113, 443), (109, 414),
       (111, 392), (122, 354), (139, 321), (143, 302), (139, 267), (131, 218), (126, 188), (130, 160),
       (174, 160), (175, 147), (188, 120), (200, 106)]
# The satin panel beside the crease, from above; it is open towards the front and the thumb.
SATIN = [(170, 60), (176, 100), (188, 117), (198, 147), (209, 180), (216, 212), (217, 240), (216, 272),
         (213, 299), (206, 327), (198, 340), (188, 349), (174, 352), (160, 353), (60, 353), (60, 60)]


def spline(points, steps=14):
    """A smooth curve through points, spaced by distance so that it does not overshoot."""
    p = np.asarray(points, float)
    t = np.concatenate([[0], np.cumsum(np.sqrt(np.linalg.norm(np.diff(p, axis=0), axis=1)) + 1e-6)])
    fine = np.concatenate([np.linspace(a, b, steps, endpoint=False) for a, b in zip(t, t[1:])] + [t[-1:]])
    return CubicSpline(t, p, bc_type="natural")(fine)


def polygon_distance(px, py, polygon):
    """Signed distance to a closed polygon, negative inside."""
    a = np.asarray(polygon, float)
    b = np.roll(a, -1, axis=0)
    best = np.full(px.shape, 1e9)
    inside = np.zeros(px.shape, bool)
    for (ax, ay), (bx, by) in zip(a, b):
        ex, ey = bx - ax, by - ay
        size = ex * ex + ey * ey
        if size < 1e-12:
            continue
        t = np.clip(((px - ax) * ex + (py - ay) * ey) / size, 0, 1)
        best = np.minimum(best, (px - ax - t * ex) ** 2 + (py - ay - t * ey) ** 2)
        if ay != by:
            inside ^= ((ay > py) != (by > py)) & (px < ex * (py - ay) / ey + ax)
    return np.where(inside, -1, 1) * np.sqrt(best)


def profile(points, corners):
    """A smooth curve that breaks at the given points."""
    at = [0, *corners, len(points) - 1]
    pieces = [spline(points[a:b + 1])[:-1] for a, b in zip(at, at[1:])]
    return np.vstack([*pieces, points[-1:]])


def cross_section(job):
    """Signed distances on one slice of the grid. corners: {point: sharpness from 0 to 1}"""
    points, corners, xs, zs = job
    curve, used = profile(points, []), []
    for corner, sharpness in sorted(corners.items(), reverse=True):
        used = sorted([*used, corner])
        curve = curve + (profile(points, used) - curve) * sharpness
    ring = np.vstack([curve[0] - [0, 30], curve, curve[-1] - [0, 30]])  # go on below the desk
    return polygon_distance(xs, zs, ring)


def loft(x, y, z, sections, corners, pool):
    """Stack cross-sections, interpolated along y, into a field. corners: {point: sharpness(y)}"""
    keys = [k for k, _ in sections]
    between = PchipInterpolator(keys, np.array([p for _, p in sections], float), axis=0)

    def points(v):
        out = between(np.clip(v, keys[0], keys[-1]))
        if CREASE < len(out) - 5:  # iron out the finger side, which has no steps along y
            near = np.clip(v + np.arange(-24, 25, 4), keys[0], keys[-1])
            weights = np.exp(-(near - v) ** 2 / 200)
            out[CREASE + 1:] = np.tensordot(weights / weights.sum(), between(near), 1)[CREASE + 1:]
        return out
    jobs = [(points(v), {c: float(f(v)) for c, f in corners.items()},
             x[:, i, :], z[:, i, :]) for i, v in enumerate(y[0, :, 0])]
    return np.stack(pool.map(cross_section, jobs, chunksize=8), axis=1)


def closed(points, steps=8):
    p = np.asarray(points, float)
    return spline(np.vstack([p, p[:1]]), steps)[:-1]


def body_field(x, y, z, pool):
    z = z / TALL
    side = polygon_distance(y[0], z[0], spline(SIDE[1:-2], 6).tolist() + SIDE[-2:] + SIDE[:1])[None]
    wing_side = polygon_distance(
        y[0], z[0], spline(WING_SIDE[1:-2], 6).tolist() + WING_SIDE[-2:] + WING_SIDE[:1])[None]
    top = polygon_distance(x[:, :, 0], y[:, :, 0], closed(TOP))[:, :, None]
    hump = smooth_max(to_distance(loft(x, y, z, SECTIONS, {
        CREASE: lambda v: np.interp(v, [335, 375], [1, 0]),
        SHOULDER: lambda v: np.interp(v, [262, 272, 325, 350], [0, 1, 1, 0])}, pool)), side - 2, 9)
    hump = smooth_max(hump, top - 3, 4)
    wing = smooth_max(to_distance(loft(x, y, z, WING, {5: lambda v: 1, 6: lambda v: 0.7}, pool)), wing_side, 3)
    wing = smooth_max(wing, y - 288, 6)
    return smooth_max(smooth_min(hump, wing, 5), -z, 4)


def satin(p):
    """Signed distance to the edge of the satin panel, positive on it."""
    x, y, z = p.T
    z = z / TALL
    # In front the crease runs down the nose, leaning towards the fingers with the whole body.
    crest = np.interp(y, [105, 118, 147, 180, 215, 257], [180, 193, 213, 226, 234, 239])
    lean = np.clip(crest - z, 0, 230) * 0.38 * np.interp(y, [255, 300], [1, 0])
    from_above = -polygon_distance(x - lean, y, spline(SATIN[:-2], 6).tolist() + SATIN[-2:])
    outline = polygon_distance(y, z, spline(WING_SIDE[1:-2], 6).tolist() + WING_SIDE[-2:] + WING_SIDE[:1])
    split = np.interp(y, [186, 218, 250, 262, 275], [150, 158, 167, 180, 260])  # inner edge of the wing
    return -smooth_max(-from_above, -np.maximum(outline, x - split), 8)


def occlusion(solid, p, n):
    """How open the surroundings of each surface point are, from 0 to 1."""
    shade = np.zeros(len(p))
    for reach, weight in ((7, 0.20), (15, 0.24), (30, 0.30), (55, 0.34)):
        shade += weight * np.clip(1 - solid.value(p + n * reach) / reach, 0, 1)
    return np.clip(1 - 1.25 * shade, 0, 1)


def surface_nets(f):
    inside = f < 0
    corners = np.stack(np.meshgrid([0, 1], [0, 1], [0, 1], indexing="ij"), -1).reshape(-1, 3)
    n = np.array(f.shape) - 1
    total, count = np.zeros((*n, 3)), np.zeros(n)
    cut = lambda a, c: a[c[0]:c[0] + n[0], c[1]:c[1] + n[1], c[2]:c[2] + n[2]]  # noqa: E731
    for c in corners:
        for axis in range(3):
            if c[axis]:
                continue
            d = c.copy()
            d[axis] = 1
            fa, fb = cut(f, c), cut(f, d)
            cross = cut(inside, c) != cut(inside, d)
            t = np.where(cross, fa / np.where(cross, fa - fb, 1), 0)
            p = np.broadcast_to(c.astype(float), (*n, 3)).copy()
            p[..., axis] = t
            total += p * cross[..., None]
            count += cross
    cells = np.argwhere(count > 0)
    index = np.full(n, -1)
    index[tuple(cells.T)] = np.arange(len(cells))
    verts = cells + (total[tuple(cells.T)] / count[tuple(cells.T)][:, None])
    quads = []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        a = np.take(inside, range(f.shape[axis] - 1), axis)
        b = np.take(inside, range(1, f.shape[axis]), axis)
        e = np.argwhere(a != b)
        e = e[(e[:, u] > 0) & (e[:, v] > 0) & (e[:, u] < n[u]) & (e[:, v] < n[v])]
        ring = []
        for du, dv in ((1, 1), (0, 1), (0, 0), (1, 0)):
            c = e.copy()
            c[:, u] -= du
            c[:, v] -= dv
            ring.append(index[tuple(c.T)])
        q = np.stack(ring, 1)
        flip = ~a[tuple(e.T)]
        q[flip] = q[flip][:, ::-1]
        quads.append(q)
    q = np.concatenate(quads)
    return verts, np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])


def unit(v):
    v = np.asarray(v, float)
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


class Field:
    def __init__(self, f):
        self.f = f
        self.grad = np.gradient(gaussian_filter(f, 0.65), STEP)

    def _at(self, a, p):
        return map_coordinates(a, ((np.atleast_2d(p) - ORIGIN) / STEP).T, order=1, mode="nearest")

    def value(self, p):
        return self._at(self.f, p)

    def normal(self, p):
        return unit(np.stack([self._at(g, p) for g in self.grad], -1))

    def hit(self, start, direction):
        """First surface point along a ray that starts outside."""
        ts = np.arange(0, 400, 0.5)
        pts = np.asarray(start, float) + ts[:, None] * unit(direction)
        inside = np.argmax(self.value(pts) < 0)
        assert inside > 0, (start, direction)
        return pts[inside]


def wheel(center, axis, radius, half, teeth):
    """A ribbed roller with rounded edges: vertices, normals, triangles."""
    axis = unit(axis)
    a = unit(np.cross(axis, [0.3, 0.2, 1.0]))
    b = np.cross(axis, a)
    profile = [(-half, radius * 0.35, (-1, 0)), (-half, radius * 0.86, (-1, 0.15)),
               (-half * 0.8, radius * 0.97, (-0.6, 0.8)), (-half * 0.6, radius, (0, 1)),
               (half * 0.6, radius, (0, 1)), (half * 0.8, radius * 0.97, (0.6, 0.8)),
               (half, radius * 0.86, (1, 0.15)), (half, radius * 0.35, (1, 0))]
    steps = teeth * 4
    verts, normals = [], []
    for k in range(steps):
        angle = 2 * np.pi * k / steps
        phase = (k % 4) / 4 * 2 * np.pi
        r_dir = np.cos(angle) * a + np.sin(angle) * b
        t_dir = -np.sin(angle) * a + np.cos(angle) * b
        for offset, r, (n_axis, n_r) in profile:
            rib = 1 + 0.022 * np.cos(phase) * (n_r > 0.5)
            verts.append(center + axis * offset + r_dir * r * rib)
            normals.append(unit(axis * n_axis + r_dir * n_r + t_dir * 0.75 * np.sin(phase) * (n_r > 0.5)))
    m, tris = len(profile), []
    for k in range(steps):
        for j in range(m - 1):
            p, q = k * m + j, ((k + 1) % steps) * m + j
            tris += [(p, q, p + 1), (p + 1, q, q + 1)]
    verts, normals, tris = np.array(verts), np.array(normals), np.array(tris)
    face = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
    if (face * normals[tris[:, 0]]).sum() < 0:
        tris = tris[:, ::-1]
    return verts, normals, tris


def flatten(path):
    """Points of a closed SVG path that uses only absolute M, L, C and Z."""
    pts = []
    for cmd, args in re.findall(r"([MLCZ])([^MLCZ]*)", path):
        v = np.array([float(n) for n in re.findall(r"-?\d+\.?\d*", args)]).reshape(-1, 2)
        if cmd in "ML":
            pts += list(v)
        elif cmd == "C":
            for i in range(0, len(v), 3):
                p0, (p1, p2, p3) = pts[-1], v[i:i + 3]
                for t in np.linspace(0, 1, 17)[1:]:
                    s = 1 - t
                    pts.append(s**3 * p0 + 3*s*s*t * p1 + 3*s*t*t * p2 + t**3 * p3)
    return np.array(pts)


def outline_texture(paths, x0, y0, w, h, reach=16):
    """One channel per path: 0.5 on the outline, more inside, less outside."""
    from PIL import Image, ImageDraw
    over, channels = 4, []
    for path in paths:
        image = Image.new("L", (w * over, h * over))
        points = [((x - x0) * over, (y - y0) * over) for x, y in flatten(path)]
        ImageDraw.Draw(image).polygon(points, fill=255)
        mask = np.asarray(image) > 0
        d = (distance_transform_edt(mask) - distance_transform_edt(~mask)) / over
        d = d.reshape(h, over, w, over).mean((1, 3))
        channels.append(np.clip(d / reach * 127.5 + 127.5, 0, 255).astype(np.uint8))
    return np.stack(channels, -1).tobytes()


# On the finger side, as (y, z) in real proportions: buttons, DPI button, slot around the wheel.
LEFT = "M80 250L255 250L256 214C258 195 266 175 270 153L238 146L184 134L80 95Z"
RIGHT = ("M80 95L184 134L238 146L270 153C276 130 275 108 265 90C256 74 238 67 199 58L80 36Z")
DPI = ("M228 135L252 140.5C262 143 260 158 249 156L225 151C214 148 217 133 228 135Z")
WHEEL_SLOT = ("M161 118L210 129.5C216 131 213 147 207 146L158 134.5C152 133 155 117 161 118Z")
# On the thumb side, as (404 + z, y) in the reference drawing.
RECESS = ("M562 219C545 216 531 225 532 240L546 290C552 310 565 314 580 312L596 306L578 226Z")


def main():
    axes = [ORIGIN[i] + STEP * np.arange(SHAPE[i]) for i in range(3)]
    x, y, z = np.meshgrid(*axes, indexing="ij")
    with Pool(min(8, os.cpu_count() or 1)) as pool:
        f = body_field(x, y, z, pool)
    solid = Field(f)

    # Scroll wheel, between the two main buttons.
    p = solid.hit((400, 184, 134), (-1, 0, 0))
    n = solid.normal(p)[0]
    along = np.array([0, 1, 0.22]) - n * np.dot([0, 1, 0.22], n)
    along = unit(along)
    s_axis, s_center, s_radius = np.cross(along, n), p - n * 15, 25
    # Thumb wheel, on the upper edge of the wing.
    out = unit([-0.80, 0, 0.60])
    t_axis, t_radius = unit([0.125, 1, 0.2 * TALL]), 18.5
    t_center = np.array([158.0, 278.0, 163.0 * TALL])

    for center, axis, radius, half in ((s_center, s_axis, s_radius + 2.5, 8.5),
                                       (t_center, t_axis, t_radius + 2, 20.5)):
        d = np.stack([x - center[0], y - center[1], z - center[2]], -1)
        h = d @ axis
        r = np.sqrt(np.maximum((d ** 2).sum(-1) - h ** 2, 0))
        f = smooth_max(f, -np.maximum(r - radius, np.abs(h) - half), 2.5)
    solid = Field(f)

    verts, tris = surface_nets(f)
    verts = ORIGIN + verts * STEP
    for _ in range(2):
        verts -= solid.normal(verts) * np.clip(solid.value(verts), -1, 1)[:, None]
    clear = distance_transform_edt(np.pad(f, 20, mode="edge") > 0)[20:-20, 20:-20, 20:-20] * STEP
    air = Field(np.where(f > 0, clear, 0.0))
    parts = [(verts, solid.normal(verts), tris, BODY)]
    parts.append((*wheel(s_center, s_axis, s_radius, 7.5, 36), SCROLL_WHEEL))
    parts.append((*wheel(t_center, t_axis, t_radius, 19, 30), THUMB_WHEEL))

    vertex_data, index_data, base = [], [], 0
    for v, nrm, t, part in parts:
        if part == BODY:
            edges, openness = satin(v), occlusion(air, v, nrm)
        else:  # the flat ends of a wheel are plastic, the tread is metal
            axis = s_axis if part == SCROLL_WHEEL else t_axis
            edges, openness = np.where(np.abs(nrm @ axis) > 0.7, -20, 20), np.ones(len(v))
        edges = np.round(np.clip(edges, -40, 40) * 256).astype(int)
        packed = part + 4 * np.round(openness * 63).astype(int)
        for pos, no, edge, extra in zip(np.clip(np.round((v + [0, 0, 16]) * 64), 0, 65535).astype(int),
                                 np.round(nrm * 127).astype(int), edges, packed):
            vertex_data.append(struct.pack("<3Hh3bB", *pos, edge, *no, extra))
        index_data.append((t + base).astype("<u4").tobytes())
        base += len(v)

    # Where each button is and which way it faces, for the labels and for turning the model.
    anchors = {}
    for slot, spot in ((0, (205, 176)), (1, (195, 92)), (5, (238, 146))):
        anchors[slot] = solid.hit((400, *spot), (-1, 0, 0))
    for slot, (sx, sy) in ((4, (521, 252)), (3, (535, 295))):
        anchors[slot] = solid.hit((90, sy, (sx - 404) * TALL), (1, 0, 0))
    info = {slot: (p, solid.normal(p)[0]) for slot, p in anchors.items()}
    info[2] = (s_center + n * s_radius, n)
    side = np.cross(t_axis, out)
    side = side if side[2] > 0 else -side
    for slot, sign in ((12, 1), (13, -1)):
        direction = unit(out + sign * 0.55 * side)
        info[slot] = (t_center + direction * t_radius, direction)

    fingers = [LEFT, RIGHT, DPI, WHEEL_SLOT]
    lateral = [HOTSPOTS[4][0], HOTSPOTS[3][0], RECESS, RECESS]
    header = {
        "vertices": base, "indices": sum(len(p[2]) for p in parts) * 3,
        "tall": TALL, "fingers": [90, 25, 200, 210], "side": [470, 200, 150, 130],
        "dial": [round(float(c), 2) for c in solid.hit((180, 318, 280), (0, 0, -1))],
        "thumb_wheel": [*t_center.round(2), *side.round(4)],
        "anchors": {s: [round(float(c), 3) for c in (*p, *n)] for s, (p, n) in info.items()}}
    blobs = [b"".join(vertex_data), b"".join(index_data),
             outline_texture(fingers, *header["fingers"]), outline_texture(lateral, *header["side"])]
    head = json.dumps(header).encode()
    OUT.write_bytes(b"EM11" + struct.pack("<I", len(head)) + head + zlib.compress(b"".join(blobs), 9))
    print(f"{OUT.name}: {base} vertices, {header['indices'] // 3} triangles, "
          f"{OUT.stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()
