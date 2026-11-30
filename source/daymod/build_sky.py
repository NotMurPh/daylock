"""Compose the Daylock sky: real cumulus clouds (light_test_quarry HDRI) above the horizon,
blended into the clean Hosek-Wilkie clear-sky haze at/below the horizon (hides the quarry ground).
Output: a replacement for the quarry cubemap texture (same header/size/mips), used via the quarry material.
"""
import numpy as np
from s2res import Texture, rerl
import bc6h

QUARRY_MAT = 'materials/skybox/light_test_quarry.vmat_c'
HOSEK_MAT = 'materials/skybox/skymodel_hosekwilkie_ref/skymodel_hosekwilkie_albedo_0_30_turbidity_02_0_elevation_45_0.vmat_c'
QUARRY_BIAS = 2.0 ** 0.9  # g_flBrightnessExposureBias of the quarry material

# which edge of each side face points to the zenith (worked out from the clear-sky model)
UP_EDGE = {0: 'left', 1: 'right', 2: 'bottom', 3: 'top'}

DEFAULT = dict(blend_lo=1.5, blend_hi=9.0, sun_cap=40.0, target_ratio=1.0, cloud_saturation=1.0)


def tex_path(pak, mat):
    return [r for r in rerl(pak[mat].read()) if r.endswith('.vtex')][0] + '_c'


def cube_mip0(raw, tex):
    bw = tex.width // 4
    fs = bw * bw * 16
    start = len(raw) - 6 * fs
    faces = []
    for f in range(6):
        px, _ = bc6h.decode(raw[start + f * fs:start + (f + 1) * fs])
        faces.append(bc6h.blocks_to_image(px, bw, bw).astype(np.float32))
    return faces


def elevation(face, n):
    c = (np.arange(n) + 0.5) / n * 2 - 1
    s, t = np.meshgrid(c, c)  # s: column (left->right), t: row (top->bottom)
    if face == 4:
        return np.degrees(np.arctan2(1.0, np.sqrt(s * s + t * t)))
    if face == 5:
        return -np.degrees(np.arctan2(1.0, np.sqrt(s * s + t * t)))
    up = {'left': -s, 'right': s, 'bottom': t, 'top': -t}[UP_EDGE[face]]
    across = t if UP_EDGE[face] in ('left', 'right') else s
    return np.degrees(np.arctan2(up, np.sqrt(1 + across * across)))


def upsample(img, n):
    m = img.shape[0]
    if m == n:
        return img
    idx = (np.arange(n) + 0.5) * m / n - 0.5
    i0 = np.clip(np.floor(idx).astype(int), 0, m - 1); i1 = np.clip(i0 + 1, 0, m - 1); f = (idx - i0)[:, None]
    rows = img[i0] * (1 - f[:, :, None]) + img[i1] * f[:, :, None]
    cols = rows[:, i0] * (1 - f[None, :, :].transpose(0, 1, 2).reshape(1, n, 1)) + rows[:, i1] * f.reshape(1, n, 1)
    return cols


def compose(pak, p=DEFAULT, style='anime'):
    qraw = pak[tex_path(pak, QUARRY_MAT)].read(); qtex = Texture(qraw)
    if style == 'anime':
        Q = [np.minimum(q, 30) for q in cube_mip0(qraw, qtex)]
        E = [elevation(f, qtex.width) for f in range(6)]
        return qraw, qtex, stylize(Q, E), 1.0
    hraw = pak[tex_path(pak, HOSEK_MAT)].read(); htex = Texture(hraw)
    Q = cube_mip0(qraw, qtex); H = cube_mip0(hraw, htex)
    n = qtex.width
    H = [upsample(h, n) for h in H]
    E = [elevation(f, n) for f in range(6)]
    # brightness match: quarry sky (shown with +0.9 stops) vs clear-sky model, over 15..60 deg elevation
    qs = np.concatenate([Q[f][(E[f] > 15) & (E[f] < 60)].mean(1) for f in range(6)])
    hs = np.concatenate([H[f][(E[f] > 15) & (E[f] < 60)].mean(1) for f in range(6)])
    k = p['target_ratio'] * np.median(hs) / (np.median(qs) * QUARRY_BIAS)
    out = []
    for f in range(6):
        q = np.minimum(Q[f] * k, p['sun_cap'] / QUARRY_BIAS)
        if p['cloud_saturation'] != 1.0:
            g = q.mean(-1, keepdims=True); q = g + (q - g) * p['cloud_saturation']
        h = H[f] / QUARRY_BIAS
        t = np.clip((E[f] - p['blend_lo']) / (p['blend_hi'] - p['blend_lo']), 0, 1)[..., None]
        t = t * t * (3 - 2 * t)
        out.append((q * t + h * (1 - t)).astype(np.float32))
    return qraw, qtex, out, k


