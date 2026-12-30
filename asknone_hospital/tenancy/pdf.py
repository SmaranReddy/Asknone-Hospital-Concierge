"""A plain one-column A4 PDF from text: enough for a synthetic report a person can open, print and recognise as synthetic. No dependency."""
import textwrap

WIDTH, HEIGHT, MARGIN, LINE = 595, 842, 56, 15
STAMP = "SYNTHETIC DEMO DATA - NOT REAL PATIENT RECORDS"


def _escape(text):
    text = text.translate({0x2013: "-", 0x2014: "-", 0x2018: "'", 0x2019: "'", 0x20B9: "Rs ", 0x2022: "-"})
    return text.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def render(title, facts, body, footer, synthetic=True):
    """`facts` are (label, value) pairs under the title. Returns the file's bytes."""
    lines = [("B", 17, title), ("F", 10, "")]
    lines += [("F", 10, f"{label}: {value}") for label, value in facts if value] + [("F", 10, "")]
    for paragraph in body.split("\n"):
        lines += [("F", 11, x) for x in textwrap.wrap(paragraph, 88)] or [("F", 11, "")]
    lines += [("F", 10, "")] + [("F", 9, x) for x in textwrap.wrap(footer, 105)]
    per_page = (HEIGHT - 2 * MARGIN - 30) // LINE
    pages = [lines[i:i + per_page] for i in range(0, len(lines), per_page)]
    streams = []
    for page in pages:
        out = [b"BT /B 9 Tf 0.75 0.1 0.1 rg %d %d Td (%s) Tj ET" % (MARGIN, HEIGHT - 36, STAMP.encode())] if synthetic else []
        y = HEIGHT - MARGIN - 20
        for font, size, text in page:
            out.append(b"BT /%s %d Tf 0.07 0.13 0.27 rg %d %d Td (%s) Tj ET" % (font.encode(), size, MARGIN, y, _escape(text)))
            y -= LINE if size < 14 else 22
        streams.append(b"\n".join(out))
    return assemble(streams)


def assemble(streams):
    """A PDF file of A4 pages from their content streams; fonts F (Helvetica) and B (bold)."""
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"", b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold/Encoding/WinAnsiEncoding>>"]
    kids = []
    for stream in streams:
        objects.append(b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream))
        objects.append(b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]/Resources<</Font<</F 3 0 R/B 4 0 R>>>>/Contents %d 0 R>>" % (WIDTH, HEIGHT, len(objects)))
        kids.append(len(objects))
    objects[1] = b"<</Type/Pages/Count %d/Kids[%s]>>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids))
    out, at = b"%PDF-1.4\n", []
    for i, body_ in enumerate(objects, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (i, body_)
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, table)
