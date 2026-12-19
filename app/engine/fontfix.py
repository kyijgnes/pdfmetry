"""글자가 딴 글자로 그려지는 글꼴 바로잡기: CIDFontType2 인데 속은 CFF(OTTO)인 것.

Microsoft Print To PDF 는 OpenType(CFF) 글꼴을 CIDFontType2·CIDToGIDMap /Identity 로 싣는다. 본문 코드는 글리프 번호(GID)인데,
MuPDF 는 그 글꼴이 CID 방식 CFF 이면 코드를 CID 로 읽고 CFF 안의 charset(GID → CID 표)으로 한 번 더 바꾼다.
표가 1:1 이 아닌 글꼴(어도비 한글 글꼴 등)은 모든 글자가 딴 글자나 빈칸이 된다(12-19, PyMuPDF 1.27.2.3).

charset 을 1:1(CID = GID)로 다시 적으면 어느 쪽으로 읽어도 같은 글리프다. 글리프·폭·글자 정보는 그대로고 글꼴 길이도 안 바뀐다.
열린 문서(메모리)에만 적는다. 디스크의 파일은 사용자가 저장할 때만 바뀐다.

쪽을 처음 읽을 때 그 쪽 글꼴만 본다. 화면·썸네일·인쇄·변환·합치기가 저마다 fitz 문서를 열므로 `install()` 이 fitz.Document 의
load_page·subset_fonts 앞에 한 번 걸어 둔다(문서를 여는 시간은 그대로).
"""
from __future__ import annotations

import struct

import fitz
from pymupdf import mupdf as m


def _index(b: bytes, p: int) -> tuple[int, int, int]:
    """CFF INDEX → (개수, 첫 항목 시작, INDEX 끝)."""
    n = struct.unpack_from(">H", b, p)[0]
    if n == 0:
        return 0, p + 2, p + 2
    sz = b[p + 2]
    base = p + 3 + (n + 1) * sz - 1
    last = int.from_bytes(b[p + 3 + n * sz:p + 3 + (n + 1) * sz], "big")
    return n, base + 1, base + last


def _top_dict(b: bytes) -> dict[int, list[int]]:
    """CFF 첫 글꼴의 Top DICT. 두 바이트 연산자는 0x0C00 + 둘째 바이트. 실수 값은 쓰지 않아 0 으로 둔다."""
    _, _, p = _index(b, b[2])                # Name INDEX 다음이 Top DICT INDEX
    n, i, _ = _index(b, p)
    if n != 1:
        raise ValueError("Top DICT")
    sz = b[p + 2]
    end = i - 1 + int.from_bytes(b[p + 3 + sz:p + 3 + 2 * sz], "big")
    out: dict[int, list[int]] = {}
    args: list[int] = []
    while i < end:
        c = b[i]
        i += 1
        if c <= 21:
            if c == 12:
                c = 0x0C00 | b[i]
                i += 1
            out[c] = args
            args = []
        elif c == 28:
            args.append(struct.unpack_from(">h", b, i)[0]); i += 2
        elif c == 29:
            args.append(struct.unpack_from(">i", b, i)[0]); i += 4
        elif c == 30:
            while b[i] & 15 != 15:
                i += 1
            i += 1
            args.append(0)
        elif 32 <= c <= 246:
            args.append(c - 139)
        elif 247 <= c <= 250:
            args.append((c - 247) * 256 + b[i] + 108); i += 1
        elif 251 <= c <= 254:
            args.append(-(c - 251) * 256 - b[i] - 108); i += 1
        else:
            raise ValueError("DICT")
    return out


def identity_charset(font: bytes) -> bytes | None:
    """CID 방식 CFF 가 든 OTTO 글꼴의 charset 을 CID = GID 로 고친 글꼴. 고칠 것이 없으면(아닌 글꼴·이미 1:1·깨진 글꼴) None."""
    try:
        if font[:4] != b"OTTO":
            return None
        tables = {font[o:o + 4]: struct.unpack_from(">II", font, o + 8)
                  for o in range(12, 12 + 16 * struct.unpack_from(">H", font, 4)[0], 16)}
        off, size = tables[b"CFF "]
        cff = font[off:off + size]
        top = _top_dict(cff)
        cs = top.get(15, [0])[0]
        if 0x0C1E not in top or cs <= 2:     # ROS 가 없으면 CID 방식이 아니다. 0~2 는 정해진 표라 글꼴 안에 자리가 없다
            return None
        n = struct.unpack_from(">H", cff, top[17][0])[0]      # 글리프 수
        if n < 2:
            return None
        # 지금 표가 차지한 길이와 1:1 인지
        fmt, p, gid, same = cff[cs], cs + 1, 1, True
        if fmt == 0:
            same = cff[p:p + 2 * (n - 1)] == struct.pack(f">{n - 1}H", *range(1, n))
            p += 2 * (n - 1)
        elif fmt in (1, 2):
            while gid < n:
                first, left = struct.unpack_from(">HB" if fmt == 1 else ">HH", cff, p)
                same = same and first == gid
                gid += left + 1
                p += 2 + fmt
        else:
            return None
        if same or p > len(cff):
            return None
        # 1:1 표는 범위 하나라 3~5 바이트다. 1:1 이 아닌 표는 늘 이만큼은 차지하므로 그 자리에 덮어쓴다
        if n == 2:
            new = struct.pack(">BH", 0, 1)
        elif n <= 257:
            new = struct.pack(">BHB", 1, 1, n - 2)
        else:
            new = struct.pack(">BHH", 2, 1, n - 2)
        if len(new) > p - cs:
            return None
        at = off + cs
        return font[:at] + new + font[at + len(new):]
    except (struct.error, IndexError, KeyError, ValueError):
        return None


