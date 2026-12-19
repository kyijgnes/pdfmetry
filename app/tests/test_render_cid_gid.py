"""CIDFontType2 인데 속이 CFF(OTTO)인 글꼴의 글자가 딴 글자로 그려지던 것(12-19 사용자 신고, Microsoft Print To PDF 로 만든 문서).

본문 코드는 글리프 번호(GID)인데 MuPDF 는 CID 로 읽어 CFF charset 으로 한 번 더 바꿨다.
시험 글꼴은 여기서 손으로 만든다: 글리프 g 는 아래에서 g 번째 높이 칸에 놓인 막대라 어느 글리프가 나왔는지 화소로 읽는다.
"""
from __future__ import annotations

import hashlib
import struct

import fitz
import pytest

from app.engine import document, fontfix, pages
from app.engine.document import Document

N = 5                       # 글리프 수(0 은 .notdef)
SHUFFLED = [2, 4, 1, 900]   # GID 1~4 의 CID. 3 번 CID 는 없고(빈칸) 나머지는 딴 글리프를 가리킨다


def _index(items: list[bytes]) -> bytes:
    if not items:
        return b"\0\0"
    offs, o = [1], 1
    for it in items:
        o += len(it)
        offs.append(o)
    return struct.pack(">HB", len(items), 2) + b"".join(struct.pack(">H", x) for x in offs) + b"".join(items)


def _num(v: int) -> bytes:
    return b"\x1d" + struct.pack(">i", v)


def _cs(v: int) -> bytes:
    return b"\x1c" + struct.pack(">h", v)


def _bar(g: int) -> bytes:
    """폭 1000 글리프. g 번째 칸(높이 200)의 막대."""
    if g == 0:
        return bytes([14])
    y = (g - 1) * 200
    return (_cs(100) + _cs(y + 20) + bytes([21]) + _cs(800) + bytes([6]) + _cs(160) + bytes([7]) + _cs(-800) + bytes([6, 14]))


def _charset(cids: list[int], fmt: int) -> bytes:
    if fmt == 0:
        return b"\0" + b"".join(struct.pack(">H", c) for c in cids)
    return bytes([fmt]) + b"".join(struct.pack(">HB" if fmt == 1 else ">HH", c, 0) for c in cids)


def _cff(cids: list[int], fmt: int = 0, ros: bool = True) -> bytes:
    n = len(cids) + 1
    head = b"\x01\x00\x04\x02" + _index([b"TestCID"])
    strings = _index([b"Adobe", b"Korea1"]) + _index([])
    charset, fds = _charset(cids, fmt), b"\0" + bytes(n)
    chars = _index([_bar(g) for g in range(n)])
    private = _num(1000) + bytes([20])       # defaultWidthX

    def top(c, f, ch, fa, pr):
        out = (_num(391) + _num(392) + _num(0) + b"\x0c\x1e") if ros else b""
        out += _num(c) + b"\x0f" + _num(ch) + b"\x11"
        out += (_num(f) + b"\x0c\x25" + _num(fa) + b"\x0c\x24") if ros else _num(len(private)) + _num(pr) + b"\x12"
        return _index([out])

    p = len(head) + len(top(0, 0, 0, 0, 0)) + len(strings)
    c = p; f = c + len(charset); ch = f + len(fds); pr = ch + len(chars); fa = pr + len(private)
    fdarray = _index([_num(len(private)) + _num(pr) + b"\x12"])
    return head + top(c, f, ch, fa, pr) + strings + charset + fds + chars + private + fdarray


def _otto(cff: bytes, n: int = N) -> bytes:
    tabs = {
        b"CFF ": cff,
        b"head": struct.pack(">IIIIHHqqhhhhHHhhh", 0x10000, 0x10000, 0, 0x5F0F3CF5, 0, 1000, 0, 0, 0, 0, 1000, 1000, 0, 8, 2, 0, 0),
        b"hhea": struct.pack(">IhhhHhhhhhhhhhhhH", 0x10000, 1000, 0, 0, 1000, 0, 0, 1000, 1, 0, 0, 0, 0, 0, 0, 0, n),
        b"hmtx": struct.pack(">Hh", 1000, 0) * n,
        b"maxp": struct.pack(">IH", 0x5000, n),
    }
    off = 12 + 16 * len(tabs)
    dirs, body = b"", b""
    for tag, t in sorted(tabs.items()):
        dirs += tag + struct.pack(">III", 0, off + len(body), len(t))
        body += t + b"\0" * (-len(t) % 4)
    return b"OTTO" + struct.pack(">HHHH", len(tabs), 64, 2, 16) + dirs + body


