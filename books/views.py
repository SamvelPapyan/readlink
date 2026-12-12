import re
from collections import Counter, defaultdict
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

import pymupdf
from django.contrib import messages
from django.core import signing
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy

from config.bookstore_ads import bookstore_campaigns

from .auth_views import begin_email
from .catalog import CATALOG, EXAMPLE_QUOTE, GENRES, add_catalog
from .library_api import MAX_SEARCH_RESULTS, download_pdf, search_books
from .models import Account, Book, Note, ReadingDay
from .pdf_text import reflow_pdf_text
from .services import (clean_image, image_bytes, imported_pdf_pages, inspect_pdf, open_pdf, recognize,
                       recent_days, update_progress)

COLUMNS = (4, 5, 6, 8)
DISCOVER_PAGE_SIZES = (10, 20, 40)
DEFAULT_DISCOVER_SIZE = 20
LIBRARY_TOKEN = "readlink.external-library"
SUBJECTS = {
    "Ինքնազարգացում": "self-help", "Արտադրողականություն": "time management",
    "Հոգեբանություն": "psychology", "Հաղորդակցություն": "communication",
}
BOOK_SUBJECT_HINTS = {
    "Ինքնազարգացում": ("self-help", ("ինքնազարգացում", "սովորություն", "self-help", "self improvement", "habits")),
    "Արտադրողականություն": ("time management", ("արտադրողականություն", "ժամանակի կառավարում", "productivity", "time management", "focus")),
    "Հոգեբանություն": ("psychology", ("հոգեբանություն", "psychology", "cognition", "behavior", "thinking")),
    "Հաղորդակցություն": ("communication", ("հաղորդակցություն", "շփում", "communication", "public speaking", "negotiation")),
    "Պատմություն": ("history", ("պատմություն", "պատմական", "history", "historical", "biography", "կենսագրություն")),
    "Գեղարվեստական գրականություն": ("fiction", ("գեղարվեստական", "վեպ", "fiction", "novel", "romance")),
    "Ֆանտաստիկա": ("fantasy", ("ֆանտաստիկա", "fantasy", "magic", "դիցաբանություն")),
    "Գիտություն": ("science", ("գիտություն", "գիտական", "science", "physics", "chemistry", "biology")),
    "Բիզնես": ("business", ("բիզնես", "տնտեսագիտություն", "business", "economics", "entrepreneurship")),
}
THEMES = {"day": _lazy("Լուսավոր"), "night": _lazy("Մուգ"), "sepia": _lazy("Սեպիա")}
FONTS = {"serif": _lazy("Եզրագծերով"), "sans": _lazy("Առանց եզրագծերի")}
TOUR = [
    (_lazy("Անձնական գրադարան"), _lazy("Ավելացրու տպագիր կամ PDF գիրք և շարունակիր այն էջից, որտեղ կանգ ես առել։"), "books/tour/library.webp"),
    (_lazy("Բացահայտել գրքեր"), _lazy("Ընտրիր հետաքրքրություններդ՝ համապատասխան առաջարկները առաջինը տեսնելու համար։"), "books/tour/discover.webp"),
    (_lazy("Ընթերցիչ"), _lazy("Կարգավորիր ընթերցման տեսքը և անցիր անհրաժեշտ էջին։"), "books/tour/reader.webp"),
    (_lazy("Նշումներ և ընդգծումներ"), _lazy("Ընթերցելիս ընտրիր հատված և պահպանիր այն նշումներում։"), "books/tour/notes.webp"),
    (_lazy("Հիշողություն գրքից"), _lazy("Լուսանկարիր տպագիր էջը, խմբագրիր ճանաչված տեքստը և պահպանիր կարևոր միտքը։"), "books/tour/scan.webp"),
    (_lazy("Ընթերցանության առաջընթաց"), _lazy("Սահմանիր նպատակներ և հետևիր ընթերցած էջերին։"), "books/tour/progress.webp"),
    (_lazy("Պրոֆիլ և կարգավորումներ"), _lazy("Փոփոխիր պրոֆիլդ կամ կարգավորիր «Բացահայտել» բաժնի դասավորությունը։"), "books/tour/profile.webp"),
]


