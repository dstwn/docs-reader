import io, os, subprocess, sys, tempfile, unittest, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'skills', 'drive-docx-reader', 'scripts', 'extract.py')
sys.path.insert(0, os.path.dirname(SCRIPT))
import extract  # noqa: E402

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def p(text, style=None, num=None, extra=''):
    ppr = ''
    if style:
        ppr += '<w:pStyle w:val="%s"/>' % style
    if num is not None:
        ppr += '<w:numPr><w:ilvl w:val="%d"/><w:numId w:val="1"/></w:numPr>' % num
    ppr += extra
    run = '<w:r><w:t xml:space="preserve">%s</w:t></w:r>' % text if text else ''
    return '<w:p><w:pPr>%s</w:pPr>%s</w:p>' % (ppr, run)


def tc(*inner, span=None):
    pr = '<w:tcPr><w:gridSpan w:val="%d"/></w:tcPr>' % span if span else ''
    return '<w:tc>%s%s</w:tc>' % (pr, ''.join(inner))


def tbl(*rows):
    return '<w:tbl>%s</w:tbl>' % ''.join('<w:tr>%s</w:tr>' % ''.join(r) for r in rows)


def docx(body, parts=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('word/document.xml', '<w:document %s><w:body>%s</w:body></w:document>' % (NS, body))
        for name, xml in (parts or {}).items():
            z.writestr(name, '<w:root %s>%s</w:root>' % (NS, xml))
    return buf.getvalue()


def md(data, **kw):
    path = tempfile.mktemp(suffix='.docx')
    with open(path, 'wb') as f:
        f.write(data)
    try:
        return extract.to_markdown(extract.extract_docx(path, **kw))
    finally:
        os.remove(path)


class Basics(unittest.TestCase):
    def test_headings_lists_paragraphs_and_empty_dropped(self):
        out = md(docx(p('Title', 'Heading1') + p('') + p('Body text') + p('a', num=0) + p('b', num=1)))
        self.assertEqual(out, '# Title\n\nBody text\n\n- a\n  - b\n')

    def test_title_and_outline_level_are_headings(self):
        out = md(docx(p('Doc', 'Title') + p('Judul', 'Judul2', extra='<w:outlineLvl w:val="1"/>')))
        self.assertIn('# Doc', out)
        self.assertIn('## Judul', out)

    def test_deleted_tracked_text_is_not_shown(self):
        body = '<w:p><w:r><w:t>keep</w:t></w:r><w:del><w:r><w:delText>gone</w:delText></w:r></w:del></w:p>'
        self.assertEqual(md(docx(body)), 'keep\n')

    def test_content_control_text_is_kept(self):
        body = '<w:sdt><w:sdtContent>%s</w:sdtContent></w:sdt>' % (p('Inside sdt') + p('Second'))
        out = md(docx(body))
        self.assertIn('Inside sdt', out)
        self.assertIn('Second', out)


class Tables(unittest.TestCase):
    def test_simple_table(self):
        out = md(docx(tbl([tc(p('A')), tc(p('B'))], [tc(p('1')), tc(p('2'))])))
        self.assertEqual(out, '| A | B |\n|---|---|\n| 1 | 2 |\n')

    def test_pipe_in_cell_is_escaped(self):
        out = md(docx(tbl([tc(p('a|b')), tc(p('c'))], [tc(p('1')), tc(p('2'))])))
        self.assertIn('| a\\|b | c |', out)

    def test_line_break_in_cell_does_not_split_row(self):
        cell = '<w:p><w:r><w:t>x</w:t><w:br/><w:t>y</w:t></w:r></w:p>'
        out = md(docx(tbl([tc(cell), tc(p('z'))], [tc(p('1')), tc(p('2'))])))
        self.assertIn('| x y | z |', out)

    def test_grid_span_keeps_columns_aligned(self):
        out = md(docx(tbl([tc(p('Wide'), span=2), tc(p('C'))], [tc(p('1')), tc(p('2')), tc(p('3'))])))
        lines = out.strip().split('\n')
        self.assertEqual(lines[0], '| Wide |  | C |')
        self.assertEqual(lines[2], '| 1 | 2 | 3 |')

    def test_nested_table_text_is_not_lost(self):
        inner = tbl([tc(p('in1')), tc(p('in2'))])
        out = md(docx(tbl([tc(p('outer'), inner), tc(p('x'))], [tc(p('1')), tc(p('2'))])))
        self.assertIn('in1 / in2', out)

    def test_empty_rows_dropped(self):
        out = md(docx(tbl([tc(p('')), tc(p(''))], [tc(p('A')), tc(p('B'))])))
        self.assertEqual(out, '| A | B |\n|---|---|\n')


class Notes(unittest.TestCase):
    FOOT = ('<w:footnote w:type="separator"><w:p><w:r><w:t>SEP</w:t></w:r></w:p></w:footnote>'
            '<w:footnote w:id="1"><w:p><w:r><w:t>Real footnote</w:t></w:r></w:p></w:footnote>')

    def test_footnotes_included_separator_skipped(self):
        out = md(docx(p('Body'), {'word/footnotes.xml': self.FOOT}))
        self.assertIn('## Footnotes', out)
        self.assertIn('Real footnote', out)
        self.assertNotIn('SEP', out)

    def test_header_footer_deduplicated(self):
        hdr = '<w:p><w:r><w:t>Company Confidential</w:t></w:r></w:p>'
        out = md(docx(p('Body'), {'word/header1.xml': hdr, 'word/header2.xml': hdr}))
        self.assertEqual(out.count('Company Confidential'), 1)

    def test_no_notes_flag(self):
        out = md(docx(p('Body'), {'word/footnotes.xml': self.FOOT}), notes=False)
        self.assertEqual(out, 'Body\n')


class Section(unittest.TestCase):
    BLOCKS = [('h', 1, '1. Intro'), ('p', 0, 'one'), ('h', 1, '6. Req'), ('p', 0, 'six'),
              ('h', 2, '6.1 Sub'), ('p', 0, 'six-one'), ('h', 1, '16. Other'), ('p', 0, 'sixteen')]

    def texts(self, section):
        return [b[2] for b in extract.filter_section(self.BLOCKS, section) if b[0] == 'p']

    def test_section_6_excludes_16_and_includes_6_1(self):
        self.assertEqual(self.texts('6'), ['six', 'six-one'])

    def test_section_1_excludes_16(self):
        self.assertEqual(self.texts('1'), ['one'])

    def test_unknown_section_is_empty(self):
        self.assertEqual(self.texts('9'), [])

    def test_large_document_is_fast(self):
        blocks = [('p', 0, 'x')] * 20000 + [('h', 1, '1. A')]
        import time
        t = time.time()
        extract.filter_section(blocks, '1')
        self.assertLess(time.time() - t, 2)


class Cli(unittest.TestCase):
    def run_cli(self, data, *args):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, 'a.docx')
            with open(f, 'wb') as fh:
                fh.write(data)
            return subprocess.run([sys.executable, SCRIPT, f, *args], capture_output=True, text=True)

    def test_output_and_stats_line(self):
        r = self.run_cli(docx(p('Hi')))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, 'Hi\n')
        self.assertIn('est_tokens', r.stderr)

    def test_not_a_docx_exits_1_with_message(self):
        r = self.run_cli(b'not a zip')
        self.assertEqual(r.returncode, 1)
        self.assertIn('error:', r.stderr)
        self.assertNotIn('Traceback', r.stderr)

    def test_missing_file_exits_1(self):
        r = subprocess.run([sys.executable, SCRIPT, '/no/such.docx'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)

    def test_unknown_section_warns_and_returns_all(self):
        r = self.run_cli(docx(p('One', 'Heading1') + p('text')), '--section', '9')
        self.assertIn('warning', r.stderr)
        self.assertIn('text', r.stdout)

    def test_zip_without_document_xml_exits_1(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('other.txt', 'x')
        r = self.run_cli(buf.getvalue())
        self.assertEqual(r.returncode, 1)


if __name__ == '__main__':
    unittest.main()
