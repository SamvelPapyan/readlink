import io
import os
import re
import subprocess
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from PIL import Image, ImageOps

from .models import Book, ReadingDay

ASSET_DIR = Path(__file__).parent / "static" / "books"
MAX_PDF = 35 * 1024 * 1024
MAX_IMAGE = 12 * 1024 * 1024


def inspect_pdf(upload):
    if not upload or upload.size > MAX_PDF:
        raise ValidationError("Ընտրիր մինչև 35 ՄԲ չափի PDF ֆայլ։")
    try:
        with pymupdf.open(stream=upload.read(), filetype="pdf") as document:
            if not document.is_pdf or document.needs_pass or not 1 <= len(document) <= 5000:
                raise ValueError
            return len(document)
    except (ValueError, RuntimeError) as error:
        raise ValidationError("PDF-ը չի բացվում, գաղտնաբառով պաշտպանված է կամ ունի 5000-ից ավելի էջ։") from error
    finally:
        upload.seek(0)


def open_pdf(book):
    if book.pdf:
        with book.pdf.open("rb") as source:
            return pymupdf.open(stream=source.read(), filetype="pdf")
    return pymupdf.open(ASSET_DIR / "sample.pdf")


def clean_image(upload):
    if not upload or upload.size > MAX_IMAGE:
        raise ValidationError("Ընտրիր մինչև 12 ՄԲ չափի JPEG, PNG կամ WebP նկար։")
    try:
        with Image.open(upload) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 25_000_000:
                raise ValueError
            result = ImageOps.exif_transpose(image).convert("RGB")
            result.thumbnail((2400, 2400))
            return result
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise ValidationError("Նկարը չի բացվում։ Ընտրիր JPEG, PNG կամ WebP։") from error


def image_bytes(image, kind="JPEG"):
    buffer = io.BytesIO()
    image.save(buffer, kind, quality=88)
    return buffer.getvalue()


def recognize(upload):
    image = clean_image(upload)
    languages = settings.OCR_LANGUAGES
    if not re.fullmatch(r"[a-z]+(?:\+[a-z]+)*", languages):
        raise ValidationError("Ստուգիր OCR_LANGUAGES կարգավորումը։")
    command = os.getenv("TESSERACT_CMD", "tesseract")
    try:
        with TemporaryDirectory() as directory:
            image_path = Path(directory) / "page.png"
            image.save(image_path)
            result = subprocess.run(
                [command, str(image_path), "stdout", "-l", languages, "--psm", "3"],
                capture_output=True, timeout=25, check=True,
            )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValidationError("OCR-ը հասանելի չէ։ Ստուգիր Tesseract-ը և լեզվական փաթեթները կամ մուտքագրիր տեքստը ձեռքով։") from error
    return result.stdout.decode("utf-8", errors="replace").strip()[:15000]


@transaction.atomic
def update_progress(owner, book_id, *, position=None, seconds=0, status=None):
    book = Book.objects.select_for_update().get(owner=owner, pk=book_id)
    pages = 0
    if position is not None:
        if not 1 <= position <= book.total_pages:
            raise ValidationError("Էջի համարը գրքի սահմաններից դուրս է։")
        if position == book.total_pages:
            status = Book.Status.COMPLETE
        elif not status and book.status == Book.Status.WANT:
            status = Book.Status.READING
        pages = max(0, position - book.furthest)
        book.furthest = max(book.furthest, position)
        book.position = position
    if status:
        if status not in Book.Status.values:
            raise ValidationError("Անվավեր կարգավիճակ։")
        book.status = status
    if position is not None or status:
        book.save(update_fields=["position", "furthest", "status", "updated"])
    if pages or seconds:
        day, _ = ReadingDay.objects.get_or_create(book=book, day=timezone.localdate())
        ReadingDay.objects.filter(pk=day.pk).update(pages=F("pages") + pages, seconds=F("seconds") + seconds)
    return book


def recent_days():
    today = timezone.localdate()
    return [today - timedelta(days=offset) for offset in range(6, -1, -1)]