def number(value, low, high, label=_lazy("Թիվը")):
    try:
        parsed = int(str(value))
    except (ValueError, TypeError) as error:
        raise ValidationError(_('%(label)s մուտքագրիր թվով։') % {'label': label}) from error
    if not low <= parsed <= high:
        raise ValidationError(_('%(label)s պետք է լինի %(low)s–%(high)s միջակայքում։') % {'label': label, 'low': low, 'high': high})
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
                full=full, pagination=pagination, campaigns=bookstore_campaigns(request.LANGUAGE_CODE),
                tour=TOUR if request.user.onboarding else [])


def discover_page_size(value):
    return next((size for size in DISCOVER_PAGE_SIZES if str(size) == value), DEFAULT_DISCOVER_SIZE)


def recommendation_topics(user):
    interests = [label for label in SUBJECTS if label in user.interests]
    if interests:
        return interests, tuple(SUBJECTS[label] for label in interests)

    scores = Counter()
    recent_books = owner_books(user).order_by("-updated").values_list(
        "genre", "title", "description", "status", "furthest")[:24]
    for genre, title, description, status, furthest in recent_books:
        priority = 2 if furthest or status in (Book.Status.READING, Book.Status.COMPLETE) else 1
        text = f"{genre} {title} {description}".casefold()
        for label, (subject, cues) in BOOK_SUBJECT_HINTS.items():
            if genre.casefold() in {label.casefold(), subject}:
                scores[label] += 3 * priority
            elif any(re.search(rf"(?<!\w){re.escape(cue)}(?!\w)", text) for cue in cues):
                scores[label] += priority
    labels = [label for label, _ in scores.most_common(3)]
    return labels, tuple(BOOK_SUBJECT_HINTS[label][0] for label in labels)


@login_required
def discover(request):
    term = request.GET.get("q", "").strip()[:120]
    genre = request.GET.get("genre", "")
    if genre not in SUBJECTS:
        genre = ""
    kind = "pdf" if request.GET.get("format") == "pdf" else "print"
    per_page = discover_page_size(request.GET.get("per_page"))
    raw_page = request.GET.get("list_page", "1")
    requested_page = int(raw_page) if raw_page.isascii() and raw_page.isdecimal() and len(raw_page) <= 4 else 1
    page_number = min(max(1, requested_page), MAX_SEARCH_RESULTS // per_page)

    recommended = not term and not genre
    if recommended:
        interests, subjects = recommendation_topics(request.user)
    else:
        interests, subjects = [], (SUBJECTS[genre],) if genre else ()
    error = ""
    records = []
    pagination = None
    page_links = []
    try:
        results = search_books(term, subjects, kind, page_number, per_page)
        pagination = Paginator(range(results.total), per_page).get_page(page_number)
        if results.total and page_number != pagination.number:
            results = search_books(term, subjects, kind, pagination.number, per_page)
        records = results.books
        page_links = list(pagination.paginator.get_elided_page_range(
            pagination.number, on_each_side=1, on_ends=1))
    except ValidationError as exc:
        error = exc.messages[0]

    query = QueryDict(mutable=True)
    query.update({"q": term, "genre": genre, "format": kind, "per_page": per_page})
    catalog = []
    for record in records:
        record = {**record, "genre": genre}
        catalog.append({**record, "token": signing.dumps(record, salt=LIBRARY_TOKEN)})
    owned = dict(owner_books(request.user).filter(external_id__in=[record["id"] for record in catalog])
                 .values_list("external_id", "pk"))
    for record in catalog:
        record["owned_pk"] = owned.get(record["id"])
    return page(request, "discover", catalog=catalog, library_error=error, selected_format=kind,
                discover_query=query, per_page=per_page, page_sizes=DISCOVER_PAGE_SIZES,
                pagination=pagination, page_links=page_links, recommended=recommended,
                recommendation_interests=[_(label) for label in interests])


def store_book(book, pdf=None, cover=None):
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
    return book


def import_library_book(user, token, total):
    try:
        record = signing.loads(token, salt=LIBRARY_TOKEN, max_age=3600)
    except signing.BadSignature as error:
        raise ValidationError(_("Որոնման արդյունքի ժամկետն անցել է։ Կրկին որոնիր գիրքը։")) from error

    books = owner_books(user)
    book = books.filter(external_id=record["id"]).first()
    if book:
        return book
    digital = record["format"] == Book.Format.PDF
    with TemporaryDirectory() as directory, (Path(directory) / "archive.pdf").open("w+b") as temporary:
        pdf = download_pdf(record["id"].removeprefix("ia:"), temporary) if digital else None
        pages = imported_pdf_pages(temporary.name) if digital else number(total or record["total"], 1, 100000, _("Էջերի քանակը"))
        with transaction.atomic():
            Account.objects.select_for_update().get(pk=user.pk)
            existing = books.filter(external_id=record["id"]).first()
            if existing:
                return existing
            return store_book(Book(
                owner=user, title=record["title"], author=record["author"],
                genre=record["genre"], format=record["format"], total_pages=pages,
                external_id=record["id"], external_cover=record["cover"],
            ), pdf=pdf)


@require_POST
@login_required
def add_book(request):
    if token := request.POST.get("external_book"):
        try:
            book = import_library_book(request.user, token, request.POST.get("total"))
        except ValidationError as error:
            messages.error(request, error.messages[0])
            params = urlencode({"q": request.POST.get("q", "")[:120],
                                "format": request.POST.get("format", "")[:8],
                                "genre": request.POST.get("genre", "")[:80],
                                "list_page": request.POST.get("list_page", "")[:4],
                                "per_page": discover_page_size(request.POST.get("per_page"))})
            return redirect(f'{reverse("discover")}?{params}')
        if book.format == Book.Format.PDF and request.POST.get("pdf_action") == "download":
            transfer = request.POST.get("transfer", "")
            query = {"transfer": transfer} if re.fullmatch(r"[a-f0-9]{32}", transfer) else None
            return redirect(reverse("pdf_file", args=[book.pk], query=query))
        messages.success(request, _("Գիրքն ավելացված է։"))
        if book.format == Book.Format.PDF:
            return redirect("reader", pk=book.pk)
        return redirect(reverse("home", query={"all": 1}))
    key = request.POST.get("catalog")
    if key:
        if key not in CATALOG:
            raise Http404
        add_catalog(request.user, key)
        messages.success(request, _("Գիրքը գրադարանում է։"))
        return redirect("discover")
    title = request.POST.get("title", "").strip()[:220]
    kind = request.POST.get("format")
    try:
        if not title or kind not in Book.Format.values:
            raise ValidationError(_("Մուտքագրիր գրքի վերնագիրը և ձևաչափը։"))
        pdf = request.FILES.get("pdf") if kind == Book.Format.PDF else None
        total = inspect_pdf(pdf) if kind == Book.Format.PDF else number(
            request.POST.get("total"), 1, 100000, _("Էջերի քանակը"))
        cover_upload = request.FILES.get("cover")
        cover = clean_image(cover_upload) if cover_upload else None
        if cover:
            cover.thumbnail((640, 900))
        entered_genre = request.POST.get("genre", "").strip()[:80]
        genre = next((label for label in GENRES if _(label) == entered_genre), entered_genre)
        book = Book(owner=request.user, title=title, format=kind, total_pages=total,
                    author=request.POST.get("author", "").strip()[:180],
                    genre=genre)
        store_book(book, pdf=pdf, cover=cover)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, _("Գիրքն ավելացված է։"))
    return redirect(reverse("home", query={"all": 1}))


