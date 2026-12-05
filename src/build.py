import json, pathlib, base64, re
from PIL import Image, ImageDraw, ImageFont

root = pathlib.Path('/home/user')
src = root/'src'

CUR_META = json.loads((src/'curricula.json').read_text(encoding='utf-8'))

# معاني عربي + مرادفات + أيقونة لكل كلمة (مشتركة بين المناهج)
GRAPH = {}
for _g in sorted(src.glob('vocab/graph_*.json')):
    GRAPH.update(json.loads(_g.read_text(encoding='utf-8')))
DEF_AR = {}
for _f in sorted(src.glob('vocab/defar_*.json')):
    DEF_AR.update(json.loads(_f.read_text(encoding='utf-8')))

def enrich(w):
    g = GRAPH.get(w.get('w'))
    if g:
        w.setdefault('ar', g.get('ar',''))
        w.setdefault('syn', g.get('syn',[]))
    if w.get('w') in DEF_AR:
        w['dAr'] = DEF_AR[w['w']]
    w.pop('emoji', None)
    return w

def covers(passage, words):
    t = passage.lower()
    miss = []
    for w in words:
        base = w['w'].lower()
        variants = {base, base+'s', base+'es', base+'ed', base+'d', base+'ing',
                    re.sub(r'e$', '', base)+'ing', re.sub(r'y$', '', base)+'ies'}
        if len(base) > 2 and base[-1] not in 'aeiouyw':
            variants |= {base+base[-1]+'ed', base+base[-1]+'ing'}
        if ' ' in base:
            parts = base.split(' ')
            ok = all(any(v in t for v in (p, p+'s', p+'es', p+'ed', p+'ing')) for p in parts)
        else:
            ok = any(re.search(r'\b'+re.escape(v)+r'\b', t) for v in variants)
        if not ok:
            miss.append(w['w'])
    return miss


