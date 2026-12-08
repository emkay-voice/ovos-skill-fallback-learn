# Copyright 2026 emkay-voice
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""What has been learned, as a page to print - a PDF to put in the drawer.

Written by hand, with no library: A4, the PDF standard fonts (Helvetica),
WinAnsi text - enough for the Latin-script languages the skill speaks. Each
answer is its question in bold, the answers under it, and the other ways of
asking it in small grey type."""
import base64

A4 = (595, 842)
MARGIN = 56
#: Helvetica's average letter width, as a share of the font size - for
#: breaking lines; a little wide rather than running off the page
WIDTH = 0.53


def _text(s):
    raw = str(s).encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _wrap(text, size, width):
    per_line = max(10, int(width / (size * WIDTH)))
    lines, line = [], ""
    for word in str(text).split():
        if line and len(line) + 1 + len(word) > per_line:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
        while len(line) > per_line:
            lines.append(line[:per_line])
            line = line[per_line:]
    return lines + ([line] if line else [])


class _Pages:
    def __init__(self):
        self.pages = []
        self.y = 0
        self.new()

    def new(self):
        self.pages.append([])
        self.y = A4[1] - MARGIN

    def line(self, text, font="F1", size=11, grey=False, before=0):
        if self.y - before - size < MARGIN:
            self.new()
        else:
            self.y -= before
        self.y -= size * 1.3
        colour = b"0.45 g" if grey else b"0 g"
        self.pages[-1].append(colour + b" BT /" + font.encode() + b" %d Tf %d %d Td (" % (size, MARGIN, self.y)
                              + _text(text) + b") Tj ET")

    def keep(self, height):
        """Start a new page if `height` points don't fit on this one."""
        if self.y - height < MARGIN:
            self.new()


def pdf(title, intro, entries, also_asked):
    """The PDF as bytes. `entries`: (question, [answers], [other ways of
    asking]); `also_asked`: the label before those ("Also asked as")."""
    width = A4[0] - 2 * MARGIN
    out = _Pages()
    out.line(title, "F2", 20)
    for line in _wrap(intro, 10, width):
        out.line(line, size=10, grey=True)
    for question, answers, others in entries:
        out.keep(50)
        for n, line in enumerate(_wrap(question, 12, width)):
            out.line(line, "F2", 12, before=14 if n == 0 else 0)
        for answer in answers:
            for line in _wrap(answer, 11, width):
                out.line(line, size=11)
        if others:
            for line in _wrap(f"{also_asked}: " + " · ".join(others), 9, width):
                out.line(line, size=9, grey=True)

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
    kids = []
    for page in out.pages:
        stream = b"\n".join(page)
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R "
                       b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>" % (A4[0], A4[1], len(objects)))
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)

    body = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    body += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(body)


def pdf_base64(*args):
    return base64.b64encode(pdf(*args)).decode("ascii")