@require_POST
@login_required
def delete_book(request, pk):
    owned_book(request, pk).delete()
    messages.success(request, _("Գիրքը հեռացվեց գրադարանից։"))
    origin = request.POST.get("origin")
    if origin == "discover":
        filters = ("q", "genre", "format", "per_page", "list_page")
        destination = "discover"
    else:
        filters = ("all", "q", "status", "genre", "sort", "list_page")
        destination = "home"
    query = {key: request.GET[key] for key in filters if key in request.GET}
    return redirect(reverse(destination, query=query))


@require_POST
@login_required
def print_progress(request, pk):
    book = owned_book(request, pk)
    try:
        position = number(request.POST.get("position"), 1, book.total_pages, _("Էջը")) if request.POST.get("position") else None
        minutes = number(request.POST.get("minutes") or 0, 0, 1440, _("Րոպեները"))
        update_progress(request.user, pk, position=position, status=request.POST.get("status"),
                        seconds=minutes * 60)
        messages.success(request, _("Առաջընթացը պահպանված է։"))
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
    entry = request.GET.get("entry", "")
    if entry.isascii() and entry.isdecimal() and len(entry) < 18:
        queryset = queryset.filter(pk=int(entry))
    order = {"oldest": "created", "book": "book__title"}.get(ordering, "-created")
    pagination = Paginator(queryset.order_by(order, "pk"), 30).get_page(request.GET.get("list_page"))
    return page(request, "notes", notes=pagination.object_list, pagination=pagination)


