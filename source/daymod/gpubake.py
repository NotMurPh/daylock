"""GPU sun baker (NVIDIA Warp): the same bakes as daymod/sunbake (Go), on the graphics card.

  python gpubake.py lightmap -geom DIR -out DIR -az A -el E [-cone 0.27] [-samples 64] [-skyvis 64] [-size 8192]
      -> DIR/vis.u8 ndl.u8 cov.u8 nrm.u8 sky.u8, same layout as `sunbake lightmap`
  points(geom, pts, az, el, samples, sky, cone) -> (n, 2) uint8 sun/sky visibility, same as `sunbake points`

Geometry comes from `sunbake export` (cast.f32 + lmtri.f32 next to geom.bin, refreshed automatically when geom.bin
changes). Sky visibility of the lightmap is shared with the Go baker's cache (<geom>/sky_<rays>_<size>.u8).
Same sampling as the Go baker: stratified texel jitter, 8 rays first and the full count only on shadow edges,
cone-sampled sun, cosine-weighted sky. Work is split into short GPU launches (the GPU also drives the screen and
Windows resets a GPU that is busy for more than ~2 s in one go).
"""
import os, sys, time, subprocess
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
UV_SCALE = 1.33331298828125   # lightmap UVs cover 0..0.75 (same constant as the Go baker)
CHUNK_RAYS = 64 << 20          # rays per GPU launch (each launch well under a second)


def _wp():
    import warp as wp
    wp.config.quiet = True
    wp.init()
    return wp


def _geom_key(geom):
    st = os.stat(os.path.join(geom, 'geom.bin'))
    return '%d %d' % (st.st_size, st.st_mtime_ns)


def load_geometry(geom):
    """caster triangles (n,9) and lightmapped triangles (m,24) float32, exported by `sunbake export` when stale"""
    keyf = os.path.join(geom, 'export.key')
    if not (os.path.exists(keyf) and open(keyf).read() == _geom_key(geom)):
        subprocess.run([os.path.join(HERE, 'sunbake', 'sunbake.exe'), 'export', '-geom', geom], check=True)
    cast = np.fromfile(os.path.join(geom, 'cast.f32'), np.float32).reshape(-1, 9)
    lm = np.fromfile(os.path.join(geom, 'lmtri.f32'), np.float32).reshape(-1, 24)
    return cast, lm


_KERNELS = {}