def _blur(img, r):
    """separable box blur (r passes of 3-tap) along both axes"""
    x = img
    for _ in range(r):
        x = (np.roll(x, 1, 0) + x + np.roll(x, -1, 0)) / 3
        x = (np.roll(x, 1, 1) + x + np.roll(x, -1, 1)) / 3
    return x


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


ANIME = dict(
    zenith=(0.03, 0.17, 0.78), mid=(0.12, 0.42, 0.95), horizon=(0.55, 0.78, 1.00),   # sky gradient (linear rgb)
    cloud_light=(1.00, 0.98, 0.93), cloud_mid=(0.70, 0.75, 0.93), cloud_shadow=(0.42, 0.47, 0.75),
    rim=(1.00, 0.90, 0.72),
    sky_level=0.50,          # radiance of the sky gradient (shown through the sky material)
    cloud_level=0.85,        # radiance of the lit cloud tops
    mask_lo=0.10, mask_hi=0.22,   # cloudiness -> mask (crisp anime edges)
    band1=0.55, band2=0.80, band_soft=0.04,
    horizon_lo=1.0, horizon_hi=7.0,  # clouds only above the horizon
)


def _pad_dirs(face, n, pad):
    """directions of a face grid extended by pad texels past every edge (they land on the neighbouring faces)"""
    c = (np.arange(-pad, n + pad) + 0.5) / n * 2 - 1
    s, t = np.meshgrid(c, c)
    o = np.ones_like(s)
    d = {0: (o, -t, -s), 1: (-o, -t, s), 2: (s, o, t), 3: (s, -o, -t), 4: (s, -t, o), 5: (-s, -t, -o)}[face]
    d = np.stack(d, -1).astype(np.float32)
    return d / np.linalg.norm(d, axis=-1, keepdims=True)


def _blur_cube(maps, r):
    """r passes of a 3-tap box blur over a cube of scalar maps, across face edges (each face padded with its
    neighbours' texels) - a per-face blur wraps around or clamps at the edges and leaves seams"""
    if r <= 0:
        return maps
    n = maps[0].shape[0]
    cube = [np.repeat(m[..., None], 3, -1).astype(np.float32) for m in maps]
    out = []
    for f in range(6):
        x = sample_cube(cube, _pad_dirs(f, n, r))[..., 0]
        for _ in range(r):
            x = (x[:-2] + x[1:-1] + x[2:]) / 3
            x = (x[:, :-2] + x[:, 1:-1] + x[:, 2:]) / 3
        out.append(x)
    return out


FACE_NORMALS = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], np.float32)


def _face_blend(vals, n, power=6.0):
    """one value per face -> smooth maps over the cube: each texel mixes the face values by how much its direction
    points at each face (= the face's own value at its centre, 50/50 at an edge, so no seam)"""
    out = []
    for f in range(6):
        w = np.clip(directions(f, n) @ FACE_NORMALS.T, 0, None) ** power      # (n, n, 6)
        out.append((w @ np.asarray(vals, np.float32)) / w.sum(-1))
    return out


