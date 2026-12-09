import json

from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods, require_GET

from .models import Book, Note
from .services import update_progress
from .views import number


def book_data(book):
    return {key: getattr(book, key) for key in (
        "id", "title", "author", "genre", "format", "status", "total_pages", "position", "percent",
    )}


def unauthorized():
    return JsonResponse({"error": "Authentication required"}, status=401)


@require_GET
def books(request):
    if not request.user.is_authenticated:
        return unauthorized()
    try:
        after = number(request.GET.get("after", 0), 0, 2**63 - 1)
    except ValidationError:
        return JsonResponse({"error": "Invalid cursor"}, status=400)
    batch = list(Book.objects.filter(owner=request.user, pk__gt=after).order_by("pk")[:51])
    return JsonResponse({"books": [book_data(book) for book in batch[:50]],
                         "next": batch[49].pk if len(batch) > 50 else None})


@require_http_methods(["GET", "PATCH"])
def book_detail(request, pk):
    if not request.user.is_authenticated:
        return unauthorized()
    book = get_object_or_404(Book, pk=pk, owner=request.user)
    if request.method == "PATCH":
        try:
            body = json.loads(request.body)
            if not isinstance(body, dict) or not {"position", "status"} & body.keys():
                raise ValueError
            position = number(body["position"], 1, book.total_pages) if "position" in body else None
            status = body.get("status")
            if "status" in body and status not in Book.Status.values:
                raise ValueError
            book = update_progress(request.user, pk, position=position, status=status)
        except (ValueError, ValidationError):
            return JsonResponse({"error": "Invalid position or status"}, status=422)
    return JsonResponse(book_data(book))


@require_GET
def notes(request):
    if not request.user.is_authenticated:
        return unauthorized()
    try:
        after = number(request.GET.get("after", 0), 0, 2**63 - 1)
    except ValidationError:
        return JsonResponse({"error": "Invalid cursor"}, status=400)
    batch = list(Note.objects.filter(book__owner=request.user, pk__gt=after).order_by("pk").values(
        "id", "book_id", "page", "kind", "quote", "body", "tags", "created")[:51])
    return JsonResponse({"notes": batch[:50], "next": batch[49]["id"] if len(batch) > 50 else None})