def _pdf(font: bytes, subtype: str = "CIDFontType2", key: str = "FontFile2", extra: str = "/CIDToGIDMap/Identity",
         file_extra: str = "", gid_map: bytes | None = None, where: str = "page") -> bytes:
    """코드 1·2·3·4 를 가로로 늘어놓은 100x25 쪽. where 는 글이 있는 자리(page·form·annot)."""
    d = fitz.open()
    d.new_page(width=100, height=25)
    d.new_page(width=100, height=25)
    page = d[0]

    def obj(body: str, stream: bytes | None = None) -> int:
        x = d.get_new_xref()
        d.update_object(x, body)
        if stream is not None:
            d.update_stream(x, stream)
        return x

    ff = obj(f"<<{file_extra}>>", font)
    if gid_map is not None:
        extra = f"/CIDToGIDMap {obj('<<>>', gid_map)} 0 R"
    fd = obj(f"<</Type/FontDescriptor/FontName/TestCID/Flags 4/FontBBox[0 0 1000 1000]/ItalicAngle 0/Ascent 1000/Descent 0"
             f"/CapHeight 1000/StemV 80/{key} {ff} 0 R>>")
    df = obj(f"<</Type/Font/Subtype/{subtype}/BaseFont/TestCID/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
             f"/DW 1000/FontDescriptor {fd} 0 R{extra}>>")
    ft = obj(f"<</Type/Font/Subtype/Type0/BaseFont/TestCID/Encoding/Identity-H/DescendantFonts[{df} 0 R]>>")
    text = b"BT /F1 25 Tf 0 0 Td <0001000200030004> Tj ET"
    res = f"<</Font<</F1 {ft} 0 R>>>>"
    if where == "page":
        d.xref_set_key(page.xref, "Resources", res)
        d.xref_set_key(page.xref, "Contents", f"{obj('<<>>', text)} 0 R")
    else:
        fm = obj(f"<</Type/XObject/Subtype/Form/BBox[0 0 100 25]/Resources{res}>>", text)
        if where == "form":
            d.xref_set_key(page.xref, "Resources", f"<</XObject<</X1 {fm} 0 R>>>>")
            d.xref_set_key(page.xref, "Contents", f"{obj('<<>>', b'/X1 Do')} 0 R")
        else:
            an = obj(f"<</Type/Annot/Subtype/Stamp/Rect[0 0 100 25]/F 4/AP<</N {fm} 0 R>>>>")
            d.xref_set_key(page.xref, "Annots", f"[{an} 0 R]")
    return d.tobytes()


BAD = _otto(_cff(SHUFFLED))
RIGHT = [1, 2, 3, 4]


def _glyphs(pix: fitz.Pixmap) -> list[int]:
    """네 자리마다 어느 글리프가 그려졌나(막대의 높이 칸). 빈칸이면 0."""
    z = pix.width / 100
    out = []
    for k in range(4):
        x = int((k * 25 + 12) * z)
        hit = [g for g in range(1, 5) if pix.pixel(x, int((25 - (g - 1) * 5 - 2.5) * z))[0] < 128]
        out.append(hit[0] if len(hit) == 1 else (0 if not hit else -1))
    return out


@pytest.mark.parametrize("fmt", [0, 1, 2])
def test_draws_by_gid(fmt):
    doc = Document.from_bytes(_pdf(_otto(_cff(SHUFFLED, fmt))), "a.pdf")
    assert _glyphs(doc.render(0, 4.0)) == RIGHT
    assert _glyphs(doc.render_bands(0, 4.0, 3)) == RIGHT


@pytest.mark.parametrize("where", ["form", "annot"])
def test_inside_form_and_annotation(where):
    assert _glyphs(Document.from_bytes(_pdf(BAD, where=where), "a.pdf").render(0, 4.0)) == RIGHT


def test_open_changes_nothing_and_save_keeps_glyphs(tmp_path):
    p = str(tmp_path / "a.pdf")
    open(p, "wb").write(_pdf(BAD))
    before = hashlib.sha256(open(p, "rb").read()).hexdigest()
    doc = Document(p)
    assert _glyphs(doc.render(0, 4.0)) == RIGHT
    assert not doc.modified and not doc.can_undo()
    assert hashlib.sha256(open(p, "rb").read()).hexdigest() == before
    # 쪽을 한 번도 그리지 않고 저장해도(저장 때 글꼴 줄이기가 돈다) 글리프가 남는다
    doc = Document(p)
    doc.save(str(tmp_path / "b.pdf"))
    assert _glyphs(doc.render(0, 4.0)) == RIGHT
    assert _glyphs(Document(str(tmp_path / "b.pdf")).render(0, 4.0)) == RIGHT


