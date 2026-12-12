import subprocess
import sys
from pathlib import Path

import pymupdf
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404, HttpResponse, JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .models import Book
from .pdf_text import reflow_pdf_text
from .services import open_pdf, recognize
from .views import owned_book, reader_text


@require_POST
@login_required
def reader_speech(request, pk):
    book = owned_book(request, pk)
    if book.format != Book.Format.PDF:
        raise Http404
    if request.POST.get("mode") == "ocr":
        page = request.POST.get("page", "")
        if not page.isascii() or not page.isdigit() or len(page) > 8 or not 1 <= int(page) <= book.total_pages:
            raise Http404
        with open_pdf(book) as document:
            source = document[int(page) - 1]
            heading, content = reader_text(book, source)
            if content.text:
                return JsonResponse({"text": f"{heading}\n{content.text}".strip()})
            scale = min(3, 1700 / max(source.rect.width, source.rect.height))
            image = source.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png")
        try:
            text = recognize(SimpleUploadedFile("page.png", image, content_type="image/png"), preserve_paragraphs=True)
            return JsonResponse({"text": reflow_pdf_text(text).text})
        except ValidationError as error:
            return JsonResponse({"error": error.messages[0]}, status=422)
    text = request.POST.get("text", "").strip()
    language = request.POST.get("language")
    print("Language: ", language)
    if not text or len(text) > 700 or language not in ("en", "hy", "ru"):
        return JsonResponse({"error": _("Ձայնային ընթերցումը չհաջողվեց։")}, status=400)
    timed = request.POST.get("timings") == "1"
    command = (
        [sys.executable, str(Path(__file__).with_name("timed_speech.py")), language]
        if timed else ["espeak-ng", "--stdout", "--stdin", "-v", language, "-s", "145"]
    )
    try:
        audio = subprocess.run(
            command,
            input=text.encode("utf-8"), capture_output=True, check=True, timeout=8,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return JsonResponse({"error": _("Ձայնային ընթերցումը հասանելի չէ։")}, status=503)
    return HttpResponse(audio, content_type="application/json" if timed else "audio/wav", headers={"Cache-Control": "no-store"})