@require_safe
@login_required
def note_dialog(request, pk):
    note = get_object_or_404(Note.objects.select_related("book"), pk=pk, book__owner=request.user)
    response = render(request, "books/note_dialog.html", {"note": note})
    response["Cache-Control"] = "private, no-store"
    return response


@require_POST
@login_required
def save_note(request):
    choice = request.POST.get("book", "")
    book = owned_book(request, int(choice)) if choice.isdecimal() and len(choice) < 18 else None
    origin = request.POST.get("origin")
    target = reverse("reader", args=[book.pk]) if origin == "reader" and book else reverse("notes")
    try:
        kind = request.POST.get("kind", "")
        quote, body = request.POST.get("quote", "").replace("\r\n", "\n").strip()[:15000], request.POST.get("body", "").strip()[:10000]
        if not book or kind not in (Note.Kind.NOTE, Note.Kind.HIGHLIGHT, Note.Kind.MEMORY) or not (quote or body):
            raise ValidationError(_("Ընտրիր գիրքը և մուտքագրիր նշումը կամ ընդգծված հատվածը։"))
        if kind == Note.Kind.HIGHLIGHT and not quote:
            raise ValidationError(_("Ընտրիր ընդգծվող տեքստը։"))
        page_num = number(request.POST.get("page") or 1, 1, book.total_pages, _("Էջը"))
        raw_start = request.POST.get("quote_start", "")
        offset = None
        if quote and book.format == Book.Format.PDF and raw_start.isascii() and raw_start.isdecimal() and len(raw_start) <= 8:
            with open_pdf(book) as pdf:
                _page_label, content = reader_text(book, pdf[page_num - 1])
            start = int(raw_start)
            if content.text[start:start + len(quote)] == quote:
                offset = content.offsets[start]
        note = Note.objects.create(book=book, page=page_num, kind=kind, quote=quote, quote_start=offset, body=body,
                                   tags=request.POST.get("tags", "").strip()[:220])
        if origin == "reader":
            target += "?" + urlencode({"p": page_num, "note": note.pk})
        messages.success(request, _("Նշումը պահպանված է։"))
    except ValidationError as error:
        messages.error(request, error.messages[0])
    return redirect(target)


@require_POST
@login_required
def delete_note(request, pk):
    get_object_or_404(Note, pk=pk, book__owner=request.user).delete()
    messages.success(request, _("Նշումը ջնջված է։"))
    if request.POST.get("origin") == "home":
        filters = {key: request.GET[key] for key in ("all", "q", "status", "genre", "sort", "list_page") if key in request.GET}
        return redirect(reverse("home", query=filters))
    filters = {key: request.GET[key] for key in ("q", "book", "kind", "sort", "list_page") if key in request.GET}
    return redirect(reverse("notes", query=filters))


