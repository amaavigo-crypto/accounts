"""Reading text out of invoices without AI.

1. PDFs made by software carry their own text: PyMuPDF reads it with exact positions.
2. Scanned pages and photos go through Tesseract OCR (classic character recognition)
   after simple image clean-up (grayscale, contrast, upscale, rotation fix).

Every word keeps a box normalised to 0..1 of the page, so the field rules, zone
templates and masking all work the same way for text PDFs and scans.
"""
import io
import os
from dataclasses import dataclass, field
from statistics import median

import fitz
from PIL import Image, ImageFilter, ImageOps, ImageSequence

MAX_PAGES = int(os.getenv("INVOICE_MAX_PAGES", "50"))
MAX_OCR_PAGES = int(os.getenv("INVOICE_MAX_OCR_PAGES", "30"))
OCR_DPI = 300
MIN_TEXT_CHARS = 25          # fewer embedded characters than this on a page -> OCR it
OCR_TIMEOUT_SECONDS = 90
MAX_IMAGE_SIDE = 5000

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".tif": "image/tiff", ".tiff": "image/tiff"}


class ExtractionError(Exception):
    pass


@dataclass
class Page:
    n: int
    method: str                      # TEXT | OCR | NONE
    words: list = field(default_factory=list)   # {"t": str, "b": [x0, y0, x1, y1], "c": confidence 0-100}
    note: str | None = None

    def as_json(self):
        return {"n": self.n, "method": self.method, "words": self.words, "note": self.note}


def _pytesseract():
    import pytesseract
    cmd = os.getenv("TESSERACT_CMD")
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    return pytesseract


def tesseract_available() -> bool:
    try:
        _pytesseract().get_tesseract_version()
        return True
    except Exception:
        return False


def sniff_type(content: bytes) -> str | None:
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    return None


def count_pages(content: bytes, content_type: str) -> int:
    if content_type == "application/pdf":
        try:
            with fitz.open(stream=content, filetype="pdf") as pdf:
                if pdf.needs_pass:
                    raise ExtractionError("PDF is password-protected. Remove the password and upload again.")
                return pdf.page_count
        except ExtractionError:
            raise
        except Exception:
            raise ExtractionError("PDF is damaged or cannot be opened")
    try:
        with Image.open(io.BytesIO(content)) as img:
            return getattr(img, "n_frames", 1)
    except Exception:
        raise ExtractionError("Image is damaged or cannot be opened")


# ---------------------------------------------------------------- text PDF

def _pdf_words(page) -> list:
    w, h = page.rect.width or 1, page.rect.height or 1
    out = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        text = text.strip()
        if text:
            out.append({"t": text, "b": [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)], "c": 100})
    return out


# ---------------------------------------------------------------- OCR

def _prepare(img: Image.Image) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("L", "RGB"):
        img = img.convert("RGB")
    img = img.convert("L")
    longest = max(img.size)
    if longest > MAX_IMAGE_SIDE:
        scale = MAX_IMAGE_SIDE / longest
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    elif longest < 1800:                       # phone thumbnails / low-res scans: upscale for Tesseract
        scale = 2200 / longest
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=1)
    img = img.filter(ImageFilter.MedianFilter(3))
    return img


def _fix_rotation(pt, img: Image.Image) -> Image.Image:
    """Sideways/upside-down scans: Tesseract's orientation detector, no AI."""
    try:
        osd = pt.image_to_osd(img, output_type=pt.Output.DICT, timeout=30)
        angle = int(osd.get("rotate", 0))
        if angle and float(osd.get("orientation_conf", 0)) > 1.5:
            return img.rotate(-angle, expand=True, fillcolor=255)
    except Exception:
        pass
    return img


def ocr_image(img: Image.Image) -> list:
    pt = _pytesseract()
    img = _fix_rotation(pt, _prepare(img))
    data = pt.image_to_data(img, lang=os.getenv("TESSERACT_LANG", "eng"), config="--oem 1 --psm 3",
                            output_type=pt.Output.DICT, timeout=OCR_TIMEOUT_SECONDS)
    W, H = img.size
    out = []
    for i, text in enumerate(data["text"]):
        text = (text or "").strip()
        conf = float(data["conf"][i])
        if not text or conf < 0:
            continue
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        out.append({"t": text, "b": [round(x / W, 4), round(y / H, 4), round((x + w) / W, 4), round((y + h) / H, 4)], "c": round(conf)})
    return out


