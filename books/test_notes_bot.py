from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase, TestCase
from django.utils import translation

from .auth_views import create_account
from .models import Book, Note
from .notes_bot import answer_notes, date_range, question_language


class NotesChatPeriods(SimpleTestCase):
    def test_hour_week_month_and_year(self):
        now = datetime(2026, 3, 31, 12, tzinfo=ZoneInfo("Asia/Yerevan"))
        expectations = {
            "վերջին 2 ժամվա նշումները": now - timedelta(hours=2),
            "վերջին երկու շաբաթվա նշումները": now - timedelta(weeks=2),
            "notes from the last month": now.replace(month=2, day=28),
            "заметки за последние 2 года": now.replace(year=2024),
        }
        for question, start in expectations.items():
            self.assertEqual(date_range(question, now), (start, now))
        self.assertEqual(date_range("previous month", now), (now.replace(month=2, day=1, hour=0),
                                                              now.replace(day=1, hour=0)))


class NotesChatLanguage(SimpleTestCase):
    def test_question_language_independent_of_ui(self):
        self.assertEqual(question_language("վերջին ամսվա նշումները", "en"), "hy")
        self.assertEqual(question_language("заметки за прошлую неделю", "hy"), "ru")
        self.assertEqual(question_language("hello, list notes", "ru"), "en")
        self.assertEqual(question_language('Find «Հայերեն գիրք»', "hy"), "en")
        self.assertEqual(question_language('Найди Thinking, Fast and Slow', "en"), "ru")
        self.assertEqual(question_language("2026?", "ru"), "ru")


class NotesChatReplies(TestCase):
    def test_replies_include_only_matching_owner_notes(self):
        now = datetime(2026, 3, 31, 12, tzinfo=ZoneInfo("Asia/Yerevan"))
        own = create_account("chat-reader@example.test")
        other = create_account("outside-reader@example.test")
        own_book = Book.objects.create(owner=own, title="My book", format="print", total_pages=5)
        private_book = Book.objects.create(owner=other, title="Private book", format="print", total_pages=5)
        newest = Note.objects.create(book=own_book, kind=Note.Kind.NOTE, body="A useful phrase")
        old = Note.objects.create(book=own_book, kind=Note.Kind.NOTE, body="Old phrase")
        private = Note.objects.create(book=private_book, kind=Note.Kind.NOTE, body="A private phrase")
        Note.objects.filter(pk__in=[newest.pk, private.pk]).update(created=now - timedelta(minutes=10))
        Note.objects.filter(pk=old.pk).update(created=now - timedelta(days=40))
        with translation.override("en"):
            recent = answer_notes(own.pk, "notes from the last hour", now=now)
            self.assertEqual([row["preview"] for row in recent["rows"]], ["A useful phrase"])
            self.assertIn(f"entry={newest.pk}", recent["rows"][0]["url"])
            self.assertTrue(recent["suggestions"])
            self.assertIn("2", answer_notes(own.pk, "total note count", now=now)["text"])
            self.assertEqual(answer_notes(own.pk, "find useful phrase", now=now)["rows"][0]["title"], "My book")
            self.assertEqual(answer_notes(own.pk, "notes by book", now=now)["rows"], [{"title": "My book", "detail": "Entries: 2"}])
            self.assertIn("Hello", answer_notes(own.pk, "hello", now=now)["text"])