def test_undo_redo_and_adopt():
    doc = Document.from_bytes(_pdf(BAD), "a.pdf")
    doc.snapshot()                       # 아직 안 그린 문서의 사본
    doc.fitz.new_page()
    assert _glyphs(doc.render(0, 4.0)) == RIGHT
    assert doc.undo() and _glyphs(doc.render(0, 4.0)) == RIGHT
    assert doc.redo() and _glyphs(doc.render(0, 4.0)) == RIGHT
    doc.adopt(doc.copy())
    assert _glyphs(doc.render(0, 4.0)) == RIGHT


def test_moved_to_another_document(tmp_path):
    src = fitz.open("pdf", _pdf(BAD))
    out = fitz.open()
    out.insert_pdf(src)                  # 합치기·추출
    assert _glyphs(out[0].get_pixmap(matrix=fitz.Matrix(4, 4))) == RIGHT
    assert _glyphs(fitz.open("pdf", out.tobytes(garbage=3))[0].get_pixmap(matrix=fitz.Matrix(4, 4))) == RIGHT
    one = fitz.open()                    # 쪽을 그림처럼 얹기(모아 찍기·배경)
    pg = one.new_page(width=100, height=25)
    pg.show_pdf_page(pg.rect, fitz.open("pdf", _pdf(BAD)), 0)
    assert _glyphs(pg.get_pixmap(matrix=fitz.Matrix(4, 4))) == RIGHT
    p = str(tmp_path / "src.pdf")        # 열린 문서에 다른 파일 끼우기(이미 그린 문서)
    open(p, "wb").write(_pdf(BAD))
    doc = Document.blank()
    doc.render(0)
    pages.insert_from_pdf(doc, 1, p)
    assert _glyphs(doc.render(1, 4.0)) == RIGHT


def test_signed_file_stays_valid(tmp_path):
    """서명한 문서를 열어 그려도 파일의 서명이 그대로 맞고, 「고침」 이 없으니 서명 확인은 파일 바이트로 한다."""
    from app.engine import dsign as G
    pfx = G.create_id("홍길동", "hong@example.com", "test1234", path=str(tmp_path / "id.pfx"))["path"]
    signed = G.sign_bytes(_pdf(BAD), G.SignRequest(pfx, "test1234", new_page=1, new_rect=(10, 5, 60, 20)))
    p = str(tmp_path / "s.pdf")
    open(p, "wb").write(signed)
    doc = Document(p)
    assert _glyphs(doc.render(0, 4.0)) == RIGHT
    assert not doc.modified
    assert open(p, "rb").read() == signed
    assert _intact(open(p, "rb").read())


def _intact(data: bytes) -> bool:
    import io
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    sig = PdfFileReader(io.BytesIO(data), strict=False).embedded_signatures[0]
    st = validate_pdf_signature(sig)
    return st.intact and st.valid


def test_other_fonts_are_left_alone():
    shown = [3, 1, 0, 2]                 # CID 로 읽는 것이 맞는 글꼴: 코드 1 → GID 3 …
    raw = _cff(SHUFFLED)
    for data in (
        _pdf(raw, "CIDFontType0", "FontFile3", "", "/Subtype/CIDFontType0C"),
        _pdf(BAD, "CIDFontType0", "FontFile3", "", "/Subtype/OpenType"),
    ):
        doc = Document.from_bytes(data, "a.pdf")
        assert _glyphs(doc.render(0, 4.0)) == shown
        assert _font_streams(doc.fitz) & {raw, BAD}
    # 표가 스트림으로 있으면 그대로 둔다
    doc = Document.from_bytes(_pdf(BAD, gid_map=struct.pack(">5H", 0, 4, 3, 2, 1)), "a.pdf")
    doc.render(0)
    assert BAD in _font_streams(doc.fitz)


def _font_streams(f: fitz.Document) -> set[bytes]:
    return {f.xref_stream(x) for x in range(1, f.xref_length()) if f.xref_is_stream(x)}


def test_identity_charset_skips():
    fix = fontfix.identity_charset
    assert fix(BAD) and len(fix(BAD)) == len(BAD)
    assert fix(fix(BAD)) is None                              # 한 번이면 된다
    assert fix(_otto(_cff([1, 2, 3, 4]))) is None             # 이미 1:1
    assert fix(_otto(_cff(SHUFFLED, ros=False))) is None      # CID 방식이 아닌 CFF
    assert fix(_otto(_cff([7]), 2)) is not None               # 글리프 둘(가장 짧은 표)
    assert fix(b"\0\1\0\0" + BAD[4:]) is None
    for cut in range(0, len(BAD), 7):                         # 잘린 글꼴에도 죽지 않는다
        fix(BAD[:cut])


def test_broken_font_still_opens():
    doc = Document.from_bytes(_pdf(BAD[:150]), "a.pdf")
    doc.render(0)
    assert document.fontfix is fontfix
