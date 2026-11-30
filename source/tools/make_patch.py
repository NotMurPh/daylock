"""Small download: a Daylock build as a patch that the player's PC rebuilds from its own Deadlock map files.

The full mod (pak99_dir.vpk with whole copies of maps/dl_midtown.vpk + maps/dl_hideout.vpk) is ~1.6 GB, but
~1 GB of it is byte-identical to files every player already has. This writes:
    patch.bin    the bytes the player doesn't have (changed lightmaps, cubemaps, sky, vpk headers ...)
    recipe.json  how to rebuild the exact full pak99_dir.vpk: a list of byte ranges taken from patch.bin or
                 from the player's own game\\citadel\\maps\\<map>.vpk, the stock maps' fingerprints (a Valve map
                 update -> clear error instead of a broken mod) and the MD5 of the result
and zips them with tools/patch_install.ps1 (+ a .bat to double-click) and a README.

usage: python tools/make_patch.py --maps work/out_dusk --name "Daylock Old Deadlock Vibes" --version 1.2-pre1 --about "..."
                                  --zip-name Daylock_OldVibes_v1.2-pre1 [--out work/release_patch]
"""
import argparse, hashlib, json, os, sys, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'daymod'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import vpk  # noqa: E402
import gamepath  # noqa: E402
from vpkwrite import write_vpk  # noqa: E402
from package import file_entry  # noqa: E402

MAPS = ('dl_midtown', 'dl_hideout')


def vpk_layout(path):
    """(header+tree length, {file path: (absolute offset, length, crc)}) for a single-file VPK (v1 or v2)"""
    pk = vpk.open(path)
    base = pk.header_length + pk.tree_length
    files = {}
    for p in pk:
        m = pk.get_file_meta(p)
        assert m['archive_index'] == 0x7FFF and m['preload_length'] == 0, (path, p)
        files[p] = (m['archive_offset'], m['file_length'], m['crc32'])   # python-vpk: already absolute for inline data
    return base, files


def md5_file(path, start=0, length=None):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        f.seek(start)
        left = os.path.getsize(path) - start if length is None else length
        while left > 0:
            b = f.read(min(left, 64 << 20))
            h.update(b); left -= len(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--maps', required=True, help='folder with the built dl_midtown.vpk + dl_hideout.vpk')
    ap.add_argument('--name', required=True)
    ap.add_argument('--version', required=True)
    ap.add_argument('--zip-name', required=True)
    ap.add_argument('--readme', default=os.path.join(ROOT, 'tools', 'patch_readme.txt'))
    ap.add_argument('--about', required=True, help='what the look is (first paragraph of README.txt)')
    ap.add_argument('--out', default=os.path.join(ROOT, 'work', 'release_patch'))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    maps_dir = os.path.join(gamepath.citadel(), 'maps')

    # 1. the exact full pak a normal release would ship
    full = os.path.join(a.out, 'pak99_dir.vpk')
    write_vpk(full, {'maps/%s.vpk' % m: file_entry(os.path.join(a.maps, m + '.vpk')) for m in MAPS})
    outer_base, outer = vpk_layout(full)

    # 2. stock map layouts: content (crc, length) -> where it is in the player's own file
    stock, stock_info = {}, {}
    for m in MAPS:
        sp = os.path.join(maps_dir, m + '.vpk')
        base, files = vpk_layout(sp)
        stock_info[m] = dict(size=os.path.getsize(sp), head_md5=md5_file(sp, 0, base), head_len=base)
        stock[m] = (sp, files)

    segs, blobs, blob_index, patch_len = [], [], {}, 0
    fh = open(full, 'rb')

    def add_patch(data):
        nonlocal patch_len
        key = hashlib.sha1(data).hexdigest()
        if key not in blob_index:
            blob_index[key] = patch_len
            blobs.append(data); patch_len += len(data)
        segs.append(['p', blob_index[key], len(data)])

    def add_stock(m, off, n):
        last = segs[-1] if segs else None
        if last and last[0] == m and last[1] + last[2] == off:
            last[2] += n   # contiguous in the player's file too -> one range
        else:
            segs.append([m, off, n])

    fh.seek(0); add_patch(fh.read(outer_base))           # outer header + tree
    pos = outer_base
    for name in sorted(outer, key=lambda k: outer[k][0]):
        off, n, _ = outer[name]
        assert off == pos, (name, off, pos)
        m = os.path.basename(name)[:-4]
        inner_path = os.path.join(a.maps, m + '.vpk')
        ibase, ifiles = vpk_layout(inner_path)
        sp, sfiles = stock[m]
        by_content = {}
        for p, (so, sn, sc) in sfiles.items():
            by_content.setdefault((sc, sn), (p, so))
        with open(inner_path, 'rb') as fi, open(sp, 'rb') as fs:
            add_patch(fi.read(ibase))                        # inner header + tree
            ipos = ibase
            for p in sorted(ifiles, key=lambda k: ifiles[k][0]):
                fo, fn, fc = ifiles[p]
                assert fo == ipos, (p, fo, ipos)
                fi.seek(fo); data = fi.read(fn)
                hit = by_content.get((fc, fn))
                if hit:
                    fs.seek(hit[1])
                    if fs.read(fn) == data:
                        add_stock(m, hit[1], fn); ipos += fn; continue
                add_patch(data); ipos += fn
            assert ipos == os.path.getsize(inner_path), inner_path
        pos += n
    assert pos == os.path.getsize(full)
    fh.close()

    patch = os.path.join(a.out, 'patch.bin')
    with open(patch, 'wb') as f:
        for b in blobs:
            f.write(b)
    out_md5 = md5_file(full)
    recipe = dict(name=a.name, version=a.version, output='pak99_dir.vpk', output_size=os.path.getsize(full),
                  output_md5=out_md5, patch_size=patch_len, stock=stock_info, segments=segs)
    rpath = os.path.join(a.out, 'recipe.json')
    json.dump(recipe, open(rpath, 'w'), separators=(',', ':'))

    # 3. self-test: rebuild from the recipe exactly like the installer does
    h = hashlib.md5()
    with open(patch, 'rb') as fp:
        handles = {m: open(stock[m][0], 'rb') for m in MAPS}
        for src, off, n in segs:
            f = fp if src == 'p' else handles[src]
            f.seek(off)
            while n > 0:
                b = f.read(min(n, 64 << 20)); h.update(b); n -= len(b)
        for x in handles.values():
            x.close()
    assert h.hexdigest() == out_md5, 'rebuild mismatch'
    os.remove(full)

    # 4. the zip players download
    readme = open(a.readme, encoding='utf-8').read().replace('{ABOUT}', a.about).replace('{NAME}', a.name).replace('{VERSION}', a.version)
    readme = readme.replace('{ZIP}', a.zip_name).replace('\r\n', '\n').replace('\n', '\r\n')
    bat = ('@echo off\r\n'
           'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"\r\n'
           'pause\r\n')
    z = os.path.join(a.out, a.zip_name + '_installer.zip')
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.write(patch, 'patch.bin')
        zf.write(rpath, 'recipe.json')
        ps = open(os.path.join(ROOT, 'tools', 'patch_install.ps1'), encoding='utf-8').read()
        zf.writestr('install.ps1', ps.replace('{ZIP}', a.zip_name).replace('\r\n', '\n').replace('\n', '\r\n'))
        zf.writestr('Install %s.bat' % a.name, bat)
        zf.writestr('README.txt', readme)
    print('segments', len(segs), 'patch.bin', patch_len, 'full', recipe['output_size'], 'md5', out_md5)
    print(z, os.path.getsize(z))


if __name__ == '__main__':
    main()
