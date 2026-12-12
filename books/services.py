import io
import re
from datetime import timedelta
from pathlib import Path

import pymupdf
import pytesseract
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _
from PIL import Image, ImageFilter, ImageOps

from .models import Book, ReadingDay

pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD

ASSET_DIR = Path(__file__).parent / "static" / "books"
MAX_PDF = 35 * 1024 * 1024
MAX_IMAGE = 12 * 1024 * 1024


def inspect_pdf(upload):
    if not upload or upload.size > MAX_PDF:
        raise ValidationError(_("Ընտրիր մինչև 35 ՄԲ չափի PDF ֆայլ։"))
    try:
        with pymupdf.open(stream=upload.read(), filetype="pdf") as document:
            if not document.is_pdf or document.needs_pass or not 1 <= len(document) <= 5000:
                raise ValueError
            return len(document)
    except (ValueError, RuntimeError) as error:
        raise ValidationError(_("PDF-ը չի բացվում, գաղտնաբառով պաշտպանված է կամ ունի 5000-ից ավելի էջ։")) from error
    finally:
        upload.seek(0)


def imported_pdf_pages(path):
    try:
        with pymupdf.open(path, filetype="pdf") as document:
            if not document.is_pdf or document.needs_pass or not len(document):
                raise ValueError
            return len(document)
    except (OSError, ValueError, RuntimeError) as error:
        raise ValidationError(_("Ներբեռնված PDF-ը չի բացվում կամ գաղտնաբառով պաշտպանված է։")) from error


def open_pdf(book):
    if book.pdf:
        return pymupdf.open(book.pdf.path, filetype="pdf")
    return pymupdf.open(ASSET_DIR / "sample.pdf")


def clean_image(upload):
    if not upload or upload.size > MAX_IMAGE:
        raise ValidationError(_("Ընտրիր մինչև 12 ՄԲ չափի JPEG, PNG կամ WebP նկար։"))
    try:
        with Image.open(upload) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 25_000_000:
                raise ValueError
            result = ImageOps.exif_transpose(image).convert("RGB")
            result.thumbnail((2400, 2400))
            return result
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise ValidationError(_("Նկարը չի բացվում։ Ընտրիր JPEG, PNG կամ WebP։")) from error


def image_bytes(image, kind="JPEG"):
    buffer = io.BytesIO()
    image.save(buffer, kind, quality=88)
    return buffer.getvalue()


OCR_PROFILES = {
    "hy": "hye", "en": "eng", "ru": "rus", "fr": "fra", "de": "deu",
    "es": "spa", "it": "ita", "pt": "por", "ar": "ara", "ka": "kat",
}


def read_ocr(image, languages, mode, timeout, *, preserve_paragraphs=False):
    result = pytesseract.image_to_data(
        image, lang=languages, config=f"--oem 1 --psm {mode}",
        output_type=pytesseract.Output.DICT, timeout=timeout,
    )
    lines = {}
    weighted_confidence = characters = 0
    for index, value in enumerate(result["text"]):
        word = value.strip()
        if not word:
            continue
        line = tuple(result[key][index] for key in ("block_num", "par_num", "line_num"))
        lines.setdefault(line, []).append(word)
        count = len(word)
        characters += count
        weighted_confidence += max(0, float(result["conf"][index])) * count
    output_lines = []
    previous_paragraph = None
    for (block, paragraph, _line), words in lines.items():
        current_paragraph = (block, paragraph)
        if preserve_paragraphs and previous_paragraph is not None and current_paragraph != previous_paragraph:
            output_lines.append("")
        output_lines.append(" ".join(words))
        previous_paragraph = current_paragraph
    output = "\n".join(output_lines)
    return output, weighted_confidence / max(1, characters), characters


def recognize(upload, language="mixed", *, preserve_paragraphs=False):
    image = clean_image(upload)
    languages = settings.OCR_LANGUAGES if language == "mixed" else OCR_PROFILES.get(language)
    if not languages or not re.fullmatch(r"[a-z]+(?:\+[a-z]+)*", languages):
        raise ValidationError(_("Ընտրիր ճանաչման լեզուն։"))
    gray = ImageOps.grayscale(image)
    if max(gray.size) < 1600:
        scale = min(2, 1600 / max(gray.size))
        gray = gray.resize(tuple(round(size * scale) for size in gray.size), Image.Resampling.LANCZOS)
    enhanced = ImageOps.autocontrast(gray, cutoff=1).filter(ImageFilter.UnsharpMask(radius=1.2, percent=90, threshold=3))
    try:
        text, confidence, length = read_ocr(enhanced, languages, mode=3, timeout=14, preserve_paragraphs=preserve_paragraphs)
        if confidence < 84 or length < 16:
            try:
                alternative, score, other_length = read_ocr(gray, languages, mode=6, timeout=10, preserve_paragraphs=preserve_paragraphs)
            except (OSError, RuntimeError):
                if not text:
                    raise
            else:
                coverage = min(1, other_length / max(1, length))
                if alternative and (not text or score * coverage > confidence):
                    text = alternative
    except (OSError, RuntimeError) as error:
        raise ValidationError(_("OCR-ը հասանելի չէ կամ մշակումը շատ երկարեց։ Ստուգիր լեզվական փաթեթը կամ փորձիր ավելի պարզ նկար։")) from error
    return text.strip()[:15000]


@transaction.atomic
def update_progress(owner, book_id, *, position=None, seconds=0, status=None):
    book = Book.objects.select_for_update().get(owner=owner, pk=book_id)
    pages = 0
    if position is not None:
        if not 1 <= position <= book.total_pages:
            raise ValidationError(_("Էջի համարը գրքի սահմաններից դուրս է։"))
        if position == book.total_pages:
            status = Book.Status.COMPLETE
        elif not status and book.status == Book.Status.WANT:
            status = Book.Status.READING
        pages = max(0, position - book.furthest)
        book.furthest = max(book.furthest, position)
        book.position = position
    if status:
        if status not in Book.Status.values:
            raise ValidationError(_("Անվավեր կարգավիճակ։"))
        book.status = status
    if position is not None or status:
        book.save(update_fields=["position", "furthest", "status", "updated"])
    if pages or seconds:
        day, _created = ReadingDay.objects.get_or_create(book=book, day=timezone.localdate())
        ReadingDay.objects.filter(pk=day.pk).update(pages=F("pages") + pages, seconds=F("seconds") + seconds)
    return book


def recent_days():
    today = timezone.localdate()
    return [today - timedelta(days=offset) for offset in range(6, -1, -1)]