def _kernels(wp):
    if _KERNELS:
        return _KERNELS

    @wp.func
    def cone_dir(L: wp.vec3, lu: wp.vec3, lv: wp.vec3, cone: float, r1: float, r2: float):
        # random numbers come from the caller: a wp.func gets a COPY of the rng state, so drawing here would
        # give every sample the same numbers
        rr = cone * wp.sqrt(r1)
        ph = 6.283185307179586 * r2
        return wp.normalize(L * wp.cos(rr) + lu * (wp.sin(rr) * wp.cos(ph)) + lv * (wp.sin(rr) * wp.sin(ph)))

    @wp.func
    def cos_dir(n: wp.vec3, r1: float, r2: float):
        a = wp.vec3(1.0, 0.0, 0.0)
        if wp.abs(n[0]) > 0.9:
            a = wp.vec3(0.0, 1.0, 0.0)
        gu = wp.normalize(wp.cross(n, a))
        gv = wp.cross(n, gu)
        rr = wp.sqrt(r1)
        ph = 6.283185307179586 * r2
        return wp.normalize(n * wp.sqrt(1.0 - r1) + gu * (rr * wp.cos(ph)) + gv * (rr * wp.sin(ph)))

    @wp.func
    def bary(X: wp.vec3, Y: wp.vec3, area: float, px: float, py: float):
        w0 = ((X[1] - px) * (Y[2] - py) - (X[2] - px) * (Y[1] - py)) / area
        w1 = ((X[2] - px) * (Y[0] - py) - (X[0] - px) * (Y[2] - py)) / area
        return wp.vec3(w0, w1, 1.0 - w0 - w1)

    @wp.kernel
    def points_k(mesh: wp.uint64, pts: wp.array(dtype=wp.vec3), start: int, L: wp.vec3, lu: wp.vec3, lv: wp.vec3,
                 cone: float, S: int, skyN: int, seed: int, out: wp.array2d(dtype=wp.uint8)):
        i = start + wp.tid()
        st = wp.rand_init(seed, i)
        p = pts[i]
        hits = int(0)
        for s in range(S):
            # jitter the probe position a little (probes sit in a grid; avoid single-ray aliasing)
            j = wp.vec3((wp.randf(st) - 0.5) * 24.0, (wp.randf(st) - 0.5) * 24.0, (wp.randf(st) - 0.5) * 24.0)
            d = cone_dir(L, lu, lv, cone, wp.randf(st), wp.randf(st))
            if not wp.mesh_query_ray_anyhit(mesh, p + j, d, 80000.0):
                hits += 1
        out[i, 0] = wp.uint8((hits * 255 + S / 2) / S)
        if skyN > 0:
            sh = int(0)
            for s in range(skyN):
                d = cos_dir(wp.vec3(0.0, 0.0, 1.0), wp.randf(st), wp.randf(st))
                if not wp.mesh_query_ray_anyhit(mesh, p, d, 80000.0):
                    sh += 1
            out[i, 1] = wp.uint8((sh * 255 + skyN / 2) / skyN)

    @wp.kernel
    def raster_k(tri: wp.array2d(dtype=wp.float32), W: int, us: float, pas: int, cov0: wp.array(dtype=wp.uint8),
                 owner: wp.array(dtype=wp.int32), cov: wp.array(dtype=wp.uint8)):
        """which triangle owns each lightmap texel (no rays): pass 0 texel centres inside the triangle, pass 1
        still-uncovered texels within ~0.75 texel of it (edge dilation) - same rules as the Go baker"""
        t = wp.tid()
        fW = float(W)
        X = wp.vec3(tri[t, 18] * us * fW, tri[t, 20] * us * fW, tri[t, 22] * us * fW)
        Y = wp.vec3(tri[t, 19] * us * fW, tri[t, 21] * us * fW, tri[t, 23] * us * fW)
        area = (X[1] - X[0]) * (Y[2] - Y[0]) - (X[2] - X[0]) * (Y[1] - Y[0])
        if wp.abs(area) < 1e-9:
            return
        x0 = wp.max(int(wp.floor(wp.min(wp.min(X[0], X[1]), X[2]) - 1.0)), 0)
        x1 = wp.min(int(wp.ceil(wp.max(wp.max(X[0], X[1]), X[2]) + 1.0)), W - 1)
        y0 = wp.max(int(wp.floor(wp.min(wp.min(Y[0], Y[1]), Y[2]) - 1.0)), 0)
        y1 = wp.min(int(wp.ceil(wp.max(wp.max(Y[0], Y[1]), Y[2]) + 1.0)), W - 1)
        el0 = wp.sqrt((X[2] - X[1]) * (X[2] - X[1]) + (Y[2] - Y[1]) * (Y[2] - Y[1]))
        el1 = wp.sqrt((X[0] - X[2]) * (X[0] - X[2]) + (Y[0] - Y[2]) * (Y[0] - Y[2]))
        el2 = wp.sqrt((X[1] - X[0]) * (X[1] - X[0]) + (Y[1] - Y[0]) * (Y[1] - Y[0]))
        aa = wp.abs(area)
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                o = y * W + x
                b = bary(X, Y, area, float(x) + 0.5, float(y) + 0.5)
                if pas == 0:
                    if b[0] >= 0.0 and b[1] >= 0.0 and b[2] >= 0.0:
                        owner[o] = t
                        cov[o] = wp.uint8(1)
                else:
                    if cov0[o] == wp.uint8(0):
                        if b[0] * aa / el0 >= -0.75 and b[1] * aa / el1 >= -0.75 and b[2] * aa / el2 >= -0.75:
                            owner[o] = t
                            cov[o] = wp.uint8(2)

    @wp.kernel
    def shade_k(mesh: wp.uint64, tri: wp.array2d(dtype=wp.float32), W: int, us: float, texels: wp.array(dtype=wp.int32),
                start: int, owner: wp.array(dtype=wp.int32), L: wp.vec3, lu: wp.vec3, lv: wp.vec3, cone: float, S: int,
                adaptive: int, skyN: int, seed: int, vis: wp.array(dtype=wp.uint8), ndl: wp.array(dtype=wp.uint8),
                nrm: wp.array(dtype=wp.uint8), sky: wp.array(dtype=wp.uint8)):
        """the rays of one covered texel (one GPU thread per texel)"""
        o = texels[start + wp.tid()]
        t = owner[o]
        x = o % W
        y = o / W
        fW = float(W)
        P0 = wp.vec3(tri[t, 0], tri[t, 1], tri[t, 2]); P1 = wp.vec3(tri[t, 3], tri[t, 4], tri[t, 5]); P2 = wp.vec3(tri[t, 6], tri[t, 7], tri[t, 8])
        N0 = wp.vec3(tri[t, 9], tri[t, 10], tri[t, 11]); N1 = wp.vec3(tri[t, 12], tri[t, 13], tri[t, 14]); N2 = wp.vec3(tri[t, 15], tri[t, 16], tri[t, 17])
        X = wp.vec3(tri[t, 18] * us * fW, tri[t, 20] * us * fW, tri[t, 22] * us * fW)
        Y = wp.vec3(tri[t, 19] * us * fW, tri[t, 21] * us * fW, tri[t, 23] * us * fW)
        area = (X[1] - X[0]) * (Y[2] - Y[0]) - (X[2] - X[0]) * (Y[1] - Y[0])
        ng = wp.normalize(wp.cross(P1 - P0, P2 - P0))
        if wp.dot(ng, N0 + N1 + N2) < 0.0:
            ng = -ng
        b = bary(X, Y, area, float(x) + 0.5, float(y) + 0.5)
        nc = wp.normalize(N0 * b[0] + N1 * b[1] + N2 * b[2])
        nd = wp.dot(nc, L)
        st = wp.rand_init(seed, o)
        hits = int(0)
        ns = int(0)
        if wp.dot(ng, L) > 0.0 and nd > -0.05:
            for s in range(S):
                jx = wp.randf(st)
                jy = wp.randf(st)
                if s < 8:
                    jx = (float(s & 1) + jx) * 0.5
                    jy = (float((s >> 1) & 1) + jy) * 0.5
                if s == 8 and adaptive != 0 and (hits == 0 or hits == 8):
                    break
                ns += 1
                bb = bary(X, Y, area, float(x) + jx, float(y) + jy)
                bb = wp.vec3(wp.max(bb[0], 0.0), wp.max(bb[1], 0.0), wp.max(bb[2], 0.0))
                ssum = bb[0] + bb[1] + bb[2]
                if ssum <= 0.0:
                    bb = wp.vec3(1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
                    ssum = 1.0
                p = (P0 * bb[0] + P1 * bb[1] + P2 * bb[2]) / ssum
                d = cone_dir(L, lu, lv, cone, wp.randf(st), wp.randf(st))
                if not wp.mesh_query_ray_anyhit(mesh, p + ng * 1.0 + d * 0.5, d, 80000.0):
                    hits += 1
        vis[o] = wp.uint8((hits * 255 + ns / 2) / wp.max(ns, 1))
        if skyN > 0:
            pc = P0 * b[0] + P1 * b[1] + P2 * b[2]
            sh = int(0)
            for s in range(skyN):
                d = cos_dir(ng, wp.randf(st), wp.randf(st))
                if not wp.mesh_query_ray_anyhit(mesh, pc + ng * 1.0, d, 80000.0):
                    sh += 1
            sky[o] = wp.uint8((sh * 255 + skyN / 2) / skyN)
        ndl[o] = wp.uint8(wp.max(nd, 0.0) * 255.0 + 0.5)
        nrm[o * 3] = wp.uint8(nc[0] * 127.0 + 128.0)
        nrm[o * 3 + 1] = wp.uint8(nc[1] * 127.0 + 128.0)
        nrm[o * 3 + 2] = wp.uint8(nc[2] * 127.0 + 128.0)

    _KERNELS.update(points=points_k, raster=raster_k, shade=shade_k)
    return _KERNELS


def _sun(az, el):
    a, e = np.radians(az), np.radians(el)
    L = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)], np.float32)
    t = np.array([0, 0, 1], np.float32) if abs(L[2]) < 0.9 else np.array([1, 0, 0], np.float32)
    u = np.cross(L, t); u /= np.linalg.norm(u); v = np.cross(L, u)
    return L, u.astype(np.float32), v.astype(np.float32)