def stylize(faces, elev, p=ANIME):
    """Turn photo clouds into cel-shaded anime clouds over a clean gradient sky. Works on the whole cube at once
    (normalised over all faces, blurred across face edges) so the faces join without seams."""
    lums = [img.mean(-1) for img in faces]
    sats = [(img.max(-1) - img.min(-1)) / (img.max(-1) + 1e-4) for img in faces]
    n = faces[0].shape[0]
    # brightness references per face (as the original per-face look), blended smoothly across face edges
    p70 = _face_blend([np.percentile(lums[f], 70) for f in range(6)], n)
    # cloudiness: bright and grey vs blue sky
    cloud = _blur_cube([np.clip((1 - sats[f] / 0.55), 0, 1) * np.clip(lums[f] / (p70[f] + 1e-4), 0, 2) for f in range(6)], 4)
    masks = [_smoothstep(p['mask_lo'], p['mask_hi'], cloud[f] * 0.5) * _smoothstep(p['horizon_lo'], p['horizon_hi'], elev[f])
             for f in range(6)]
    p95 = _face_blend([np.percentile(lums[f][masks[f] > 0.5], 95) if (masks[f] > 0.5).any() else np.percentile(lums[f], 95)
                       for f in range(6)], n)
    # shading inside the cloud: relative brightness of the photo cloud, smoothed then cel-banded
    shs = _blur_cube([np.clip(lums[f] / (p95[f] + 1e-4), 0, 1.2) for f in range(6)], 7)
    soft = _blur_cube(masks, 2)
    cs, cm, cl = (np.array(p[k], np.float32) for k in ('cloud_shadow', 'cloud_mid', 'cloud_light'))
    z, m, h = (np.array(p[k], np.float32) for k in ('zenith', 'mid', 'horizon'))
    out = []
    for f in range(6):
        e, mask, sh = elev[f], masks[f], shs[f]
        b1 = _smoothstep(p['band1'] - p['band_soft'], p['band1'] + p['band_soft'], sh)
        b2 = _smoothstep(p['band2'] - p['band_soft'], p['band2'] + p['band_soft'], sh)
        ccol = cs * (1 - b1[..., None]) + cm * (b1 - b2)[..., None] + cl * b2[..., None]
        # warm rim where the cloud edge meets the sky
        edge = np.clip(mask * (1 - soft[f]) * 4, 0, 1)[..., None]
        ccol = ccol * (1 - 0.5 * edge) + np.array(p['rim'], np.float32) * 0.5 * edge
        # clean gradient sky by elevation
        t1 = _smoothstep(0, 25, e)[..., None]; t2 = _smoothstep(20, 80, e)[..., None]
        sky = h * (1 - t1) + m * t1
        sky = sky * (1 - t2) + z * t2
        res = sky * p['sky_level'] * (1 - mask[..., None]) + ccol * p['cloud_level'] * mask[..., None]
        out.append(res.astype(np.float32))
    return out


def _bc6h_encode(blocks):
    import gpu
    return gpu.bc6h_encode(blocks) if gpu.available() else bc6h.encode(blocks)


def downsample(img):
    if img.shape[0] == 1:
        return img
    return 0.25 * (img[0::2, 0::2] + img[1::2, 0::2] + img[0::2, 1::2] + img[1::2, 1::2])


