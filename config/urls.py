from django.http import JsonResponse
from django.urls import path
from django.views.i18n import set_language

from books import api, auth_views, company_views, notes_chat, speech, views

urlpatterns = [
    path("language/", set_language, name="set_language"),
    path("", views.home, name="home"),
    path("health/", lambda request: JsonResponse({"status": "ok"})),
    path("about/", company_views.about, name="about"),
    path("contact/", company_views.contact, name="contact"),
    path("login/", auth_views.auth_screen, name="login"),
    path("signup/", auth_views.auth_screen, {"mode": "signup"}, name="signup"),
    path("verify/", auth_views.verify, name="verify"),
    path("logout/", auth_views.signout, name="logout"),
    path("demo/", auth_views.demo, name="demo"),
    path("auth/google/", auth_views.google_start, name="google"),
    path("auth/google/callback/", auth_views.google_callback, name="google_callback"),
    path("discover/", views.discover, name="discover"),
    path("notes/", views.notes, name="notes"),
    path("notes/chat/", notes_chat.notes_chat, name="notes_chat"),
    path("notes/new/", views.save_note, name="save_note"),
    path("notes/<int:pk>/dialog/", views.note_dialog, name="note_dialog"),
    path("notes/<int:pk>/delete/", views.delete_note, name="delete_note"),
    path("journey/", views.journey, name="journey"),
    path("ocr/", views.ocr, name="ocr"),
    path("preferences/", views.preferences, name="preferences"),
    path("profile/", views.profile, name="profile"),
    path("avatar/", views.avatar, name="avatar"),
    path("books/<int:pk>/cover/", views.cover_file, name="cover_file"),
    path("books/new/", views.add_book, name="add_book"),
    path("books/<int:pk>/delete/", views.delete_book, name="delete_book"),
    path("books/<int:pk>/progress/", views.print_progress, name="print_progress"),
    path("reader/<int:pk>/", views.reader, name="reader"),
    path("reader/<int:pk>/action/", views.reader_action, name="reader_action"),
    path("reader/<int:pk>/speech/", speech.reader_speech, name="reader_speech"),
    path("reader/<int:pk>/page/<int:page_number>/", views.pdf_image, name="pdf_image"),
    path("reader/<int:pk>/download/", views.pdf_file, name="pdf_file"),
    path("api/v1/books/", api.books, name="api_books"),
    path("api/v1/books/<int:pk>/", api.book_detail, name="api_book_detail"),
    path("api/v1/notes/", api.notes, name="api_notes"),
]
