"""Pack a glTF (.gltf + .bin + images) or a GLB with external images into ONE self-contained .glb.

Previs only needs shape, rig, clips and base colours, so by default every texture except the
base-colour ones is dropped (normal, roughness/metallic, occlusion, emissive), which keeps files
small. Pure data processing: nothing in the input is executed.

usage: python3 -I tools/pack_glb.py <in.gltf|in.glb> <out.glb> [--keep-all-textures]
"""
import json
import os
import struct
import sys


def read_input(path):
    base = os.path.dirname(path)
    if path.endswith('.glb'):
        b = open(path, 'rb').read()
        assert b[:4] == b'glTF', 'not a GLB'
        off = 12
        j, bin_chunk = None, b''
        while off < len(b):
            ln, kind = struct.unpack('<II', b[off:off + 8])
            data = b[off + 8:off + 8 + ln]
            if kind == 0x4E4F534A:
                j = json.loads(data)
            elif kind == 0x004E4942:
                bin_chunk = data
            off += 8 + ln
        buffers = [bin_chunk]
        for buf in j.get('buffers', [])[1:]:
            buffers.append(open(os.path.join(base, buf['uri']), 'rb').read())
        if j.get('buffers') and 'uri' in j['buffers'][0]:
            buffers[0] = open(os.path.join(base, j['buffers'][0]['uri']), 'rb').read()
        return j, buffers, base
    j = json.load(open(path))
    buffers = [open(os.path.join(base, buf['uri']), 'rb').read() for buf in j.get('buffers', [])]
    return j, buffers, base


def main():
    src, dst = sys.argv[1], sys.argv[2]
    keep_all = '--keep-all-textures' in sys.argv
    j, buffers, base = read_input(src)
    # 1. which textures stay
    used_tex = set()
    for m in j.get('materials', []):
        pbr = m.get('pbrMetallicRoughness', {})
        if 'baseColorTexture' in pbr:
            used_tex.add(pbr['baseColorTexture']['index'])
        if keep_all:
            for k in ('normalTexture', 'occlusionTexture', 'emissiveTexture'):
                if k in m:
                    used_tex.add(m[k]['index'])
            if 'metallicRoughnessTexture' in pbr:
                used_tex.add(pbr['metallicRoughnessTexture']['index'])
        else:
            for k in ('normalTexture', 'occlusionTexture', 'emissiveTexture'):
                m.pop(k, None)
            pbr.pop('metallicRoughnessTexture', None)
    tex_map, new_tex = {}, []
    for i, t in enumerate(j.get('textures', [])):
        if i in used_tex:
            tex_map[i] = len(new_tex)
            new_tex.append(t)
    img_used = sorted({t['source'] for t in new_tex if 'source' in t})
    img_map = {old: new for new, old in enumerate(img_used)}
    for t in new_tex:
        if 'source' in t:
            t['source'] = img_map[t['source']]
    for m in j.get('materials', []):
        pbr = m.get('pbrMetallicRoughness', {})
        if 'baseColorTexture' in pbr:
            pbr['baseColorTexture']['index'] = tex_map[pbr['baseColorTexture']['index']]
        for k in ('normalTexture', 'occlusionTexture', 'emissiveTexture'):
            if k in m:
                m[k]['index'] = tex_map[m[k]['index']]
        if 'metallicRoughnessTexture' in pbr:
            pbr['metallicRoughnessTexture']['index'] = tex_map[pbr['metallicRoughnessTexture']['index']]
    # 2. one binary buffer: existing buffer views, then the kept images
    out = bytearray()
    views = []
    buf_offsets = []
    for b in buffers:
        while len(out) % 4:
            out.append(0)
        buf_offsets.append(len(out))
        out += b
    for v in j.get('bufferViews', []):
        v = dict(v)
        v['byteOffset'] = v.get('byteOffset', 0) + buf_offsets[v.get('buffer', 0)]
        v['buffer'] = 0
        views.append(v)
    images = []
    for old in img_used:
        im = dict(j['images'][old])
        if 'uri' in im:
            data = open(os.path.join(base, im.pop('uri')), 'rb').read()
            while len(out) % 4:
                out.append(0)
            views.append({'buffer': 0, 'byteOffset': len(out), 'byteLength': len(data)})
            out += data
            im['bufferView'] = len(views) - 1
            im['mimeType'] = 'image/png' if data[:4] == b'\x89PNG' else 'image/jpeg'
        images.append(im)
    while len(out) % 4:
        out.append(0)
    j['bufferViews'] = views
    j['buffers'] = [{'byteLength': len(out)}]
    j['textures'] = new_tex
    j['images'] = images
    if not new_tex:
        j.pop('textures'), j.pop('images'), j.pop('samplers', None)
    js = json.dumps(j, separators=(',', ':')).encode()
    while len(js) % 4:
        js += b' '
    total = 12 + 8 + len(js) + 8 + len(out)
    with open(dst, 'wb') as f:
        f.write(struct.pack('<III', 0x46546C67, 2, total))
        f.write(struct.pack('<II', len(js), 0x4E4F534A) + js)
        f.write(struct.pack('<II', len(out), 0x004E4942) + bytes(out))
    print(f'{dst}: {total} bytes, {len(images)} image(s)')


if __name__ == '__main__':
    main()