def _fix_font(doc: fitz.Document, font) -> bool:
    if m.pdf_to_name(m.pdf_dict_gets(font, "Subtype")) != "Type0":
        return False
    df = m.pdf_array_get(m.pdf_dict_gets(font, "DescendantFonts"), 0)
    if m.pdf_to_name(m.pdf_dict_gets(df, "Subtype")) != "CIDFontType2":
        return False
    if m.pdf_is_stream(m.pdf_dict_gets(df, "CIDToGIDMap")):   # 표가 따로 있으면 MuPDF 가 그 표를 쓴다
        return False
    ff = m.pdf_dict_gets(m.pdf_dict_gets(df, "FontDescriptor"), "FontFile2")
    if not m.pdf_is_stream(ff):
        return False
    head = m.pdf_open_stream(ff)             # 앞 4바이트만 푼다(보통 TrueType 이라 여기서 끝난다)
    if bytes(m.fz_read_byte(head) & 255 for _ in range(4)) != b"OTTO":
        return False
    xref = m.pdf_to_num(ff)
    new = identity_charset(doc.xref_stream(xref))
    if new is None:
        return False
    doc.update_stream(xref, new)
    return True


def _walk(doc: fitz.Document, res, seen: set) -> bool:
    """자원 사전의 글꼴과 그 안의 Form(겹친 것까지)."""
    hit = False
    fonts = m.pdf_dict_gets(res, "Font")
    for i in range(m.pdf_dict_len(fonts)):
        f = m.pdf_dict_get_val(fonts, i)
        x = m.pdf_to_num(f)
        if x and x in seen:
            continue
        seen.add(x)
        hit = _fix_font(doc, f) or hit
    xobjs = m.pdf_dict_gets(res, "XObject")
    for i in range(m.pdf_dict_len(xobjs)):
        hit = _walk_form(doc, m.pdf_dict_get_val(xobjs, i), seen) or hit
    return hit


def _walk_form(doc: fitz.Document, o, seen: set) -> bool:
    x = m.pdf_to_num(o)
    if not x or x in seen:
        return False
    seen.add(x)
    res = m.pdf_dict_gets(o, "Resources")
    return bool(m.pdf_dict_len(res)) and _walk(doc, res, seen)


def fix_page(doc: fitz.Document, page_obj) -> None:
    """쪽 하나가 쓰는 글꼴(본문·Form·주석 모양)을 본다. 한 번 본 쪽·글꼴은 다시 보지 않는다."""
    seen = doc.__dict__.setdefault("_pdfapp_fonts", set())
    key = ("page", m.pdf_to_num(page_obj))
    if key in seen:
        return
    seen.add(key)
    hit = _walk(doc, m.pdf_dict_get_inheritable(page_obj, m.pdf_new_name("Resources")), seen)
    annots = m.pdf_dict_gets(page_obj, "Annots")
    for i in range(m.pdf_array_len(annots)):
        n = m.pdf_dict_gets(m.pdf_dict_gets(m.pdf_array_get(annots, i), "AP"), "N")
        if m.pdf_is_stream(n):
            hit = _walk_form(doc, n, seen) or hit
    if hit:
        fitz.TOOLS.store_shrink(100)         # 이미 읽어 둔 글꼴이 있으면 버린다


def install() -> None:
    """fitz.Document 에 한 번만 건다. 바로잡다 실패해도(깨진 글꼴·객체) 쪽은 하던 대로 열린다."""
    cls = fitz.Document
    if getattr(cls, "_pdfapp_fontfix", False):
        return
    cls._pdfapp_fontfix = True
    load_page, subset_fonts = cls.load_page, cls.subset_fonts

    def load(self, page_id):
        page = load_page(self, page_id)
        pp = m.pdf_page_from_fz_page(page.this)
        if pp.m_internal:
            try:
                fix_page(self, pp.obj())
            except Exception:  # noqa: BLE001
                pass
        return page

    def subset(self, *a, **kw):
        # 줄이기도 MuPDF 가 읽은 글리프만 남긴다. 아직 안 본 쪽이 있으면 먼저 바로잡는다
        for i in range(self.page_count):
            self.load_page(i)
        return subset_fonts(self, *a, **kw)

    cls.load_page, cls.subset_fonts = load, subset
