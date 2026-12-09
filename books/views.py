import re
from collections import defaultdict
from secrets import token_hex

import pymupdf
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .auth_views import begin_email
from .catalog import CATALOG, EXAMPLE_QUOTE, GENRES, add_catalog, items
from .models import Account, Book, Note, ReadingDay
from .services import (clean_image, image_bytes, inspect_pdf, open_pdf, recognize,
                       recent_days, update_progress)

COLUMNS = (4, 5, 6, 8)
THEMES = {"day": "Լուսավոր", "night": "Մուգ", "sepia": "Սեպիա"}
FONTS = {"serif": "Serif", "sans": "Sans serif"}
TOUR = [
    ("Անձնական գրադարան", "Ավելացրու տպագիր կամ PDF գիրք և շարունակիր այն էջից, որտեղ կանգ ես առել։", "atomic"),
    ("Բացահայտել գրքեր", "Ընտրիր հետաքրքրություններդ՝ համապատասխան առաջարկները առաջինը տեսնելու համար։", "deep"),
    ("Ընթերցիչ", "Կարգավորիր ընթերցման տեսքը և անցիր անհրաժեշտ էջին։", "thinking"),
    ("Նշումներ և ընդգծումներ", "Ընթերցելիս ընտրիր հատված և պահպանիր այն նշումներում։", "time"),
    ("Book Memory", "Լուսանկարիր տպագիր էջը, խմբագրիր ճանաչված տեքստը և պահպանիր կարևոր միտքը։", "scan"),
    ("Ընթերցանության առաջընթաց", "Սահմանիր նպատակներ և հետևիր ընթերցած էջերին։", "deep"),
    ("Պրոֆիլ և կարգավորումներ", "Փոփոխիր պրոֆիլդ կամ կարգավորիր «Բացահայտել» բաժնի դասավորությունը։", "friends"),
]


def number(value, low, high, label="Թիվը"):
    try:
        parsed = int(str(value))
    except (ValueError, TypeError) as error:
        raise ValidationError(f"{label} մուտքագրիր թվով։") from error
    if not low <= parsed <= high:
        raise ValidationError(f"{label} պետք է լինի {low}–{high} միջակայքում։")
    return parsed


def owner_books(user):
    return Book.objects.filter(owner=user)


def owned_book(request, pk):
    return get_object_or_404(owner_books(request.user), pk=pk)


def library_context(request):
    collection = owner_books(request.user)
    return {
        "active_count": collection.filter(status=Book.Status.READING).count(),
        "book_choices": collection.order_by("title"), "genres": GENRES,
        "library_genres": sorted(set(GENRES) | set(collection.exclude(genre="").values_list("genre", flat=True))),
        "status_options": Book.Status.choices, "note_kinds": Note.Kind.choices,
    }


def page(request, name, **context):
    return render(request, f"books/{name}.html", {**library_context(request), "nav": name, **context})


def library_filters(request, query):
    term = request.GET.get("q", "").strip()[:160]
    status, genre = request.GET.get("status", ""), request.GET.get("genre", "")
    if term:
        query = query.filter(search_text__contains=term.casefold())
    if status in Book.Status.values:
        query = query.filter(status=status)
    if genre:
        query = query.filter(genre=genre)
    order = "title" if request.GET.get("sort") == "title" else "-updated"
    return query.order_by(order, "id")


@login_required
def home(request):
    collection = owner_books(request.user)
    featured = (collection.filter(catalog_key="atomic", status=Book.Status.READING).first()
                or collection.filter(status=Book.Status.READING).order_by("-updated").first())
    full = bool(request.GET.get("all") or any(request.GET.get(k) for k in ("q", "status", "genre", "sort")))
    books = library_filters(request, collection) if full else collection.exclude(pk=featured.pk if featured else None)
    demo_order = ["atomic", "deep", "thinking", "time", "friends"]
    pagination = None
    if full:
        pagination = Paginator(books, 32).get_page(request.GET.get("list_page"))
        books = pagination.object_list
    else:
        books = sorted(books.order_by("-updated")[:24], key=lambda book: (
            demo_order.index(book.catalog_key) if book.catalog_key in demo_order else -1))
    recent = Note.objects.filter(book__owner=request.user).exclude(kind=Note.Kind.BOOKMARK).select_related("book").order_by("-created")[:2]
    return page(request, "home", featured=featured, books=books, recent=recent,
                full=full, pagination=pagination, tour=TOUR if request.user.onboarding else [])