_MESH = {}


def _mesh(wp, geom):
    """ray-tracing structure of a map's casters, built once per process (Midtown: ~17 s, the slowest step)"""
    key = (os.path.abspath(geom), _geom_key(geom))
    if key not in _MESH:
        _MESH.clear()
        cast, _ = load_geometry(geom)
        pts = wp.array(cast.reshape(-1, 3), dtype=wp.vec3, device='cuda:0')
        idx = wp.array(np.arange(len(cast) * 3, dtype=np.int32), dtype=wp.int32, device='cuda:0')
        # 'sah' traces ~100x faster than 'lbvh' on these maps (lbvh only builds faster)
        _MESH[key] = wp.Mesh(points=pts, indices=idx, bvh_constructor='sah')
    return _MESH[key]


def points(geom, pts, az, el, samples=32, sky=64, cone_deg=1.2, seed=777):
    """sun + sky visibility for points (n,3) -> (n,2) uint8, like `sunbake points`"""
    wp = _wp(); K = _kernels(wp)
    t0 = time.time()
    mesh = _mesh(wp, geom)
    L, lu, lv = _sun(az, el)
    dp = wp.array(np.asarray(pts, np.float32).reshape(-1, 3), dtype=wp.vec3, device='cuda:0')
    out = wp.zeros((len(dp), 2), dtype=wp.uint8, device='cuda:0')
    step = CHUNK_RAYS // max(samples + sky, 1)
    for s0 in range(0, len(dp), step):
        wp.launch(K['points'], dim=min(step, len(dp) - s0), inputs=[mesh.id, dp, s0, wp.vec3(*L), wp.vec3(*lu), wp.vec3(*lv),
                                                                  float(np.radians(cone_deg)), samples, sky, seed, out], device='cuda:0')
        wp.synchronize()
    res = out.numpy()
    print('[gpu %.1fs] points %d done' % (time.time() - t0, len(dp)), flush=True)
    return res