@require_POST
@login_required
def ocr(request):
    try:
        if request.POST.get("example"):
            return JsonResponse({"text": EXAMPLE_QUOTE, "example": True})
        result = recognize(request.FILES.get("image"), request.POST.get("language", "mixed"))
        if not result:
            raise ValidationError(_("Տեքստ չճանաչվեց։ Փորձիր ավելի պարզ լուսանկար կամ մուտքագրիր հատվածը։"))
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
    return page(request, "journey", days=daily[::-1], today=daily[-1]["pages"],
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
            user.daily_goal = number(request.POST.get("daily"), 1, 10000, _("Օրական նպատակը"))
            user.weekly_goal = number(request.POST.get("weekly"), 1, 70000, _("Շաբաթական նպատակը"))
            fields = ["daily_goal", "weekly_goal"]
        elif kind == "columns":
            user.discover_columns = number(request.POST.get("columns"), 4, 8, _("Սյուների քանակը"))
            if user.discover_columns not in COLUMNS:
                raise ValidationError(_("Ընտրիր 4, 5, 6 կամ 8 սյուն։"))
            fields = ["discover_columns"]
        elif kind in {"interests", "onboarding"}:
            user.interests = [genre for genre in GENRES if genre in request.POST.getlist("interests")]
            user.onboarding = False
            fields = ["interests", "onboarding"]
        else:
            raise ValidationError(_("Անհայտ կարգավորում։"))
        user.save(update_fields=fields)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    if kind == "interests" and request.POST.get("discover") == "1":
        params = urlencode({"format": "pdf" if request.POST.get("format") == "pdf" else "print",
                            "per_page": discover_page_size(request.POST.get("per_page"))})
        return redirect(f'{reverse("discover")}?{params}')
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
                raise ValidationError(_("Էլ. փոստի հասցեն արդեն օգտագործվում է։"))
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
        messages.success(request, _("Պրոֆիլը պահպանված է։"))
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


def reader_text(book, pdf_page):
    text = pdf_page.get_text(sort=True).strip()
    heading = ""
    if book.catalog_key and not book.pdf and "\n" in text:
        heading, text = text.split("\n", 1)
    return heading, reflow_pdf_text(text)


def marked_segments(page_text, notes, focused_id=None):
    text = page_text.text
    spans = []
    for note in notes:
        quote = note.quote.strip()
        if not quote:
            continue
        start = note.quote_start
        rendered = page_text.rendered_offset(start) if start is not None else None
        if start is not None and page_text.source[start:start + len(quote)] == quote:
            # Existing notes may include the original PDF line breaks and hyphens.
            matches = [(rendered, page_text.rendered_offset(start + len(quote)))]
        elif rendered is not None and text[rendered:rendered + len(quote)] == quote:
            matches = [(rendered, rendered + len(quote))]
        else:
            normalized_quote = reflow_pdf_text(quote).text
            pattern = r"\s+".join(re.escape(word) for word in normalized_quote.split())
            matches = [match.span() for match in re.finditer(pattern, text)] if pattern else []
        for index, (left, right) in enumerate(matches):
            if left == right:
                continue
            focus = note.pk == focused_id and index == 0
            spans.append((left, right, focus))

    merged = []
    for left, right, focus in sorted(spans):
        if merged and left < merged[-1][1]:
            previous, end, was_focused = merged[-1]
            merged[-1] = (previous, max(end, right), was_focused or focus)
        else:
            merged.append((left, right, focus))

    cursor = 0
    segments = []
    for left, right, focus in merged:
        segments.extend([(text[cursor:left], False, False), (text[left:right], True, focus)])
        cursor = right
    segments.append((text[cursor:], False, False))
    return segments


@login_required
def reader(request, pk):
    book = owned_book(request, pk)
    if book.format != Book.Format.PDF:
        return redirect("home")
    try:
        current = number(request.GET.get("p", book.position or 1), 1, book.total_pages, _("Էջը"))
    except ValidationError:
        current = book.position or 1
    if "p" in request.GET or not book.position:
        book = update_progress(request.user, pk, position=current)
    page_numbers = list(range(current, min(current + 1, book.total_pages) + 1))
    highlights = defaultdict(list)
    for note in Note.objects.filter(book=book, page__in=page_numbers).exclude(quote="").exclude(kind=Note.Kind.BOOKMARK):
        highlights[note.page].append(note)
    raw_focus = request.GET.get("note", "")
    focused_id = int(raw_focus) if raw_focus.isdecimal() and len(raw_focus) < 18 else None
    documents = []
    with open_pdf(book) as pdf:
        outline = [(label, index) for _, label, index in pdf.get_toc() if 1 <= index <= book.total_pages]
        for page_num in page_numbers:
            heading, content = reader_text(book, pdf[page_num - 1])
            documents.append({"page": page_num, "heading": heading, "text": content.text,
                              "segments": marked_segments(content, highlights[page_num], focused_id)})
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
    response = FileResponse(book.pdf.open("rb") if book.pdf else (ASSET_DIR / "sample.pdf").open("rb"),
                        content_type="application/pdf", as_attachment=True, filename=f"{book.title}.pdf")
    transfer = request.GET.get("transfer", "")
    if re.fullmatch(r"[a-f0-9]{32}", transfer):
        response.set_cookie(f"readlink_pdf_{transfer}", "1", max_age=90, samesite="Lax")
    return response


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
            seconds = number(request.POST.get("seconds"), 1, 30, _("Վայրկյանները"))
            update_progress(request.user, pk, seconds=seconds)
            return JsonResponse({"ok": True})
        if action == "preferences":
            theme, font = request.POST.get("theme"), request.POST.get("font")
            size = number(request.POST.get("size"), 14, 36, _("Տառաչափը"))
            if theme not in THEMES or font not in FONTS:
                raise ValidationError(_("Անվավեր ընթերցման կարգավորում։"))
            request.user.theme, request.user.reader_font, request.user.font_size = theme, font, size
            request.user.save(update_fields=["theme", "reader_font", "font_size"])
            return JsonResponse({"ok": True})
        raise ValidationError(_("Անհայտ գործողություն։"))
    except ValidationError as error:
        return JsonResponse({"error": error.messages[0]}, status=422)