@login_required
def discover(request):
    term = request.GET.get("q", "").strip().casefold()
    genre = request.GET.get("genre", "")
    catalog = [item for item in items() if term in " ".join(
        [item["title"], item["author"], item["genre"]]).casefold() and (not genre or item["genre"] == genre)]
    catalog.sort(key=lambda item: item["genre"] not in request.user.interests)
    return page(request, "discover", catalog=catalog, columns=COLUMNS,
                owned_keys=set(owner_books(request.user).values_list("catalog_key", flat=True)))


@require_POST
@login_required
def add_book(request):
    key = request.POST.get("catalog")
    if key:
        if key not in CATALOG:
            raise Http404
        add_catalog(request.user, key)
        messages.success(request, "Գիրքը գրադարանում է։")
        return redirect("discover")
    title = request.POST.get("title", "").strip()[:220]
    kind = request.POST.get("format")
    try:
        if not title or kind not in Book.Format.values:
            raise ValidationError("Մուտքագրիր գրքի վերնագիրը և ձևաչափը։")
        pdf = request.FILES.get("pdf") if kind == Book.Format.PDF else None
        total = inspect_pdf(pdf) if kind == Book.Format.PDF else number(
            request.POST.get("total"), 1, 100000, "Էջերի քանակը")
        cover_upload = request.FILES.get("cover")
        cover = clean_image(cover_upload) if cover_upload else None
        if cover:
            cover.thumbnail((640, 900))
        book = Book(owner=request.user, title=title, format=kind, total_pages=total,
                    author=request.POST.get("author", "").strip()[:180],
                    genre=request.POST.get("genre", "").strip()[:80])
        try:
            if pdf:
                book.pdf.save(f"{token_hex(18)}.pdf", pdf, save=False)
            if cover:
                book.cover.save(f"{token_hex(18)}.jpg", ContentFile(image_bytes(cover)), save=False)
            book.save()
        except Exception:
            for saved_file in (book.pdf, book.cover):
                if saved_file:
                    saved_file.delete(save=False)
            raise
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, "Գիրքն ավելացված է։")
    return redirect(reverse("home") + "?all=1")


@require_POST
@login_required
def print_progress(request, pk):
    book = owned_book(request, pk)
    try:
        position = number(request.POST.get("position"), 1, book.total_pages, "Էջը") if request.POST.get("position") else None
        minutes = number(request.POST.get("minutes") or 0, 0, 1440, "Րոպեները")
        update_progress(request.user, pk, position=position, status=request.POST.get("status"),
                        seconds=minutes * 60)
        messages.success(request, "Առաջընթացը պահպանված է։")
    except ValidationError as error:
        messages.error(request, error.messages[0])
    return redirect("home")


@login_required
def notes(request):
    queryset = Note.objects.filter(book__owner=request.user).select_related("book")
    query = request.GET.get("q", "").strip()[:200]
    kind, ordering = request.GET.get("kind", ""), request.GET.get("sort", "")
    if query:
        term = query.casefold()
        queryset = queryset.filter(Q(search_text__contains=term) | Q(book__search_text__contains=term))
    if kind in Note.Kind.values:
        queryset = queryset.filter(kind=kind)
    book_id = request.GET.get("book", "")
    if book_id.isdecimal() and len(book_id) < 18:
        queryset = queryset.filter(book_id=int(book_id))
    order = {"oldest": "created", "book": "book__title"}.get(ordering, "-created")
    pagination = Paginator(queryset.order_by(order, "pk"), 30).get_page(request.GET.get("list_page"))
    return page(request, "notes", notes=pagination.object_list, pagination=pagination)


@require_POST
@login_required
def save_note(request):
    choice = request.POST.get("book", "")
    book = owned_book(request, int(choice)) if choice.isdecimal() and len(choice) < 18 else None
    origin = request.POST.get("origin")
    target = reverse("reader", args=[book.pk]) + "?p=" + request.POST.get("page", "")[:8] if origin == "reader" and book else reverse("notes")
    try:
        kind = request.POST.get("kind", "")
        quote, body = request.POST.get("quote", "").strip()[:15000], request.POST.get("body", "").strip()[:10000]
        if not book or kind not in (Note.Kind.NOTE, Note.Kind.HIGHLIGHT, Note.Kind.MEMORY) or not (quote or body):
            raise ValidationError("Ընտրիր գիրքը և մուտքագրիր նշումը կամ ընդգծված հատվածը։")
        if kind == Note.Kind.HIGHLIGHT and not quote:
            raise ValidationError("Ընտրիր ընդգծվող տեքստը։")
        page_num = number(request.POST.get("page") or 1, 1, book.total_pages, "Էջը")
        Note.objects.create(book=book, page=page_num, kind=kind, quote=quote, body=body,
                            tags=request.POST.get("tags", "").strip()[:220])
        messages.success(request, "Նշումը պահպանված է։")
    except ValidationError as error:
        messages.error(request, error.messages[0])
    return redirect(target)