def lightmap(geom, out_dir, az, el, cone_deg=0.27, samples=64, skyvis=64, size=8192, seed=12345):
    wp = _wp(); K = _kernels(wp)
    t0 = time.time()
    mesh = _mesh(wp, geom)
    _, lm = load_geometry(geom)
    tri = wp.array(lm, dtype=wp.float32, device='cuda:0')
    print('[gpu %.1fs] loaded %d casters, %d lightmapped triangles' % (time.time() - t0, mesh.points.shape[0] // 3, len(lm)), flush=True)
    n = size * size
    # sky visibility depends only on the geometry: shared cache with the Go baker
    skyc = os.path.join(geom, 'sky_%d_%d.u8' % (skyvis, size))
    sky_cached = skyvis > 0 and os.path.exists(skyc) and os.path.exists(skyc + '.key') and \
        open(skyc + '.key').read() == _geom_key(geom) and os.path.getsize(skyc) == n
    arrs = {k: wp.zeros(n * (3 if k == 'nrm' else 1), dtype=wp.uint8, device='cuda:0') for k in ('vis', 'ndl', 'cov', 'nrm', 'sky')}
    owner = wp.zeros(n, dtype=wp.int32, device='cuda:0')
    L, lu, lv = _sun(az, el)
    for pas in (0, 1):   # which triangle owns each texel (cheap, no rays)
        cov0 = wp.clone(arrs['cov'])
        wp.launch(K['raster'], dim=len(lm), inputs=[tri, size, UV_SCALE, pas, cov0, owner, arrs['cov']], device='cuda:0')
        wp.synchronize()
    texels = np.flatnonzero(arrs['cov'].numpy()).astype(np.int32)
    dt = wp.array(texels, dtype=wp.int32, device='cuda:0')
    print('[gpu %.1fs] %d texels to trace' % (time.time() - t0, len(texels)), flush=True)
    sky_n = 0 if sky_cached else skyvis
    step = CHUNK_RAYS // (samples // 4 + sky_n + 8)
    adaptive = int(os.environ.get('SUNBAKE_FULL') != '1')
    for s0 in range(0, len(texels), step):
        wp.launch(K['shade'], dim=min(step, len(texels) - s0),
                  inputs=[mesh.id, tri, size, UV_SCALE, dt, s0, owner, wp.vec3(*L), wp.vec3(*lu), wp.vec3(*lv),
                          float(np.radians(cone_deg)), samples, adaptive, sky_n, seed,
                          arrs['vis'], arrs['ndl'], arrs['nrm'], arrs['sky']], device='cuda:0')
        wp.synchronize()
    print('[gpu %.1fs] traced' % (time.time() - t0), flush=True)
    os.makedirs(out_dir, exist_ok=True)
    for k in ('vis', 'ndl', 'cov', 'nrm'):
        arrs[k].numpy().tofile(os.path.join(out_dir, k + '.u8'))
    if skyvis > 0:
        if sky_cached:
            import shutil
            shutil.copyfile(skyc, os.path.join(out_dir, 'sky.u8'))
            print('sky visibility from cache', skyc)
        else:
            s = arrs['sky'].numpy(); s.tofile(os.path.join(out_dir, 'sky.u8')); s.tofile(skyc)
            open(skyc + '.key', 'w').write(_geom_key(geom))
    print('covered texels %d (%.1f%%)  [gpu %.1fs total]' % (len(texels), 100 * len(texels) / n, time.time() - t0), flush=True)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('mode', choices=['lightmap'])
    ap.add_argument('-geom', required=True); ap.add_argument('-out', required=True)
    ap.add_argument('-az', type=float, required=True); ap.add_argument('-el', type=float, required=True)
    ap.add_argument('-cone', type=float, default=1.0); ap.add_argument('-samples', type=int, default=8)
    ap.add_argument('-skyvis', type=int, default=0); ap.add_argument('-size', type=int, default=8192)
    a = ap.parse_args()
    lightmap(a.geom, a.out, a.az, a.el, a.cone, a.samples, a.skyvis, a.size)
