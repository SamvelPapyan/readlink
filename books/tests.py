import io
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .auth_views import create_account
from .library_api import BookResults
from .models import Account, Book, EmailChallenge, Note, ReadingDay
from .pdf_text import reflow_pdf_text
from .services import ASSET_DIR, read_ocr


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
        self.assertContains(self.client.get(reverse("verify")), f'href="{reverse("signup")}"')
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

    def test_login_verification_links_back_and_signs_in_existing_account(self):
        response = self.client.post(reverse("login"), {"email": "Reader@Example.test"})
        self.assertRedirects(response, reverse("verify"))
        self.assertContains(self.client.get(reverse("verify")), f'href="{reverse("login")}"')
        code = re.search(r"\b\d{6}\b", mail.outbox[-1].body)[0]
        self.assertRedirects(self.client.post(reverse("verify"), {"code": code}), reverse("home"))
        self.assertEqual(self.client.get(reverse("home")).wsgi_request.user.pk, self.owner.pk)

    def test_unknown_email_shows_login_toast_without_sending_code(self):
        email = "missing@example.test"
        response = self.client.post(reverse("login"), {"email": email})
        self.assertContains(response, 'data-toast-stack')
        self.assertContains(response, "Այս էլ. փոստի հասցեով հաշիվ չի գտնվել։")
        self.assertFalse(EmailChallenge.objects.filter(email=email).exists())
        self.assertFalse(mail.outbox)

    def test_login_code_cannot_recreate_a_deleted_account(self):
        email = self.owner.email
        self.assertRedirects(self.client.post(reverse("login"), {"email": email}), reverse("verify"))
        code = re.search(r"\b\d{6}\b", mail.outbox[-1].body)[0]
        self.owner.delete()
        response = self.client.post(reverse("verify"), {"code": code}, follow=True)
        self.assertRedirects(response, reverse("login"))
        self.assertContains(response, "Այս էլ. փոստի հասցեով հաշիվ չի գտնվել։")
        self.assertFalse(Account.objects.filter(email=email).exists())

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

    def test_remove_book_is_private_and_clears_the_pdf_reference(self):
        book = Book.objects.create(
            owner=self.owner, title="Saved PDF", format=Book.Format.PDF, total_pages=5,
            pdf=SimpleUploadedFile("saved.pdf", (ASSET_DIR / "sample.pdf").read_bytes()),
        )
        private_path = book.pdf.name
        note = Note.objects.create(book=book, kind=Note.Kind.NOTE, body="Saved thought")
        activity = ReadingDay.objects.create(book=book, day="2026-12-12", pages=1)
        url = reverse("delete_book", args=[book.pk])
        self.client.force_login(create_account("remove-other@example.test"))
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertContains(self.client.get(reverse("home")), "data-delete-book")

        response = self.client.post(url + "?format=pdf&q=history", {"origin": "discover"})
        self.assertRedirects(response, "/discover/?q=history&format=pdf", fetch_redirect_response=False)
        self.assertFalse(Book.objects.filter(pk=book.pk).exists())
        self.assertFalse(Note.objects.filter(pk=note.pk).exists())
        self.assertFalse(ReadingDay.objects.filter(pk=activity.pk).exists())
        self.assertTrue(book.pdf.storage.exists(private_path))
        self.assertEqual(self.client.get(reverse("pdf_file", args=[book.pk])).status_code, 404)

    def test_home_note_dialog_and_private_note_fragment(self):
        book = Book.objects.create(owner=self.owner, title="Book", format="print", total_pages=20)
        note = Note.objects.create(book=book, kind=Note.Kind.NOTE, body="A saved thought")
        self.client.force_login(self.owner)
        home = self.client.get(reverse("home"))
        self.assertContains(home, f'data-open="note-{note.pk}"')
        self.assertContains(home, f'id="note-{note.pk}"')
        endpoint = reverse("note_dialog", args=[note.pk])
        self.assertContains(self.client.get(endpoint), "A saved thought")
        self.client.force_login(create_account("dialog-other@example.test"))
        self.assertEqual(self.client.get(endpoint).status_code, 404)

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

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="")
    def test_missing_smtp_does_not_create_verification_challenge(self):
        self.assertContains(self.client.post(reverse("signup"), {"email": "mail@example.test"}),
                            "Էլ. փոստով ուղարկումն այս պահին հասանելի չէ։")
        self.assertFalse(EmailChallenge.objects.filter(email="mail@example.test").exists())

    def test_pdf_note_highlights_only_the_selected_occurrence(self):
        import pymupdf
        self.client.force_login(self.owner)
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40, 40), "Same quote. Same quote.")
            upload = SimpleUploadedFile("repeat.pdf", pdf.tobytes(), content_type="application/pdf")
        self.client.post(reverse("add_book"), {"title": "Repeated quote", "format": "pdf", "pdf": upload})
        book = Book.objects.get(owner=self.owner)
        url = reverse("reader", args=[book.pk])
        response = self.client.post(reverse("save_note"), {
            "origin": "reader", "book": book.pk, "page": 1, "kind": "note",
            "quote": "Same quote.", "quote_start": 12, "body": "Second occurrence",
        }, follow=True)
        note = Note.objects.get(book=book)
        self.assertEqual(note.quote_start, 12)
        self.assertContains(response, 'Same quote. <mark id="focused-note" class="note-focus">Same quote.</mark>')
        self.assertContains(self.client.get(url), "Same quote. <mark>Same quote.</mark>")
        self.assertContains(self.client.get(reverse("notes")), f'{url}?p=1&amp;note={note.pk}')

    def test_pdf_wraps_reflow_for_reader_and_speech_and_keep_highlights(self):
        import pymupdf

        self.client.force_login(self.owner)
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            for y, line in (
                (40, "First inter-"),
                (53, "national line continues."),
                (96, "Second paragraph."),
                (109, "Another ordinary line."),
            ):
                page.insert_text((40, y), line)
            source = page.get_text(sort=True).strip()
            upload = SimpleUploadedFile("wraps.pdf", pdf.tobytes(), content_type="application/pdf")
        self.client.post(reverse("add_book"), {"title": "Wraps", "format": "pdf", "pdf": upload})
        book = Book.objects.get(owner=self.owner)
        old = Note.objects.create(
            book=book, page=1, kind=Note.Kind.HIGHLIGHT, quote="inter-\nnational",
            quote_start=source.index("inter-"),
        )
        reader = reverse("reader", args=[book.pk])
        self.assertContains(self.client.get(reader, {"note": old.pk}), '<mark id="focused-note" class="note-focus">international</mark>')
        expected = "First international line continues.\n\nSecond paragraph. Another ordinary line."
        speech = self.client.post(reverse("reader_speech", args=[book.pk]), {"mode": "ocr", "page": 1})
        self.assertEqual(speech.json()["text"], expected)
        self.client.post(reverse("save_note"), {
            "origin": "reader", "book": book.pk, "page": 1, "kind": "highlight",
            "quote": "Another ordinary line.", "quote_start": expected.index("Another"),
        })
        self.assertEqual(Note.objects.exclude(pk=old.pk).get(book=book).quote_start, source.index("Another"))
        self.assertContains(self.client.get(reader), "<mark>Another ordinary line.</mark>")

    def test_external_catalog_import_is_idempotent_and_signed(self):
        from django.core import signing
        from .views import LIBRARY_TOKEN

        self.client.force_login(self.owner)
        work = {"id": "ol:OL3W", "title": "Open Library example", "author": "Writer",
                "genre": "", "format": "print", "total": 175,
                "cover": "https://covers.openlibrary.org/b/id/1-M.jpg",
                "url": "https://openlibrary.org/works/OL3W", "source": "Open Library"}
        with patch("books.views.search_books", return_value=BookResults([work], 1)):
            self.assertContains(self.client.get(reverse("discover")), work["title"])

        destination = reverse("add_book")
        token = signing.dumps(work, salt=LIBRARY_TOKEN)
        self.client.post(destination, {"external_book": token + "invalid"})
        self.assertFalse(Book.objects.filter(owner=self.owner).exists())
        for _ in range(2):
            self.client.post(destination, {"external_book": token, "total": 175})
        book = Book.objects.get(owner=self.owner)
        self.assertEqual((book.external_id, book.total_pages, book.external_cover), (work["id"], 175, work["cover"]))

    def test_external_pdf_is_saved_and_opens_in_reader(self):
        from django.core import signing
        from django.core.files import File
        from .views import LIBRARY_TOKEN

        self.client.force_login(self.owner)
        record = {"id": "ia:test-public-pdf", "format": "pdf", "title": "Archived book",
                  "author": "Author", "genre": "", "cover": "", "total": None}

        def archived_pdf(identifier, temporary):
            self.assertEqual(identifier, "test-public-pdf")
            temporary.write((ASSET_DIR / "sample.pdf").read_bytes())
            temporary.seek(0)
            return File(temporary, name="public.pdf")

        with patch("books.views.download_pdf", side_effect=archived_pdf):
            response = self.client.post(reverse("add_book"), {
                "external_book": signing.dumps(record, salt=LIBRARY_TOKEN),
            }, follow=True)
        book = Book.objects.get(owner=self.owner, external_id=record["id"])
        self.assertTrue(book.pdf)
        self.assertEqual(book.total_pages, 8)
        self.assertContains(response, "Archived book")
        self.assertNotContains(response, "Ընթերցման օրինակ")
        attachment = self.client.post(reverse("add_book"), {
            "external_book": signing.dumps(record, salt=LIBRARY_TOKEN),
            "pdf_action": "download",
        }, follow=True)
        self.assertTrue(b"".join(attachment.streaming_content).startswith(b"%PDF-"))
        self.assertEqual(attachment["Content-Type"], "application/pdf")
        self.assertIn("attachment", attachment["Content-Disposition"])


    def test_discover_personalizes_browsing_but_searches_external_catalog_explicitly(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("preferences"), {"section": "interests", "interests": ["Հոգեբանություն"],
                                                   "discover": 1, "format": "pdf", "per_page": 10})
        with patch("books.views.search_books", return_value=BookResults([], 0)) as search:
            result = self.client.get(reverse("discover"), {"format": "pdf", "per_page": 10})
            self.assertContains(result, "Առաջարկներ քեզ համար")
            search.assert_called_once_with("", ("psychology",), "pdf", 1, 10)
        with patch("books.views.search_books", return_value=BookResults([], 0)) as search:
            self.client.get(reverse("discover"), {"q": "Armenian history", "list_page": 3, "per_page": 40})
            search.assert_called_once_with("Armenian history", (), "print", 3, 40)

    def test_discover_has_two_paginators_and_clamps_out_of_range_pages(self):
        self.client.force_login(self.owner)
        with patch("books.views.search_books", return_value=BookResults([], 25)) as search:
            result = self.client.get(reverse("discover"), {"q": "Austen", "per_page": 10, "list_page": 9})
            self.assertEqual([call.args for call in search.call_args_list],
                             [("Austen", (), "print", 9, 10), ("Austen", (), "print", 3, 10)])
            self.assertContains(result, 'aria-current="page">3</span>', count=2)
            self.assertContains(result, 'name="per_page" aria-label="Գրքերի քանակը մեկ էջում"', count=2)
            self.assertContains(result, "q=Austen&amp;genre=&amp;format=print&amp;per_page=10&amp;list_page=2")


    def test_recommendations_use_book_content_when_no_preferences_are_saved(self):
        self.client.force_login(self.owner)
        Book.objects.create(owner=self.owner, title="A field guide", description="An introduction to biology",
                            format=Book.Format.PRINT, status=Book.Status.READING, total_pages=80)
        with patch("books.views.search_books", return_value=BookResults([], 0)) as search:
            self.assertContains(self.client.get(reverse("discover")), "Գիտություն")
            search.assert_called_once_with("", ("science",), "print", 1, 20)

    def test_public_pdf_above_previous_size_limit_is_available(self):
        from .library_api import public_pdf

        metadata = {"metadata": {}, "files": [
            {"name": "restricted.pdf", "format": "Text PDF", "size": "1000", "private": True},
            {"name": "complete.pdf", "format": "Text PDF", "size": str(80 * 1024 * 1024)},
        ]}
        with patch("books.library_api.api_json", return_value=metadata):
            self.assertEqual(public_pdf("public-book"), "https://archive.org/download/public-book/complete.pdf")


