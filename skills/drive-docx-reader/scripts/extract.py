#!/usr/bin/env python3
"""DOCX -> Markdown hemat-token, isi sama (lossless teks).
Hanya stdlib: zipfile + xml. Buang yang boros token tapi bukan isi:
- metadata (author, revision, font, style XML)
- image binaries, drawing anchors
- empty paragraph, spasi ganda, newline triple
- header/footer duplikat per section (ambil sekali)
Pertahankan: urutan, nomor 1-9, tabel sebagai markdown compact, list,
isi content control (w:sdt), footnote/endnote, header/footer (sekali, unik).
Pakai: python3 extract.py input.docx -o out.md [--section 6] [--no-notes]
"""
import sys, zipfile, re, argparse
import xml.etree.ElementTree as ET

NS = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

def para_text(p):
    # gabung w:t dalam paragraf, jaga tab/line-break sebagai spasi/baris
    parts = []
    for el in p.iter():
        if el.tag == W + 't':
            parts.append(el.text or '')
        elif el.tag in (W + 'tab',):
            parts.append(' ')
        elif el.tag == W + 'br':
            parts.append('\n')
    # normalisasi spasi dalam paragraf (hemat token, isi sama)
    t = ''.join(parts)
    t = re.sub(r'[ \t]+', ' ', t).strip()
    return t

def is_heading(p):
    pPr = p.find('w:pPr', NS)
    if pPr is None:
        return 0
    st = pPr.find('w:pStyle', NS)
    v = st.get(W + 'val', '') if st is not None else ''
    m = re.match(r'Heading([1-6])', v, re.I)
    if m:
        return int(m.group(1))
    if v.lower().startswith('heading') or v.lower() == 'title':
        return 1
    ol = pPr.find('w:outlineLvl', NS)  # judul dengan style bernama lain (mis. bahasa non-Inggris)
    if ol is not None:
        try:
            lv = int(ol.get(W + 'val', '9'))
        except ValueError:
            lv = 9
        if 0 <= lv <= 5:
            return lv + 1
    return 0

def is_list(p):
    pPr = p.find('w:pPr', NS)
    if pPr is None:
        return None
    num = pPr.find('w:numPr', NS)
    if num is None:
        return None
    ilvl = num.find('w:ilvl', NS)
    return int(ilvl.get(W + 'val', 0)) if ilvl is not None else 0

def cell_text(tc):
    """Teks satu sel: paragraf digabung spasi, tabel bersarang diratakan, '|' di-escape."""
    parts = []
    for ch in tc:
        if ch.tag == W + 'p':
            t = para_text(ch).replace('\n', ' ')
            if t:
                parts.append(t)
        elif ch.tag == W + 'tbl':
            for tr in ch.findall('w:tr', NS):
                cells = [cell_text(c) for c in tr.findall('w:tc', NS)]
                if any(cells):
                    parts.append(' / '.join(c for c in cells if c))
        elif ch.tag == W + 'sdt':
            sc = ch.find('w:sdtContent', NS)
            if sc is not None:
                t = cell_text(sc)
                if t:
                    parts.append(t)
    return ' '.join(parts).replace('|', '\\|').strip()

def table_rows(tbl):
    rows = []
    for tr in tbl.findall('w:tr', NS):
        cells = []
        for tc in tr.findall('w:tc', NS):
            cells.append(cell_text(tc))
            tcPr = tc.find('w:tcPr', NS)
            gs = tcPr.find('w:gridSpan', NS) if tcPr is not None else None
            if gs is not None:  # sel gabungan: tambah sel kosong supaya kolom tetap sejajar
                try:
                    cells.extend([''] * (int(gs.get(W + 'val', '1')) - 1))
                except ValueError:
                    pass
        if any(c for c in cells):  # buang baris fully-empty
            rows.append(cells)
    return rows

def walk(parent, out):
    """Kumpulkan blok dari anak-anak parent; masuk ke content control (w:sdt)."""
    for child in parent:
        if child.tag == W + 'p':
            t = para_text(child)
            if not t:
                continue  # buang paragraf kosong (hemat, isi sama)
            hl = is_heading(child)
            if hl:
                out.append(('h', hl, t))
                continue
            lv = is_list(child)
            if lv is not None:
                out.append(('li', lv, t))
            else:
                out.append(('p', 0, t))
        elif child.tag == W + 'tbl':
            rows = table_rows(child)
            if rows:
                out.append(('table', 0, rows))
        elif child.tag == W + 'sdt':
            sc = child.find('w:sdtContent', NS)
            if sc is not None:
                walk(sc, out)