def encode_cube(qraw, qtex, faces, low_mip_scale=None, low_mip_max=128, fog_faces=None):
    """Re-encode all mips (smallest first, 6 faces per mip) into the quarry texture's layout.
    fog_faces: sky used for the blurry mips (<= low_mip_max) that the cubemap fog samples - e.g. the clear sky
    without its sun disc, so distant buildings in front of the sun don't get a white sun haze painted on them."""
    def mips(top):
        ch = [top]
        for _ in range(qtex.mips - 1):
            ch.append([downsample(f) for f in ch[-1]])
        return ch
    chain = mips(faces)
    fog_chain = mips(fog_faces) if fog_faces is not None else chain
    payload = []
    for level in reversed(range(qtex.mips)):
        for k, f in enumerate(chain[level]):
            img = f
            if img.shape[0] <= low_mip_max:
                img = fog_chain[level][k]
            if low_mip_scale is not None and img.shape[0] <= low_mip_max:
                img = img * np.array(low_mip_scale, np.float32)   # only the blurry mips the cubemap fog samples
            if img.shape[0] < 4:  # pad tiny mips to one 4x4 block
                img = np.repeat(np.repeat(img, 4 // img.shape[0], 0), 4 // img.shape[1], 1)
            payload.append(_bc6h_encode(bc6h.image_to_blocks(img)))
    data = b''.join(payload)
    assert len(data) == len(qraw) - qtex.pixel_off, (len(data), len(qraw) - qtex.pixel_off)
    return qraw[:qtex.pixel_off] + data


def panorama(faces, w=1024):
    """quick equirect-ish preview: elevation -10..90 deg on y, azimuth via face strip (for eyeballing only)"""
    n = faces[0].shape[0]
    strip = np.concatenate([faces[3], np.rot90(faces[1], 1), faces[2][::-1, ::-1], np.rot90(faces[0], -1)], 1)
    return strip


# ---- painted clear sky (Dusk look) --------------------------------------------------------------------------
# World direction of every cube texel: the standard GPU (D3D) cube layout with cube axes = world axes
# (faces +x, -x, +y, -y, +z up, -z; s = column left->right, t = row top->bottom). Checked on the stock
# sky_dl_dusk02 cube: every face edge joins its neighbour (work/cube_seams.py, colour jump <= 1%). The older
# hand-made mapping had the sideways axis of faces 0, 2 and the top/bottom mirrored (only right where a
# painted sky is symmetric) - that put seams into a turned stock sky.
def directions(face, n):
    c = (np.arange(n) + 0.5) / n * 2 - 1
    s, t = np.meshgrid(c, c)
    o = np.ones_like(s)
    d = {0: (o, -t, -s), 1: (-o, -t, s), 2: (s, o, t), 3: (s, -o, -t), 4: (s, -t, o), 5: (-s, -t, -o)}[face]
    d = np.stack(d, -1).astype(np.float32)
    return d / np.linalg.norm(d, axis=-1, keepdims=True)


CLEAR = dict(   # linear radiance as shown through the quarry material; tuned against screenshots/ref_dusk
    zenith=(0.092, 0.122, 0.165), horizon=(0.195, 0.172, 0.150), sun_glow=(0.15, 0.09, 0.02), below=(0.12, 0.11, 0.10),
    level=1.0, horizon_power=3.0, glow_width=18.0, glow_level=0.45, halo_width=60.0, halo_level=0.12,
    sun_radius=4.8, sun_level=2.6, sun_color=(1.00, 0.95, 0.85),
)


def clear_sky(n, p=CLEAR, debug_dirs=False):
    """Clear hazy sky: blue-grey zenith, pale warm haze at the horizon, warm glow and a big soft-edged sun disc."""
    a, e = np.radians(p['sun_az']), np.radians(p['sun_el'])
    L = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)], np.float32)
    out = []
    for f in range(6):
        d = directions(f, n)
        if debug_dirs:
            x, y = d[..., 0:1], d[..., 1:2]   # +x red, +y green, -x blue, -y yellow
            col = (np.clip(x, 0, 1) * np.array([1, 0, 0], np.float32) + np.clip(y, 0, 1) * np.array([0, 1, 0], np.float32)
                   + np.clip(-x, 0, 1) * np.array([0, 0, 1], np.float32) + np.clip(-y, 0, 1) * np.array([1, 1, 0], np.float32))
            out.append((col ** 2 * 0.35).astype(np.float32)); continue
        z = np.clip(d[..., 2:3], -1, 1)
        h = np.clip(z, 0, 1)
        t = 1 - np.power(1 - h, p['horizon_power'])          # 0 at the horizon -> 1 at the zenith
        sky = np.array(p['horizon'], np.float32) * (1 - t) + np.array(p['zenith'], np.float32) * t
        sky = np.where(z < 0, np.array(p['below'], np.float32), sky)
        ang = np.degrees(np.arccos(np.clip(d @ L, -1, 1)))[..., None]
        glow = p['glow_level'] * np.exp(-(ang / p['glow_width']) ** 2) + p['halo_level'] * np.exp(-(ang / p['halo_width']) ** 2)
        sky = sky + glow * np.array(p['sun_glow'], np.float32) * (1 - 0.5 * t)
        disc = np.clip((p['sun_radius'] - ang) / 0.6 + 0.5, 0, 1)   # soft 0.6 deg edge
        sky = sky * (1 - disc) + disc * p['sun_level'] * np.array(p['sun_color'], np.float32)
        out.append((sky * p['level']).astype(np.float32))
    return out


