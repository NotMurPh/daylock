"""GPU (NVIDIA Warp) versions of the build's slow parts. Same algorithms as the CPU code they replace:
  bc6h_encode(rgb (n,16,3) float)  == bc6h.encode   (single-region modes 11-14, PCA endpoints, best mode)
  bc1_encode(img (H,W,3) uint8)     == sunlight.bc1_encode (principal axis + least-squares refit)
available() is False without Warp or a CUDA GPU; callers then use the CPU code. DAYLOCK_CPU=1 forces CPU.
"""
import os
import numpy as np

_wp = None


def available():
    global _wp
    if os.environ.get('DAYLOCK_CPU') == '1':
        return False
    if _wp is None:
        try:
            import warp as wp
            wp.config.quiet = True
            wp.init()
            _wp = wp if wp.is_cuda_available() else False
        except Exception:
            _wp = False
    return bool(_wp)


_K = {}


def _kernels():
    if _K:
        return _K
    wp = _wp
    import bc6h

    # mode tables for modes 11..14 (index 0..3): value, precision, transformed, delta bits, bit layout
    modes = [bc6h.MODES[m] for m in (11, 12, 13, 14)]
    ne = max(len(d['entries']) for d in modes)
    ent = np.zeros((4, ne, 4), np.int32)
    nent = np.zeros(4, np.int32)
    info = np.zeros((4, 4), np.int32)   # val, prec, tr, delta
    for i, d in enumerate(modes):
        nent[i] = len(d['entries'])
        ent[i, :nent[i]] = d['entries']
        info[i] = (d['val'], d['prec'], int(d['tr']), d['delta'][0])
    _K['ent'] = wp.array(ent, dtype=wp.int32)
    _K['nent'] = wp.array(nent, dtype=wp.int32)
    _K['info'] = wp.array(info, dtype=wp.int32)
    _K['w4'] = wp.array(bc6h.W4.astype(np.int32), dtype=wp.int32)

    @wp.func
    def quant(u: int, prec: int) -> int:
        if prec >= 16:
            return u
        q = (u * ((1 << prec) - 1) + 0x7FFF) // 0xFFFF
        return wp.clamp(q, 0, (1 << prec) - 1)

    @wp.func
    def unq(c: int, prec: int) -> int:
        if prec >= 15:
            return c
        maxv = (1 << prec) - 1
        if c == 0:
            return 0
        if c == maxv:
            return 0xFFFF
        return ((c << 16) + 0x8000) >> prec

    @wp.func
    def put_bit(out: wp.array2d(dtype=wp.uint64), b: int, pos: int, bit: int):
        if bit != 0:
            if pos < 64:
                out[b, 0] = out[b, 0] | (wp.uint64(1) << wp.uint64(pos))
            else:
                out[b, 1] = out[b, 1] | (wp.uint64(1) << wp.uint64(pos - 64))

    @wp.kernel
    def bc6h_kernel(u: wp.array3d(dtype=wp.float32), ent: wp.array3d(dtype=wp.int32), nent: wp.array(dtype=wp.int32),
                    info: wp.array2d(dtype=wp.int32), w4: wp.array(dtype=wp.int32), out: wp.array2d(dtype=wp.uint64)):
        b = wp.tid()
        # principal axis of the 16 texels (in the 'unquantised' 16-bit domain)
        m = wp.vec3d(0.0, 0.0, 0.0)
        for p in range(16):
            m = m + wp.vec3d(wp.float64(u[b, p, 0]), wp.float64(u[b, p, 1]), wp.float64(u[b, p, 2]))
        m = m / wp.float64(16.0)
        c00 = wp.float64(0.0); c01 = wp.float64(0.0); c02 = wp.float64(0.0)
        c11 = wp.float64(0.0); c12 = wp.float64(0.0); c22 = wp.float64(0.0)
        for p in range(16):
            dx = wp.float64(u[b, p, 0]) - m[0]; dy = wp.float64(u[b, p, 1]) - m[1]; dz = wp.float64(u[b, p, 2]) - m[2]
            c00 += dx * dx; c01 += dx * dy; c02 += dx * dz; c11 += dy * dy; c12 += dy * dz; c22 += dz * dz
        s3 = wp.float64(0.5773502691896258)
        v = wp.vec3d(s3, s3, s3)
        for it in range(8):
            v = wp.vec3d(c00 * v[0] + c01 * v[1] + c02 * v[2], c01 * v[0] + c11 * v[1] + c12 * v[2],
                         c02 * v[0] + c12 * v[1] + c22 * v[2])
            v = v / (wp.length(v) + wp.float64(1e-12))
        tmin = wp.float64(1e300); tmax = wp.float64(-1e300)
        for p in range(16):
            t = (wp.float64(u[b, p, 0]) - m[0]) * v[0] + (wp.float64(u[b, p, 1]) - m[1]) * v[1] + (wp.float64(u[b, p, 2]) - m[2]) * v[2]
            tmin = wp.min(tmin, t); tmax = wp.max(tmax, t)
        A = wp.vec3i(0, 0, 0); B = wp.vec3i(0, 0, 0)
        for ch in range(3):
            A[ch] = wp.clamp(int(wp.round(m[ch] + tmin * v[ch])), 0, 65535)
            B[ch] = wp.clamp(int(wp.round(m[ch] + tmax * v[ch])), 0, 65535)
        best_err = wp.float32(3.0e38)
        best_mode = int(-1)
        bqa = wp.vec3i(0, 0, 0); bqb = wp.vec3i(0, 0, 0)
        for mi in range(4):
            prec = info[mi, 1]
            qa = wp.vec3i(quant(A[0], prec), quant(A[1], prec), quant(A[2], prec))
            qb = wp.vec3i(quant(B[0], prec), quant(B[1], prec), quant(B[2], prec))
            ok = True
            if info[mi, 2] != 0:
                lim = 1 << (info[mi, 3] - 1)
                for ch in range(3):
                    dl = qb[ch] - qa[ch]
                    if dl < -lim or dl >= lim:
                        ok = False
            if ok:
                ua = wp.vec3i(unq(qa[0], prec), unq(qa[1], prec), unq(qa[2], prec))
                ub = wp.vec3i(unq(qb[0], prec), unq(qb[1], prec), unq(qb[2], prec))
                err = wp.float32(0.0)
                for p in range(16):
                    bd = wp.float32(3.0e38)
                    for k in range(16):
                        w = w4[k]
                        d = wp.float32(0.0)
                        for ch in range(3):
                            pal = wp.float32(((64 - w) * ua[ch] + w * ub[ch] + 32) >> 6)
                            e = u[b, p, ch] - pal
                            d += e * e
                        if d < bd:
                            bd = d
                    err += bd
                if err < best_err:
                    best_err = err; best_mode = mi; bqa = qa; bqb = qb
        # indices for the chosen mode, anchor fix, bit packing
        mi = best_mode
        prec = info[mi, 1]
        ua = wp.vec3i(unq(bqa[0], prec), unq(bqa[1], prec), unq(bqa[2], prec))
        ub = wp.vec3i(unq(bqb[0], prec), unq(bqb[1], prec), unq(bqb[2], prec))
        idx = wp.vector(dtype=int, length=16)
        for p in range(16):
            bd = wp.float32(3.0e38); bk = int(0)
            for k in range(16):
                w = w4[k]
                d = wp.float32(0.0)
                for ch in range(3):
                    pal = wp.float32(((64 - w) * ua[ch] + w * ub[ch] + 32) >> 6)
                    e = u[b, p, ch] - pal
                    d += e * e
                if d < bd:
                    bd = d; bk = k
            idx[p] = bk
        qa = bqa; qb = bqb
        if idx[0] >= 8:
            qa = bqb; qb = bqa
            for p in range(16):
                idx[p] = 15 - idx[p]
        val = info[mi, 0]
        for k in range(5):
            put_bit(out, b, k, (val >> k) & 1)
        e1 = qb
        if info[mi, 2] != 0:
            msk = (1 << info[mi, 3]) - 1
            e1 = wp.vec3i((qb[0] - qa[0]) & msk, (qb[1] - qa[1]) & msk, (qb[2] - qa[2]) & msk)
        for k in range(nent[mi]):
            epos = int(ent[mi, k, 0]); ech = int(ent[mi, k, 1]); ewhich = int(ent[mi, k, 2]); ebit = int(ent[mi, k, 3])
            ev = qa[ech]
            if ewhich == 1:
                ev = e1[ech]
            put_bit(out, b, epos, (ev >> ebit) & 1)
        ipos = int(65)
        for p in range(16):
            nb = int(4)
            if p == 0:
                nb = 3
            for k in range(nb):
                put_bit(out, b, ipos + k, (idx[p] >> k) & 1)
            ipos += nb

    _K['bc6h'] = bc6h_kernel

    @wp.func
    def to565(r: int, g: int, bl: int) -> int:
        return (((r * 31 + 127) // 255) << 11) | (((g * 63 + 127) // 255) << 5) | ((bl * 31 + 127) // 255)

    @wp.func
    def from565(v: int) -> wp.vec3f:
        r = (v >> 11) & 31; g = (v >> 5) & 63; bl = v & 31
        return wp.vec3f(float((r << 3) | (r >> 2)), float((g << 2) | (g >> 4)), float((bl << 3) | (bl >> 2)))

    @wp.kernel
    def bc1_kernel(x: wp.array3d(dtype=wp.float32), out: wp.array2d(dtype=wp.uint8)):
        b = wp.tid()
        m = wp.vec3f(0.0, 0.0, 0.0)
        for p in range(16):
            m = m + wp.vec3f(x[b, p, 0], x[b, p, 1], x[b, p, 2])
        m = m / 16.0
        c = wp.mat33f(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        for p in range(16):
            d = wp.vec3f(x[b, p, 0], x[b, p, 1], x[b, p, 2]) - m
            c = c + wp.outer(d, d)
        v = wp.vec3f(0.57735027, 0.57735027, 0.57735027)
        for it in range(8):
            v = c * v
            v = v / (wp.length(v) + 1e-12)
        tmin = float(1e30); tmax = float(-1e30)
        for p in range(16):
            t = wp.dot(wp.vec3f(x[b, p, 0], x[b, p, 1], x[b, p, 2]) - m, v)
            tmin = wp.min(tmin, t); tmax = wp.max(tmax, t)
        lo = m + v * tmin; hi = m + v * tmax
        # refit: snap texels to the 4 palette levels, least-squares endpoints
        span = wp.max(tmax - tmin, 1e-6)
        a11 = float(0.0); a12 = float(0.0); a22 = float(0.0)
        bx = wp.vec3f(0.0, 0.0, 0.0); by = wp.vec3f(0.0, 0.0, 0.0)
        for p in range(16):
            px = wp.vec3f(x[b, p, 0], x[b, p, 1], x[b, p, 2])
            w = wp.round((wp.dot(px - m, v) - tmin) / span * 3.0) / 3.0
            a = 1.0 - w
            a11 += a * a; a12 += a * w; a22 += w * w
            bx = bx + px * a; by = by + px * w
        det = a11 * a22 - a12 * a12
        if wp.abs(det) > 1e-6:
            lo = (bx * a22 - by * a12) / det
            hi = (by * a11 - bx * a12) / det
        lr = wp.clamp(int(wp.round(lo[0])), 0, 255); lg = wp.clamp(int(wp.round(lo[1])), 0, 255); lb = wp.clamp(int(wp.round(lo[2])), 0, 255)
        hr = wp.clamp(int(wp.round(hi[0])), 0, 255); hg = wp.clamp(int(wp.round(hi[1])), 0, 255); hb = wp.clamp(int(wp.round(hi[2])), 0, 255)
        c0 = to565(hr, hg, hb); c1 = to565(lr, lg, lb)
        if c0 < c1:
            t0 = c0; c0 = c1; c1 = t0
        e0 = from565(c0); e1 = from565(c1)
        bits = wp.uint32(0)
        if c0 != c1:
            for p in range(16):
                px = wp.vec3f(x[b, p, 0], x[b, p, 1], x[b, p, 2])
                d0 = wp.length_sq(px - e0); d1 = wp.length_sq(px - e1)
                d2 = wp.length_sq(px - (e0 * 2.0 + e1) / 3.0); d3 = wp.length_sq(px - (e0 + e1 * 2.0) / 3.0)
                k = int(0); bd = d0
                if d1 < bd:
                    k = 1; bd = d1
                if d2 < bd:
                    k = 2; bd = d2
                if d3 < bd:
                    k = 3; bd = d3
                bits = bits | (wp.uint32(k) << wp.uint32(2 * p))
        out[b, 0] = wp.uint8(c0 & 255); out[b, 1] = wp.uint8(c0 >> 8)
        out[b, 2] = wp.uint8(c1 & 255); out[b, 3] = wp.uint8(c1 >> 8)
        for k in range(4):
            out[b, 4 + k] = wp.uint8((bits >> wp.uint32(8 * k)) & wp.uint32(255))

    _K['bc1'] = bc1_kernel
    return _K


def bc6h_encode(rgb, chunk=1 << 21):
    """rgb float (n,16,3) linear HDR -> BC6H UF16 block bytes (GPU; same result as bc6h.encode)"""
    wp = _wp; K = _kernels()
    import bc6h
    n = len(rgb)
    res = np.empty((n, 2), np.uint64)
    for s in range(0, n, chunk):
        u = bc6h._float_to_ubits(np.asarray(rgb[s:s + chunk], np.float32)).astype(np.float32)
        du = wp.array(u, dtype=wp.float32, device='cuda:0')
        out = wp.zeros((len(u), 2), dtype=wp.uint64, device='cuda:0')
        wp.launch(K['bc6h'], dim=len(u), inputs=[du, K['ent'], K['nent'], K['info'], K['w4'], out], device='cuda:0')
        res[s:s + len(u)] = out.numpy()
    return res.tobytes()


def bc1_encode(img, chunk=1 << 22):
    """img (H,W,3) uint8 -> DXT1 bytes (GPU; same algorithm as sunlight.bc1_encode)"""
    wp = _wp; K = _kernels()
    H, W, _ = img.shape
    blocks = img.reshape(H // 4, 4, W // 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 3)
    res = np.empty((len(blocks), 8), np.uint8)
    for s in range(0, len(blocks), chunk):
        x = wp.array(blocks[s:s + chunk].astype(np.float32), dtype=wp.float32, device='cuda:0')
        out = wp.zeros((x.shape[0], 8), dtype=wp.uint8, device='cuda:0')
        wp.launch(K['bc1'], dim=x.shape[0], inputs=[x, out], device='cuda:0')
        res[s:s + x.shape[0]] = out.numpy()
    return res.tobytes()
