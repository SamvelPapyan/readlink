import base64
import io
import json
from shutil import which
import subprocess
from unittest import skipUnless
from unittest.mock import patch
import wave

from django.test import TestCase
from django.urls import reverse

from .auth_views import create_account
from .models import Book
from .timed_speech import synthesize


@skipUnless(which("espeak-ng"), "eSpeak NG is available in the ReadLink Docker image")
class EnglishSpeechTests(TestCase):
    def test_english_voice_produces_audio_and_word_timings(self):
        result = synthesize("English words sound clear.", "en")
        with wave.open(io.BytesIO(base64.b64decode(result["audio"]))) as audio:
            samples = audio.readframes(audio.getnframes())
        self.assertTrue(any(samples))
        self.assertEqual([offset for _, offset in result["words"]], [0, 8, 14, 20])
        times = [time for time, _ in result["words"]]
        self.assertEqual(times, sorted(set(times)))

    def test_english_endpoint_serves_cli_audio_with_word_timings(self):
        user = create_account("speech@example.test")
        self.client.force_login(user)
        book = Book.objects.create(owner=user, title="Speech", format=Book.Format.PDF, total_pages=1)
        url = reverse("reader_speech", args=[book.pk])
        text = "English words sound clear."
        expected = subprocess.run(
            ["espeak-ng", "--stdout", "--stdin", "-v", "en", "-s", "145"],
            input=text.encode(), capture_output=True, check=True, timeout=8,
        ).stdout
        with wave.open(io.BytesIO(expected)) as engine:
            engine_pcm = engine.readframes(engine.getnframes())

        response = self.client.post(url, {"text": text, "language": "en", "timings": "1"})
        self.assertEqual(response.status_code, 200)
        output = response.json()
        self.assertEqual(output["text"], text)
        self.assertEqual([offset for _, offset in output["words"]], [0, 8, 14, 20])
        with wave.open(io.BytesIO(base64.b64decode(output["audio"]))) as audio:
            samples = audio.readframes(audio.getnframes())
            self.assertEqual(audio.getnframes() * audio.getsampwidth(), len(samples))
            self.assertEqual(samples, engine_pcm)

class EnglishTranscriptTests(TestCase):
    def test_english_audio_uses_text_from_timing_helper(self):
        user = create_account("transcript@example.test")
        self.client.force_login(user)
        book = Book.objects.create(owner=user, title="Transcript", format=Book.Format.PDF, total_pages=1)
        url = reverse("reader_speech", args=[book.pk])
        original = "Reader request."
        transcript = {"text": "Helper transcript.", "words": [[0, 0], [350, 7]]}
        wave_buffer = io.BytesIO()
        with wave.open(wave_buffer, "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x01\x00")

        for timed, mode in [(True, "--transcript"), (False, "--text-only")]:
            with self.subTest(timed=timed), patch("books.speech.run_speech",
                                               side_effect=[json.dumps(transcript).encode(), wave_buffer.getvalue()]) as run:
                response = self.client.post(url, {"text": original, "language": "en", "timings": "1" if timed else "0"})
                self.assertEqual(response.status_code, 200)
                helper_call, engine_call = run.call_args_list
                self.assertTrue(helper_call.args[0][1].endswith("timed_speech.py"))
                self.assertEqual(helper_call.args[0][-1], mode)
                self.assertEqual(helper_call.args[1], original.encode())
                self.assertEqual(engine_call.args[0], ["espeak-ng", "--stdout", "--stdin", "-v", "en", "-s", "145"])
                self.assertEqual(engine_call.args[1], transcript["text"].encode())
                if timed:
                    self.assertEqual(response.json()["text"], transcript["text"])
                    self.assertEqual(response.json()["words"], transcript["words"])
                else:
                    self.assertEqual(response["Content-Type"], "audio/wav")

        with patch("books.speech.run_speech", return_value=b"{}") as run:
            response = self.client.post(url, {"text": original, "language": "en", "timings": "1"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(run.call_count, 1)