# ---- stock sky helpers (Dusk02 look) ----------------------------------------------------------------------------
def _face_uv(d, face):
    """direction(s) (...,3) -> (s, t) in -1..1 on the given face (inverse of directions())"""
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    if face == 0:
        return -z / x, -y / x
    if face == 1:
        return z / -x, -y / -x
    if face == 2:
        return x / y, z / y
    if face == 3:
        return x / -y, -z / -y
    if face == 4:
        return x / z, -y / z
    return -x / -z, -y / -z


def _face_of(d):
    ax = np.abs(d)
    f = np.where(ax[..., 2] >= np.maximum(ax[..., 0], ax[..., 1]), np.where(d[..., 2] > 0, 4, 5),
                 np.where(ax[..., 0] >= ax[..., 1], np.where(d[..., 0] > 0, 0, 1), np.where(d[..., 1] > 0, 2, 3)))
    return f


def sample_cube(faces, d):
    """bilinear lookup of cube faces at directions d (...,3) (within-face bilinear, clamped at face edges)"""
    n = faces[0].shape[0]
    fi = _face_of(d)
    out = np.zeros(d.shape[:-1] + (3,), np.float32)
    for f in range(6):
        m = fi == f
        if not m.any():
            continue
        s, t = _face_uv(d[m], f)
        x = np.clip((s + 1) / 2 * n - 0.5, 0, n - 1); y = np.clip((t + 1) / 2 * n - 0.5, 0, n - 1)
        x0 = np.floor(x).astype(int); y0 = np.floor(y).astype(int)
        x1 = np.minimum(x0 + 1, n - 1); y1 = np.minimum(y0 + 1, n - 1)
        fx = (x - x0)[:, None]; fy = (y - y0)[:, None]
        img = faces[f]
        out[m] = ((img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy) + (img[y1, x0] * (1 - fx) + img[y1, x1] * fx) * fy)
    return out


def rotate_cube(faces, deg):
    """turn the sky about the vertical axis by deg (azimuth, from +x toward +y)"""
    if not deg:
        return faces
    n = faces[0].shape[0]
    a = np.radians(-deg)   # target direction -> source direction
    R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]], np.float32)
    return [sample_cube(faces, (directions(f, n) / np.linalg.norm(directions(f, n), axis=-1, keepdims=True)) @ R.T)
            for f in range(6)]


def clamp_bright(faces, max_lum):
    """sky copy for the fog mips: texels brighter than max_lum (the sun) scaled down to it, hue kept"""
    out = []
    for img in faces:
        lum = img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        k = np.minimum(1.0, max_lum / np.maximum(lum, 1e-6))[..., None]
        out.append((img * k).astype(np.float32))
    return out


def grade_cube(faces, saturation=1.0, gain=1.0):
    """simple colour grade of a sky cube: saturation around each texel's luminance, then overall gain"""
    w = np.array([0.2126, 0.7152, 0.0722], np.float32)
    out = []
    for img in faces:
        lum = (img @ w)[..., None]
        out.append(((lum + (img - lum) * saturation) * gain).astype(np.float32))
    return out
