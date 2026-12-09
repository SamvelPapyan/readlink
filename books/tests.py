import io
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .auth_views import create_account
from .models import Book, Note, ReadingDay
from .services import ASSET_DIR


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class LocalFlows(TestCase):
    def setUp(self):
        self.files = TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        self.settings_context = self.settings(MEDIA_ROOT=self.files.name)
        self.settings_context.enable()
        self.addCleanup(self.settings_context.disable)
        self.owner = create_account("reader@example.test", onboarding=False)

    def test_email_confirmation_and_onboarding(self):
        response = self.client.post(reverse("signup"), {"email": "New@Example.test"})
        self.assertRedirects(response, reverse("verify"))
        code = re.search(r"\b\d{6}\b", mail.outbox[-1].body)[0]
        self.client.post(reverse("verify"), {"code": code})
        self.assertContains(self.client.get(reverse("home")), "Բարի գալուստ ReadLink")
        self.client.post(reverse("preferences"), {"section": "onboarding", "interests": ["Հոգեբանություն"]})
        self.assertNotContains(self.client.get(reverse("home")), "Բարի գալուստ ReadLink")
        response = self.client.post(reverse("profile"), {"email": "changed@example.test",
                                                         "first_name": "Անի", "phone": "555"})
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(reverse("verify")), "changed@example.test")
        code = re.search(r"\b\d{6}\b", mail.outbox[-1].body)[0]
        self.client.post(reverse("verify"), {"code": code})
        self.assertEqual(self.client.get(reverse("home")).wsgi_request.user.email, "changed@example.test")

    def test_print_book_progress_and_unicode_search(self):
        self.client.force_login(self.owner)
        uploaded = io.BytesIO()
        Image.new("RGB", (100, 100), "#ffefd8").save(uploaded, "PNG")
        self.client.post(reverse("add_book"), {
            "title": "Հայերեն գիրք", "author": "Հեղինակ", "genre": "Գեղարվեստական",
            "format": "print", "total": "120",
            "cover": SimpleUploadedFile("cover.png", uploaded.getvalue(), content_type="image/png"),
        })
        book = Book.objects.get(owner=self.owner)
        self.assertEqual(self.client.get(reverse("cover_file", args=[book.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("home"), {"q": "ՀԱՅԵՐԵՆ"}), book.title)
        for position in (40, 30, 45):
            self.client.post(reverse("print_progress", args=[book.pk]), {"position": position, "minutes": 2})
        book.refresh_from_db()
        self.assertEqual((book.position, book.furthest, book.status), (45, 45, Book.Status.READING))
        activity = ReadingDay.objects.get(book=book)
        self.assertEqual((activity.pages, activity.seconds), (45, 360))
        self.assertContains(self.client.get(reverse("journey")), "45")
        self.client.post(reverse("preferences"), {"section": "goals", "daily": 50, "weekly": 250})
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.weekly_goal, 250)

    def test_pdf_reader_and_annotations_are_private(self):
        self.client.force_login(self.owner)
        pdf = SimpleUploadedFile("sample.pdf", (ASSET_DIR / "sample.pdf").read_bytes(),
                                 content_type="application/pdf")
        self.client.post(reverse("add_book"), {"title": "A PDF", "format": "pdf", "pdf": pdf})
        book = Book.objects.get(owner=self.owner)
        reader = reverse("reader", args=[book.pk])
        action = reverse("reader_action", args=[book.pk])
        self.assertContains(self.client.get(reader, {"p": 3}), "Կարևոր հատվածներ")
        self.client.post(action, {"action": "preferences", "size": 24, "theme": "night", "font": "sans"})
        self.assertContains(self.client.get(reader), "theme-night font-sans")
        self.assertTrue(self.client.post(action, {"action": "bookmark", "page": 3}).json()["bookmarked"])
        self.client.post(reverse("save_note"), {"book": book.pk, "page": 3, "kind": "highlight",
                                               "quote": "Նշումը օգտակար է", "tags": "Գիտելիք"})
        self.assertContains(self.client.get(reader), "<mark>Նշումը օգտակար է</mark>")
        self.assertContains(self.client.get(reverse("notes"), {"q": "ԳԻՏԵԼԻՔ"}), "Նշումը օգտակար է")
        self.assertEqual(self.client.get(reverse("pdf_image", args=[book.pk, 3])).status_code, 200)
        self.client.force_login(create_account("another@example.test"))
        self.assertEqual(self.client.get(reader).status_code, 404)
        self.assertEqual(self.client.get(reverse("pdf_file", args=[book.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("api_books")).json()["books"], [])

    def test_scan_note_can_be_saved_and_removed(self):
        self.client.force_login(self.owner)
        book = Book.objects.create(owner=self.owner, title="Book", format="print", total_pages=100)
        photo = SimpleUploadedFile("page.png", b"test image", content_type="image/png")
        with patch("books.views.recognize", return_value="OCR note"):
            result = self.client.post(reverse("ocr"), {"image": photo}).json()
        self.client.post(reverse("save_note"), {"book": book.pk, "page": 10, "kind": "memory",
                                               "quote": result["text"], "tags": "focus"})
        note = Note.objects.get(book=book)
        self.assertContains(self.client.get(reverse("notes"), {"kind": "memory", "q": "focus"}), "OCR note")
        self.client.post(reverse("delete_note", args=[note.pk]))
        self.assertFalse(Note.objects.filter(pk=note.pk).exists())

    def test_csrf_and_reader_api(self):
        self.client = Client(enforce_csrf_checks=True)
        self.assertEqual(self.client.get(reverse("api_books")).status_code, 401)
        self.client.force_login(self.owner)
        self.client.get(reverse("home"))
        book = Book.objects.create(owner=self.owner, title="Book", format="print", total_pages=100)
        detail = reverse("api_book_detail", args=[book.pk])
        self.assertEqual(self.client.patch(detail, {"position": 40}, content_type="application/json").status_code, 403)
        token = self.client.cookies["csrftoken"].value
        result = self.client.patch(detail, {"position": 40}, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(result.json()["position"], 40)