@require_POST
@login_required
def delete_note(request, pk):
    get_object_or_404(Note, pk=pk, book__owner=request.user).delete()
    messages.success(request, "Նշումը ջնջված է։")
    return redirect("notes")


@require_POST
@login_required
def ocr(request):
    try:
        if request.POST.get("example"):
            return JsonResponse({"text": EXAMPLE_QUOTE, "example": True})
        result = recognize(request.FILES.get("image"))
        if not result:
            raise ValidationError("Տեքստ չճանաչվեց։ Փորձիր ավելի պարզ լուսանկար կամ մուտքագրիր հատվածը։")
        return JsonResponse({"text": result})
    except ValidationError as error:
        return JsonResponse({"error": error.messages[0]}, status=422)


@login_required
def journey(request):
    own = owner_books(request.user)
    days = recent_days()
    rows = ReadingDay.objects.filter(book__owner=request.user, day__gte=days[0]).values("day").annotate(
        pages=Sum("pages"), seconds=Sum("seconds"))
    totals = {row["day"]: row for row in rows}
    daily = [{"label": day.strftime("%d.%m"), "pages": totals.get(day, {}).get("pages", 0),
              "minutes": totals.get(day, {}).get("seconds", 0) // 60} for day in days]
    return page(request, "journey", days=daily, today=daily[-1]["pages"],
                week=sum(day["pages"] for day in daily),
                minutes=sum(row["seconds"] for row in totals.values()) // 60,
                completed=own.filter(status=Book.Status.COMPLETE).count(),
                reading=own.filter(status=Book.Status.READING).order_by("-updated"))


@require_POST
@login_required
def preferences(request):
    user = request.user
    kind = request.POST.get("section")
    destination = {"goals": "journey", "columns": "discover"}.get(kind, "home")
    try:
        if kind == "goals":
            user.daily_goal = number(request.POST.get("daily"), 1, 10000, "Օրական նպատակը")
            user.weekly_goal = number(request.POST.get("weekly"), 1, 70000, "Շաբաթական նպատակը")
            fields = ["daily_goal", "weekly_goal"]
        elif kind == "columns":
            user.discover_columns = number(request.POST.get("columns"), 4, 8, "Սյուների քանակը")
            if user.discover_columns not in COLUMNS:
                raise ValidationError("Ընտրիր 4, 5, 6 կամ 8 սյուն։")
            fields = ["discover_columns"]
        elif kind in {"interests", "onboarding"}:
            user.interests = [genre for genre in GENRES if genre in request.POST.getlist("interests")]
            user.onboarding = False
            fields = ["interests", "onboarding"]
        else:
            raise ValidationError("Անհայտ կարգավորում։")
        user.save(update_fields=fields)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    return redirect(destination)


@require_POST
@login_required
def profile(request):
    user = request.user
    email = request.POST.get("email", "").strip().lower()
    upload = request.FILES.get("avatar")
    try:
        image = clean_image(upload) if upload else None
        if email != user.email:
            if account_taken(email, user):
                raise ValidationError("Էլ. փոստի հասցեն արդեն օգտագործվում է։")
            response = begin_email(request, email, "change")
        else:
            response = redirect("home")
        old_avatar = user.avatar.name
        fields = ["first_name", "last_name", "phone"]
        user.first_name = request.POST.get("first_name", "").strip()[:150]
        user.last_name = request.POST.get("last_name", "").strip()[:150]
        user.phone = request.POST.get("phone", "").strip()[:32]
        if image:
            image.thumbnail((320, 320))
            user.avatar.save(f"{token_hex(18)}.jpg", ContentFile(image_bytes(image)), save=False)
            fields.append("avatar")
        user.save(update_fields=fields)
        if upload and old_avatar:
            user.avatar.storage.delete(old_avatar)
        messages.success(request, "Պրոֆիլը պահպանված է։")
        return response
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return redirect("home")


def account_taken(email, user):
    return Account.objects.filter(email=email).exclude(pk=user.pk).exists()


@login_required
def avatar(request):
    if not request.user.avatar:
        raise Http404
    try:
        return FileResponse(request.user.avatar.open("rb"), content_type="image/jpeg")
    except FileNotFoundError as error:
        raise Http404 from error


@login_required
def cover_file(request, pk):
    book = owned_book(request, pk)
    if not book.cover:
        raise Http404
    try:
        return FileResponse(book.cover.open("rb"), content_type="image/jpeg")
    except FileNotFoundError as error:
        raise Http404 from error


def marked_segments(text, quotes):
    spans = []
    for quote in sorted(set(quotes), key=len, reverse=True):
        if not quote:
            continue
        # Textareas normalize line endings and PDF selections may wrap across lines.
        pattern = r"\s+".join(re.escape(word) for word in quote.split())
        if not pattern:
            continue
        for match in re.finditer(pattern, text):
            left, right = match.span()
            if not any(left < end and start < right for start, end in spans):
                spans.append((left, right))
    cursor = 0
    segments = []
    for left, right in sorted(spans):
        segments.extend([(text[cursor:left], False), (text[left:right], True)])
        cursor = right
    segments.append((text[cursor:], False))
    return segments


@login_required
def reader(request, pk):
    book = owned_book(request, pk)
    if book.format != Book.Format.PDF:
        return redirect("home")
    try:
        current = number(request.GET.get("p", book.position or 1), 1, book.total_pages, "Էջը")
    except ValidationError:
        current = book.position or 1
    if "p" in request.GET or not book.position:
        book = update_progress(request.user, pk, position=current)
    page_numbers = list(range(current, min(current + 1, book.total_pages) + 1))
    highlights = defaultdict(list)
    for note in Note.objects.filter(book=book, page__in=page_numbers, kind=Note.Kind.HIGHLIGHT):
        highlights[note.page].append(note.quote)
    documents = []
    with open_pdf(book) as pdf:
        outline = [(label, index) for _, label, index in pdf.get_toc() if 1 <= index <= book.total_pages]
        for page_num in page_numbers:
            pdf_page = pdf[page_num - 1]
            value = pdf_page.get_text(sort=True).strip()
            heading = ""
            if book.catalog_key and "\n" in value:
                heading, value = value.split("\n", 1)
            documents.append({"page": page_num, "heading": heading, "text": value,
                              "segments": marked_segments(value, highlights[page_num])})
    bookmarks = list(Note.objects.filter(book=book, kind=Note.Kind.BOOKMARK).order_by("page").values_list("page", flat=True))
    return page(request, "reader", book=book, current=current, documents=documents, outline=outline,
                bookmarks=bookmarks, all_pages=range(1, book.total_pages + 1), themes=THEMES, fonts=FONTS,
                previous=max(1, current - 1), following=min(book.total_pages, current + 1))


@login_required
def pdf_image(request, pk, page_number):
    book = owned_book(request, pk)
    if book.format != Book.Format.PDF or not 1 <= page_number <= book.total_pages:
        raise Http404
    limit = 110 if request.GET.get("size") == "thumb" else 1300
    with open_pdf(book) as pdf:
        pdf_page = pdf[page_number - 1]
        scale = min(2, limit / max(pdf_page.rect.width, pdf_page.rect.height))
        output = pdf_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("jpeg")
    response = HttpResponse(output, content_type="image/jpeg")
    response["Cache-Control"] = "private, max-age=300"
    return response


@login_required
def pdf_file(request, pk):
    from .services import ASSET_DIR
    book = owned_book(request, pk)
    if book.format != Book.Format.PDF:
        raise Http404
    return FileResponse(book.pdf.open("rb") if book.pdf else (ASSET_DIR / "sample.pdf").open("rb"),
                        content_type="application/pdf", as_attachment=True, filename=f"{book.title}.pdf")


@require_POST
@login_required
def reader_action(request, pk):
    book = owned_book(request, pk)
    if book.format != Book.Format.PDF:
        raise Http404
    action = request.POST.get("action")
    try:
        if action == "bookmark":
            position = number(request.POST.get("page"), 1, book.total_pages)
            with transaction.atomic():
                locked = Book.objects.select_for_update().get(pk=pk)
                note, created = Note.objects.get_or_create(book=locked, page=position, kind=Note.Kind.BOOKMARK)
                if not created:
                    note.delete()
            return JsonResponse({"bookmarked": created})
        if action == "time":
            seconds = number(request.POST.get("seconds"), 1, 30, "Վայրկյանները")
            update_progress(request.user, pk, seconds=seconds)
            return JsonResponse({"ok": True})
        if action == "preferences":
            theme, font = request.POST.get("theme"), request.POST.get("font")
            size = number(request.POST.get("size"), 14, 36, "Տառաչափը")
            if theme not in THEMES or font not in FONTS:
                raise ValidationError("Անվավեր ընթերցման կարգավորում։")
            request.user.theme, request.user.reader_font, request.user.font_size = theme, font, size
            request.user.save(update_fields=["theme", "reader_font", "font_size"])
            return JsonResponse({"ok": True})
        raise ValidationError("Անհայտ գործողություն։")
    except ValidationError as error:
        return JsonResponse({"error": error.messages[0]}, status=422)
