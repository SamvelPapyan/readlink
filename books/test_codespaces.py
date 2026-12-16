from html.parser import HTMLParser
from unittest.mock import patch

from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.asgi import same_origin
from .auth_views import create_account
from .catalog import seed_demo


class PostForms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current_post = None
        self.tokens = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "form":
            self.current_post = False if attributes.get("method", "").lower() == "post" else None
        elif tag == "input" and self.current_post is not None and attributes.get("name") == "csrfmiddlewaretoken":
            self.current_post = bool(attributes.get("value"))

    def handle_endtag(self, tag):
        if tag == "form" and self.current_post is not None:
            self.tokens.append(self.current_post)
            self.current_post = None


class CodespacesCsrfTests(TestCase):
    host = "readlink-demo-8000.app.github.dev"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST=self.host, HTTP_X_FORWARDED_PROTO="https")

    def test_proxy_https_form_accepts_trusted_origins_and_requires_tokens(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.wsgi_request.is_secure())
        token = self.client.cookies["csrftoken"].value
        body = {"language": "en", "next": "/login/"}
        endpoint = reverse("set_language")

        origin = f"https://{self.host}"
        self.assertEqual(self.client.post(endpoint, body, HTTP_ORIGIN=origin).status_code, 403)
        body["csrfmiddlewaretoken"] = token
        self.assertEqual(self.client.post(endpoint, body, HTTP_ORIGIN="https://untrusted.example").status_code, 403)
        self.assertEqual(self.client.post(endpoint, body, HTTP_ORIGIN=origin).status_code, 302)
        self.assertEqual(self.client.post(endpoint, body, HTTP_ORIGIN="https://demo.githubpreview.dev").status_code, 302)

    def test_rendered_post_forms_include_csrf_tokens(self):
        account = create_account("codespaces@example.test", onboarding=False)
        seed_demo(account)
        self.client.force_login(account)
        pdf = account.book_set.get(catalog_key="thinking")
        paths = (
            reverse("home"), reverse("notes"), reverse("journey"), reverse("contact"),
            reverse("reader", args=[pdf.pk]),
        )
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                forms = PostForms()
                forms.feed(response.content.decode())
                self.assertTrue(forms.tokens)
                self.assertTrue(all(forms.tokens))


class NotesChatHttpTests(TestCase):
    def test_chat_with_a_forwarded_https_origin_and_an_internal_host(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost", HTTP_ACCEPT_LANGUAGE="en")
        endpoint = reverse("notes_chat")
        self.assertEqual(client.get(endpoint).status_code, 401)

        account = create_account("forwarded-chat@example.test", onboarding=False)
        client.force_login(account)
        notes_page = client.get(reverse("notes"))
        self.assertContains(notes_page, f'action="{endpoint}"')
        token = client.cookies["csrftoken"].value
        origin = "https://readlink-demo-8000.app.github.dev"
        history = [{"role": "assistant", "text": "Welcome"}]
        with patch("books.notes_chat.chat_history", return_value=history) as load_history:
            response = client.get(endpoint)
            self.assertEqual(response.json(), {"type": "history", "messages": history})
            self.assertIn("no-store", response["Cache-Control"])
            load_history.assert_called_once_with(account.pk, "en")

        answer = {"role": "assistant", "text": "You have two notes.", "language": "en"}
        with patch("books.notes_chat.record_question", return_value=answer) as record:
            self.assertEqual(client.post(endpoint, {"text": "count notes"}, HTTP_ORIGIN=origin).status_code, 403)
            response = client.post(endpoint, {"text": " ", "csrfmiddlewaretoken": token}, HTTP_ORIGIN=origin)
            self.assertEqual(response.status_code, 400)
            response = client.post(endpoint, {"text": " count notes ", "csrfmiddlewaretoken": token}, HTTP_ORIGIN=origin)
            self.assertEqual(response.json(), {"type": "reply", "message": answer})
            record.assert_called_once_with(account.pk, "count notes", "en")


class CodespacesWebSocketTests(SimpleTestCase):
    @override_settings(CODESPACES_FORWARDED_HOST="")
    def test_origin_matches_https_proxy_host(self):
        request = {"scheme": "ws", "headers": [
            (b"host", b"readlink-demo-8000.app.github.dev"),
            (b"origin", b"https://readlink-demo-8000.app.github.dev"),
        ]}
        self.assertFalse(same_origin(request))
        request["headers"].append((b"x-forwarded-proto", b"https"))
        self.assertTrue(same_origin(request))
        request["headers"][1] = (b"origin", b"https://other-8000.app.github.dev")
        self.assertFalse(same_origin(request))

    @override_settings(CODESPACES_FORWARDED_HOST="readlink-demo-3000.app.github.dev")
    def test_codespaces_origin_when_proxy_rewrites_host_and_terminates_tls(self):
        request = {"scheme": "ws", "headers": [
            (b"host", b"localhost:8000"),
            (b"origin", b"https://readlink-demo-3000.app.github.dev"),
        ]}
        self.assertTrue(same_origin(request))

        for origin in (
            b"https://other-3000.app.github.dev",
            b"https://readlink-demo-8000.app.github.dev",
            b"http://readlink-demo-3000.app.github.dev",
        ):
            with self.subTest(origin=origin):
                request["headers"][1] = (b"origin", origin)
                self.assertFalse(same_origin(request))

        request["headers"][1] = (b"origin", b"http://localhost:8000")
        self.assertTrue(same_origin(request))