def build_units(cdir, problems):
    units_meta = json.loads((cdir/'units.json').read_text(encoding='utf-8'))
    lessons_blocks = []
    for f in sorted(cdir.glob('lessons*.json')):
        lessons_blocks += json.loads(f.read_text(encoding='utf-8'))
    vdir = cdir/'vocab'
    pool = {}
    for f in sorted(vdir.glob('*.json')):
        if f.name.startswith(('defar_','graph_')):
            continue
        data = json.loads(f.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            for k, v in data.items():
                g = dict(v); g.setdefault('w', k); pool[k] = g
        elif f.name.startswith('blocks'):
            for blk in data:
                for b in blk['blocks']:
                    for w in b['words']:
                        pool[w['w']] = w
        elif f.name == 'more.json':
            for blk in data:
                for w in blk['words']:
                    pool[w['w']] = w
        else:
            for w in data:
                pool[w['w']] = w

    lessons_by_unit = {}
    for block in lessons_blocks:
        lessons_by_unit[block['unit']] = block['lessons']

    more_by = {}
    if (vdir/'more.json').exists():
        for blk in json.loads((vdir/'more.json').read_text(encoding='utf-8')):
            more_by[(blk['u'], blk['l'])] = blk['words']

    blocks_by = {}
    for _bp in sorted(vdir.glob('blocks*.json')):
        for blk in json.loads(_bp.read_text(encoding='utf-8')):
            blocks_by[(blk['u'], blk['l'])] = blk['blocks']

    UNITS = []
    for meta in units_meta:
        uid = meta['id']
        lessons = []
        for les in lessons_by_unit.get(uid, meta.get('lessons_meta', [])):
            words = []
            for name in les.get('words', []):
                if name not in pool:
                    problems.append(f"{cdir.name} U{uid} L{les['n']}: missing word '{name}'")
                    continue
                w = dict(pool[name]); w.pop('l', None)
                words.append(w)
            for w in more_by.get((uid, les['n']), []):
                words.append(dict(w))
            blocks = [{'words': words, 'passage': les.get('passage')}]
            for b in blocks_by.get((uid, les['n']), []):
                blocks.append({'words': [dict(x) for x in b['words']], 'passage': b['passage']})
            for bi, b in enumerate(blocks):
                if not b['passage']:
                    continue
                need = b['words'][:10] if bi == 0 else b['words']
                miss = covers(b['passage']['en'], need)
                if miss:
                    problems.append(f"{cdir.name} U{uid} L{les['n']} block{bi+1}: passage missing {miss}")
            blocks = [b for b in blocks if b['words']]
            for b in blocks:
                b['words'] = [enrich(w) for w in b['words']]
            all_words = [w for b in blocks for w in b['words']]
            names = [w['w'] for w in all_words]
            dup = {n for n in names if names.count(n) > 1}
            if dup:
                problems.append(f"{cdir.name} U{uid} L{les['n']}: duplicate words {sorted(dup)}")
            lessons.append({'n': les['n'], 'en': les['en'], 'ar': les['ar'],
                            'words': all_words, 'passage': les.get('passage'), 'blocks': blocks})
        UNITS.append({'id': uid, 'en': meta['en'], 'ar': meta['ar'], 'concept': meta.get('concept',''),
                      'color': meta['color'], 'soft': meta['soft'], 'lessons': lessons})
    return UNITS

PROBLEMS = []
CURRICULA = {}
CURUNITS = {}
for cm in CUR_META:
    d = cm.get('dir', cm['key'])
    cdir = src/'cur'/d
    if d not in CURUNITS:
        us = build_units(cdir, PROBLEMS) if cdir.exists() else []
        for u in us:
            n = sum(len(l['words']) for l in u['lessons'])
            if n and n < 200:
                PROBLEMS.append(f"{d} U{u['id']}: only {n} words (need >=200)")
            print(f"{d} U{u['id']}: {n} words")
        CURUNITS[d] = us
    CURRICULA[cm['key']] = {'key': cm['key'], 'en': cm['en'], 'ar': cm['ar'],
                            'grade': cm['grade'], 'school': cm['school'], 'level': cm.get('level',''), 'dir': d}
UNITS = CURUNITS[CUR_META[-1].get('dir','b2')]
total_words = sum(len(l['words']) for us in CURUNITS.values() for u in us for l in u['lessons'])

# ---- fonts (embedded, offline) ----
def font_face(family, path, weight, ranges):
    b64 = base64.b64encode(pathlib.Path(path).read_bytes()).decode()
    return ("@font-face{font-family:'%s';font-style:normal;font-weight:%s;font-display:swap;"
            "src:url(data:font/woff2;base64,%s) format('woff2');unicode-range:%s}"
            % (family, weight, b64, ranges))

LATIN = "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+2010-2027,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"
ARABIC = "U+0600-06FF,U+0750-077F,U+0870-088E,U+0890-0891,U+08A0-08FF,U+200C-200E,U+2010-2011,U+204F,U+2E41,U+FB50-FDFF,U+FE70-FEFF"
FONTS = (font_face('Baloo 2', src/'fonts/baloo2-latin.woff2', '600 800', LATIN) +
         font_face('Baloo Bhaijaan 2', src/'fonts/baloo-bhaijaan-arabic.woff2', '400 800', ARABIC + ',' + LATIN))

# ---- أيقونات Lucide (ISC) ----
def read_icon(f):
    return re.sub(r'\s+', ' ', f.read_text(encoding='utf-8')).strip()

ICONS = {f.stem: read_icon(f) for f in sorted((src/'icons').glob('*.svg'))}
ICON_SYMBOLS = ''.join('<symbol id="ic-%s" viewBox="0 0 24 24">%s</symbol>' % (k, v) for k, v in ICONS.items())

def sprite_symbol(f):
    t = f.read_text(encoding='utf-8')
    m = re.search(r'<svg[^>]*>', t, re.S)
    vb = re.search(r'viewBox="([^"]+)"', m.group(0))
    inner = t[m.end():t.rindex('</svg>')].strip()
    return '<symbol id="art-%s" viewBox="%s">%s</symbol>' % (f.stem, vb.group(1) if vb else '0 0 800 600', inner)

SPRITE = ('<svg class="artsprite" aria-hidden="true" focusable="false">'
          + ICON_SYMBOLS + '</svg>')

tpl = (src/'template.html').read_text(encoding='utf-8')
html = (tpl.replace('__FONTS__', FONTS)

           .replace('<!--ARTSPRITE-->', SPRITE)
           .replace('__CURRICULA__', json.dumps(CURRICULA, ensure_ascii=False).replace('</', '<\\/'))
           .replace('__CURUNITS__', json.dumps(CURUNITS, ensure_ascii=False).replace('</', '<\\/')))
(root/'index.html').write_text(html, encoding='utf-8')

# ---- manifest / sw / vercel ----
manifest = {
    "name": "كلمات إنجليزي · تانية بكالوريا",
    "short_name": "كلمات بكالوريا",
    "description": "مفردات وتدريبات منهج اللغة الإنجليزية للصف الثاني الثانوي بكالوريا - الترم الأول: دروس، تعريفات، مضادات، عائلة الكلمة، برجراف مترجم وتدريبات بثلاث مستويات.",
    "lang": "ar", "dir": "rtl", "start_url": ".", "scope": ".",
    "display": "standalone", "orientation": "portrait",
    "background_color": "#FFF8EC", "theme_color": "#FFF1DC",
    "icons": [
        {"src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "icon-512-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}
(root/'manifest.webmanifest').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')

(root/'sw.js').write_text("""/* كلمات إنجليزي · تانية بكالوريا - service worker */
const CACHE = 'en2bac-v2';
const ASSETS = ['./', './index.html', './manifest.webmanifest', './icon-192.png', './icon-512.png'];
self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(
  caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())
));
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(res => {
    const copy = res.clone();
    caches.open(CACHE).then(c => c.put(req, copy)).catch(() => {});
    return res;
  }).catch(() => caches.match('./index.html'))));
});
""", encoding='utf-8')

(root/'vercel.json').write_text(json.dumps({
    "cleanUrls": True,
    "headers": [
        {"source": "/sw.js", "headers": [{"key": "Cache-Control", "value": "public, max-age=0, must-revalidate"},
                                         {"key": "Service-Worker-Allowed", "value": "/"}]},
        {"source": "/manifest.webmanifest", "headers": [{"key": "Content-Type", "value": "application/manifest+json"}]},
        {"source": "/index.html", "headers": [{"key": "Cache-Control", "value": "public, max-age=0, must-revalidate"}]},
    ],
}, ensure_ascii=False, indent=2), encoding='utf-8')

# ---- icons ----
def rounded(size):
    S = 4
    img = Image.new('RGBA', (size*S, size*S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for y in range(size*S):
        t = y/(size*S-1)
        d.line([(0, y), (size*S, y)],
               fill=(int(255*(1-t)+214*t), int(238*(1-t)+247*t), int(214*(1-t)+236*t), 255))
    mask = Image.new('L', (size*S, size*S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size*S-1, size*S-1], radius=int(size*S*0.22), fill=255)
    img.putalpha(mask)
    pad = int(size*S*0.16)
    d.rounded_rectangle([pad, int(size*S*0.2), size*S-pad, size*S-int(size*S*0.17)],
                        radius=int(size*S*0.12), fill=(255, 253, 247, 255),
                        outline=(36, 26, 50, 255), width=int(size*S*0.022))
    d.rounded_rectangle([int(size*S*0.26), int(size*S*0.74), size*S-int(size*S*0.26), int(size*S*0.775)],
                        radius=int(size*S*0.03), fill=(31, 191, 146, 255))
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(size*S*0.34))
    box = d.textbbox((0, 0), "Aa", font=f)
    d.text(((size*S-(box[2]-box[0]))/2 - box[0], int(size*S*0.36)-(box[3]-box[1])/2 - box[1]),
           "Aa", font=f, fill=(36, 26, 50, 255))
    return img.resize((size, size), Image.LANCZOS)

rounded(192).save(root/'icon-192.png')
rounded(512).save(root/'icon-512.png')
m = Image.new('RGBA', (512, 512), (255, 241, 220, 255))
inner = rounded(360)
m.paste(inner, (76, 76), inner)
m.save(root/'icon-512-maskable.png')

print(f"curricula={len(CURRICULA)} words={total_words} html={len(html)//1024}KB")
for p in PROBLEMS:
    print("  ! " + p)
