"""Read uploaded deal documents into text segments with exact source locations.

Supported: text-readable PDF (pypdf; location = page and line), DOCX (python-docx;
paragraph number or table/row/cell), XLSX (openpyxl; sheet and cell), and pasted text
(line number). Nothing is invented: a location is recorded only where the text was read.
Scanned or image-only PDFs: there is NO OCR; pages without extractable text are disclosed
and the document is marked text_insufficient.
"""
import dataclasses as _dc
import hashlib
import io

MAX_BYTES = 20 * 1024 * 1024
TYPES = {'pdf': 'PDF', 'docx': 'DOCX', 'xlsx': 'XLSX', 'txt': 'pasted text', 'md': 'pasted text'}


@_dc.dataclass(frozen=True)
class Segment:
    location: str          # e.g. "page 2, line 14", "paragraph 7", "Terms!B4", "line 12"
    text: str


@_dc.dataclass(frozen=True)
class Document:
    document_id: str       # sha256-based id
    name: str
    file_type: str
    sha256: str
    size: int
    segments: tuple
    status: str            # read | text_insufficient | error
    messages: tuple

    def meta(self):
        return dict(document_id=self.document_id, name=self.name, file_type=self.file_type,
                    sha256=self.sha256, size=self.size, status=self.status,
                    messages=list(self.messages), segments=len(self.segments))

    def text(self):
        return '\n'.join(f'[{s.location}] {s.text}' for s in self.segments)


def _id(sha):
    return 'doc-' + sha[:16]


def _lines(prefix, text):
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip():
            out.append(Segment(f'{prefix}line {i}', line.strip()))
    return out


def read_pdf(data):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    segs, empty = [], []
    for p, page in enumerate(reader.pages, 1):
        t = page.extract_text() or ''
        lines = _lines(f'page {p}, ', t)
        if not lines:
            empty.append(p)
        segs += lines
    msgs = []
    if empty:
        msgs.append(f'no extractable text on page(s) {", ".join(map(str, empty))}: likely '
                    'scanned images; OCR is not implemented, so these pages were not read')
    status = 'read' if segs and not empty else ('text_insufficient' if not segs or empty
                                                else 'read')
    if not segs:
        msgs.append('no text could be extracted: text extraction unavailable for this PDF')
    return segs, status, msgs


def read_docx(data):
    import docx
    d = docx.Document(io.BytesIO(data))
    segs = []
    for i, p in enumerate(d.paragraphs, 1):
        if p.text.strip():
            segs.append(Segment(f'paragraph {i}', p.text.strip()))
    for t, table in enumerate(d.tables, 1):
        for r, row in enumerate(table.rows, 1):
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                segs.append(Segment(f'table {t}, row {r}', ': '.join(c for c in cells if c)))
    return segs, 'read' if segs else 'text_insufficient', [] if segs else ['no text found']


def read_xlsx(data):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    segs = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            cells = [(c.coordinate, c.value) for c in row if c.value is not None and
                     str(c.value).strip()]
            if not cells:
                continue
            first, last = cells[0][0], cells[-1][0]
            loc = f'{ws.title}!{first}' if first == last else f'{ws.title}!{first}:{last}'
            segs.append(Segment(loc, ': '.join(str(v).strip() for _, v in cells)))
    return segs, 'read' if segs else 'text_insufficient', [] if segs else ['no cells found']


def read_text(data):
    try:
        t = data.decode('utf-8')
    except UnicodeDecodeError:
        return [], 'error', ['pasted text must be UTF-8']
    segs = _lines('', t)
    return segs, 'read' if segs else 'text_insufficient', [] if segs else ['empty text']


def read_document(name, data):
    """Read one uploaded file (bytes). Never raises for content problems: errors are
    reported in the Document status/messages."""
    sha = hashlib.sha256(data).hexdigest()
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else 'txt'
    if len(data) > MAX_BYTES:
        return Document(_id(sha), name, ext, sha, len(data), (), 'error',
                        (f'file larger than {MAX_BYTES // (1024 * 1024)} MB',))
    reader = dict(pdf=read_pdf, docx=read_docx, xlsx=read_xlsx, txt=read_text,
                  md=read_text).get(ext)
    if reader is None:
        return Document(_id(sha), name, ext, sha, len(data), (), 'error',
                        (f'unsupported file type .{ext} (supported: pdf, docx, xlsx, txt)',))
    try:
        segs, status, msgs = reader(data)
    except ImportError as e:
        segs, status, msgs = [], 'error', [f'reader not installed ({e.name}); install '
                                           'the dashboard extra: pip install ".[dashboard]"']
    except Exception as e:                           # corrupt or unreadable file
        segs, status, msgs = [], 'error', [f'could not read the file: {type(e).__name__}: '
                                           f'{str(e)[:200]}']
    return Document(_id(sha), name, ext, sha, len(data), tuple(segs), status, tuple(msgs))


def from_pasted_text(text, name='pasted deal sheet.txt'):
    return read_document(name, text.encode('utf-8'))