class PdfTextReflowTests(SimpleTestCase):
    def test_soft_wraps_and_structural_breaks(self):
        source = (
            "Բառերի   միա֊\nվորում է։\r\nԵրկրորդ տողը։"
            "\r\n\r\nՊարբերություն։\u2028Նոր տող։\n• Ցուցակի կետ։"
            "\n  Նոր պարբերություն։ Չվերա-\n    դարձնել։ Վերջ-"
        )
        expected = (
            "Բառերի միավորում է։ Երկրորդ տողը։"
            "\n\nՊարբերություն։\nՆոր տող։\n• Ցուցակի կետ։"
            "\n\nՆոր պարբերություն։ Չվերադարձնել։ Վերջ-"
        )
        result = reflow_pdf_text(source)
        self.assertEqual(result.text, expected)
        self.assertEqual(result.rendered_offset(source.index("վորում")), expected.index("վորում"))
        self.assertEqual(reflow_pdf_text("State-of-the-art. Word-\n\nNew paragraph.").text,
                         "State-of-the-art. Word-\n\nNew paragraph.")

    def test_ocr_preserves_paragraphs_for_speech(self):
        result = {
            "text": ["Inter-", "national", "Paragraph."],
            "block_num": [1, 1, 1],
            "par_num": [1, 1, 2],
            "line_num": [1, 2, 1],
            "conf": [99, 99, 99],
        }
        with patch("books.services.pytesseract.image_to_data", return_value=result):
            plain, _, _ = read_ocr(None, "eng", mode=3, timeout=1)
            speech, _, _ = read_ocr(None, "eng", mode=3, timeout=1, preserve_paragraphs=True)
        self.assertEqual(plain, "Inter-\nnational\nParagraph.")
        self.assertEqual(reflow_pdf_text(speech).text, "International\n\nParagraph.")