# ---------------------------------------------------------------- entry point

def extract_pages(content: bytes, content_type: str) -> list[Page]:
    ocr_ok = tesseract_available()
    pages: list[Page] = []
    ocr_used = 0

    def ocr_page(n, img_factory):
        nonlocal ocr_used
        if not ocr_ok:
            return Page(n, "NONE", note="Scanned page: Tesseract OCR is not installed on the server")
        if ocr_used >= MAX_OCR_PAGES:
            return Page(n, "NONE", note=f"OCR limit reached ({MAX_OCR_PAGES} pages); enter remaining details by hand")
        ocr_used += 1
        try:
            return Page(n, "OCR", ocr_image(img_factory()))
        except RuntimeError as e:      # pytesseract timeout
            return Page(n, "NONE", note=f"OCR timed out on this page: {e}")

    if content_type == "application/pdf":
        with fitz.open(stream=content, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise ExtractionError("PDF is password-protected")
            for i, page in enumerate(pdf):
                if i >= MAX_PAGES:
                    break
                words = _pdf_words(page)
                if sum(len(w["t"]) for w in words) >= MIN_TEXT_CHARS:
                    pages.append(Page(i + 1, "TEXT", words))
                    continue

                def render(page=page):
                    pix = page.get_pixmap(dpi=OCR_DPI, colorspace=fitz.csGRAY)
                    return Image.frombytes("L", (pix.width, pix.height), pix.samples)
                pages.append(ocr_page(i + 1, render))
    else:
        with Image.open(io.BytesIO(content)) as img:
            for i, frame in enumerate(ImageSequence.Iterator(img)):
                if i >= MAX_PAGES:
                    break
                frame_copy = frame.copy()
                pages.append(ocr_page(i + 1, lambda f=frame_copy: f))
    if not pages:
        raise ExtractionError("No pages found in file")
    return pages


def method_of(pages: list[Page]) -> str:
    kinds = {p.method for p in pages if p.method != "NONE"}
    if not kinds:
        return "NONE"
    return kinds.pop() if len(kinds) == 1 else "MIXED"


# ---------------------------------------------------------------- layout helpers

def visual_lines(words: list) -> list[list]:
    """Group words into lines by vertical position (works across table columns)."""
    if not words:
        return []
    heights = [max(w["b"][3] - w["b"][1], 0.002) for w in words]
    tol = median(heights) * 0.6
    ws = sorted(words, key=lambda w: ((w["b"][1] + w["b"][3]) / 2, w["b"][0]))
    lines, cur, cur_y = [], [], None
    for w in ws:
        yc = (w["b"][1] + w["b"][3]) / 2
        if cur and abs(yc - cur_y) > tol:
            lines.append(sorted(cur, key=lambda x: x["b"][0]))
            cur = []
        cur.append(w)
        cur_y = sum((x["b"][1] + x["b"][3]) / 2 for x in cur) / len(cur)
    if cur:
        lines.append(sorted(cur, key=lambda x: x["b"][0]))
    return lines


def page_text(words: list) -> str:
    return "\n".join(" ".join(w["t"] for w in line) for line in visual_lines(words))


def render_page_png(content: bytes, content_type: str, page_no: int, boxes: list | None = None, width: int = 1240) -> bytes:
    """Preview image of one page; optional black boxes over sensitive values."""
    from PIL import ImageDraw
    if content_type == "application/pdf":
        with fitz.open(stream=content, filetype="pdf") as pdf:
            if not 1 <= page_no <= pdf.page_count:
                raise ExtractionError("Page out of range")
            page = pdf[page_no - 1]
            zoom = width / (page.rect.width or 1)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    else:
        with Image.open(io.BytesIO(content)) as src:
            frames = list(ImageSequence.Iterator(src))
            if not 1 <= page_no <= len(frames):
                raise ExtractionError("Page out of range")
            img = ImageOps.exif_transpose(frames[page_no - 1].copy()).convert("RGB")
            if img.width != width:
                img = img.resize((width, int(img.height * width / img.width)), Image.LANCZOS)
    if boxes:
        draw = ImageDraw.Draw(img)
        W, H = img.size
        for b in boxes:
            x0, y0, x1, y1 = b
            draw.rectangle([x0 * W - 2, y0 * H - 2, x1 * W + 2, y1 * H + 2], fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