def part_paragraphs(z, name_re, skip_types=()):
    """Teks paragraf dari part-part XML yang namanya cocok (footnotes, header, footer)."""
    texts = []
    for name in sorted(n for n in z.namelist() if re.fullmatch(name_re, n)):
        info = z.getinfo(name)
        if info.file_size > MAX_XML:
            continue
        root = ET.fromstring(z.read(name))
        for note in list(root):
            if note.get(W + 'type') in skip_types:
                continue
            for p in note.iter(W + 'p'):
                t = para_text(p)
                if t:
                    texts.append(t)
    return texts

MAX_XML = 200 * 1024 * 1024  # tolak XML > 200 MB setelah dekompresi (zip bomb)

def extract_docx(path, notes=True):
    with zipfile.ZipFile(path) as z:
        info = z.getinfo('word/document.xml')
        if info.file_size > MAX_XML:
            raise ValueError('word/document.xml terlalu besar (%d byte)' % info.file_size)
        root = ET.fromstring(z.read('word/document.xml'))
        body = root.find('w:body', NS)
        out = []  # (kind, level, text) kind: h,p,li,table
        walk(body, out)
        if notes:
            hf, seen = [], set()
            for t in part_paragraphs(z, r'word/(header|footer)\d*\.xml'):
                if t not in seen:  # header/footer sama per section: ambil sekali
                    seen.add(t)
                    hf.append(t)
            fn = part_paragraphs(z, r'word/(footnotes|endnotes)\.xml', ('separator', 'continuationSeparator', 'continuationNotice'))
            if fn:
                out.append(('h', 2, 'Footnotes'))
                out.extend(('li', 0, t) for t in fn)
            if hf:
                out.append(('h', 2, 'Header/footer'))
                out.extend(('li', 0, t) for t in hf)
    return out

def to_markdown(blocks):
    lines = []
    for kind, lv, v in blocks:
        if kind == 'h':
            lines.append('#' * min(lv, 6) + ' ' + v)
            lines.append('')
        elif kind == 'li':
            lines.append('  ' * min(lv, 4) + '- ' + v)
        elif kind == 'p':
            lines.append(v)
            lines.append('')
        elif kind == 'table':
            rows = v
            w = max(len(r) for r in rows)
            rows = [r + [''] * (w - len(r)) for r in rows]
            lines.append('| ' + ' | '.join(rows[0]) + ' |')
            lines.append('|' + '|'.join(['---'] * w) + '|')
            for r in rows[1:]:
                lines.append('| ' + ' | '.join(r) + ' |')
            lines.append('')
    md = '\n'.join(lines)
    md = re.sub(r'\n{3,}', '\n\n', md).strip() + '\n'
    return md

def est_tokens(s):
    return len(s) // 4  # aturan cepat chars/4

def filter_section(blocks, section):
    has_heading = any(b[0] == 'h' for b in blocks)  # dihitung sekali, bukan per blok
    keep, on = [], False
    for b in blocks:
        if b[0] == 'h' and re.match(r'^' + re.escape(section) + r'[\.\s]', b[2]):
            on = True
        elif b[0] == 'h' and re.match(r'^\d+[\.\s]', b[2]):
            on = False
        if on or not has_heading:
            keep.append(b)
    return keep

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('docx')
    ap.add_argument('-o', '--out', default='')
    ap.add_argument('--section', default='', help='filter mis. "6" untuk section 6 saja')
    ap.add_argument('--no-notes', action='store_true', help='jangan sertakan footnote/endnote dan header/footer')
    a = ap.parse_args()
    try:
        blocks = extract_docx(a.docx, notes=not a.no_notes)
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError, ValueError) as e:
        print('error: tidak bisa membaca %s sebagai .docx: %s' % (a.docx, e), file=sys.stderr)
        sys.exit(1)
    if a.section:
        keep = filter_section(blocks, a.section)
        if keep:
            blocks = keep
        else:  # tidak ketemu: kirim semua, tapi katakan dengan jelas supaya tidak diam-diam boros token
            print('warning: section "%s" tidak ditemukan; mengeluarkan seluruh dokumen' % a.section, file=sys.stderr)
    md = to_markdown(blocks)
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write(md)
    else:
        sys.stdout.write(md)
    print(f'-- chars={len(md)} est_tokens~{est_tokens(md)} blocks={len(blocks)}', file=sys.stderr)

if __name__ == '__main__':
    main()
