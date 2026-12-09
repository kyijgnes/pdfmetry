"""1비트 Indexed 그림이 다른 문서를 그린 뒤에 흑백이 뒤집혀 그려지던 것(12-09 사용자 스크린샷, 3회 본문 1쪽 바닥 검은 띠).

MuPDF 캐시는 문서가 달라도 객체 번호가 같으면 같은 항목으로 본다. 앞 문서의 6번 객체(팔레트 ff 00)가 남아 있으면
뒤 문서 그림의 팔레트(6번, 00 ff)를 그것으로 읽어 흰 그림이 검게 나왔다. 앱은 다른 문서로 넘어갈 때 캐시를 비운다.
"""
from __future__ import annotations

import fitz

from app.engine.document import Document


def _pdf(pal: bytes, bit: int) -> bytes:
    """흰색 1비트 그림 한 장짜리 PDF. 객체 번호를 고정하려고 손으로 쓴다(그림 5번, 팔레트 6번)."""
    w, h = 64, 16
    data = bytes([0xFF if bit else 0x00]) * (w // 8 * h)
    content = b"q 64 0 0 16 0 0 cm /Im1 Do Q"
    bodies = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 64 16]/Resources<</XObject<</Im1 5 0 R>>>>/Contents 4 0 R>>",
        b"<</Length %d>>stream\n" % len(content) + content + b"\nendstream",
        b"<</Type/XObject/Subtype/Image/Width %d/Height %d/BitsPerComponent 1"
        b"/ColorSpace[/Indexed/DeviceGray 1 6 0 R]/Length %d>>stream\n" % (w, h, len(data)) + data + b"\nendstream",
        b"<</Length 2>>stream\n" + pal + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for n, body in enumerate(bodies, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 7\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<</Size 7/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % x
    return bytes(out)


def _min(pix: fitz.Pixmap) -> int:
    return min(pix.samples)


def test_other_document_palette_does_not_leak():
    fitz.TOOLS.store_shrink(100)
    a = Document.from_bytes(_pdf(b"\xff\x00", 0), "a.pdf")   # 색인 0 = 흰색
    b = Document.from_bytes(_pdf(b"\x00\xff", 1), "b.pdf")   # 색인 1 = 흰색
    for _ in range(2):   # 번갈아 그려도
        assert _min(a.render(0, 1.0)) == 255
        assert _min(b.render(0, 1.0)) == 255
        assert _min(b.render_bands(0, 2.0, 3)) == 255
        assert _min(a.render_bands(0, 2.0, 3)) == 255


def test_text_access_then_render_other_document():
    fitz.TOOLS.store_shrink(100)
    a = Document.from_bytes(_pdf(b"\xff\x00", 0), "a.pdf")
    b = Document.from_bytes(_pdf(b"\x00\xff", 1), "b.pdf")
    a.render(0, 1.0)
    b.words(0)   # 잠금을 거치는 다른 일 뒤에도
    assert _min(b.render(0, 1.0)) == 255
