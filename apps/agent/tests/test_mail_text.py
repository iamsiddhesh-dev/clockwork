"""What a received email says, and who may be asked about it. No database."""

import base64
import unittest
from unittest.mock import patch
from uuid import uuid4

from clockwork import mail_text, models
from clockwork.config import settings
from clockwork.context import note_email, run_context
from clockwork.llm.providers import MAY_READ_EMAIL, Budget, Candidate
from clockwork.llm.router import Router


def part(mime: str, text: str = "", *, charset: str = "utf-8", filename: str = "", parts=()):
    shaped = {
        "mimeType": mime, "filename": filename, "body": {}, "parts": list(parts),
        "headers": [{"name": "Content-Type", "value": f'{mime}; charset="{charset}"'}],
    }
    if text:
        shaped["body"] = {"data": base64.urlsafe_b64encode(text.encode(charset)).decode().rstrip("=")}
    return shaped


def said(*parts) -> str:
    return mail_text.body_of({"payload": part("multipart/mixed", parts=parts)})


class BodyTest(unittest.TestCase):
    def test_the_plain_part_without_the_quoted_letter(self):
        text = (
            "Yes, Monday works.\r\n\r\n"
            "On Tue, 22 Dec 2026 at 10:00, Sam Rivers <sam@studio.example>\r\n"
            "wrote:\r\n\r\n> Hello Dana\r\n>\r\n> Don't want email from me? https://x/stop/a/b\r\n"
        )
        self.assertEqual(said(part("text/plain", text)), "Yes, Monday works.")

    def test_answers_between_quoted_lines_are_kept(self):
        text = "On Tuesday Sam wrote:\n> When?\nMonday.\n> How much?\nAbout 500."
        self.assertEqual(said(part("text/plain", text)), text)

    def test_outlooks_quote_is_dropped(self):
        for tail in (
            "-----Original Message-----\nHello",
            "From: Sam\nSent: Tuesday\nTo: Dana\nSubject: x\n\nHello",
        ):
            self.assertEqual(said(part("text/plain", f"Fine by me.\n\n{tail}")), "Fine by me.")

    def test_html_only(self):
        html = (
            "<html><head><style>p{}</style></head><body><p>Yes&nbsp;please</p>"
            "<div>Monday</div><blockquote>Hello Dana</blockquote></body></html>"
        )
        self.assertEqual(said(part("text/html", html)), "Yes please\nMonday")

    def test_another_charset(self):
        self.assertEqual(said(part("text/plain", "café €", charset="cp1252")), "café €")

    def test_an_attachment_is_named_as_there_and_not_read(self):
        got = said(part("text/plain", "See attached"), part("text/plain", "secret", filename="a.txt"))
        self.assertEqual(got, "See attached\n[sent with an attachment, which Clockwork has not read]")

    def test_long_and_empty_and_nul(self):
        self.assertLess(len(said(part("text/plain", "word " * 5000))), mail_text.MAX_CHARS + 100)
        self.assertEqual(said(), "(an email with no text)")
        self.assertEqual(said(part("text/plain", "a\0b")), "ab")

    def test_a_charset_that_cannot_be_read_is_not_an_error(self):
        """The sender names it, and python has some that are not for text."""
        data = base64.urlsafe_b64encode(b"Yes \\ud800 +2AA- please").decode()
        for charset in ("nonsense", "undefined", "idna", "punycode", "hex", "zlib",
                        "unicode_escape", "raw_unicode_escape", "utf-7", "utf-16"):
            with self.subTest(charset):
                shaped = part("text/plain", charset=charset) | {"body": {"data": data}}
                said(shaped).encode()  # what postgres is sent

    def test_html_that_is_not_html_is_not_an_error(self):
        for html in ("<![foo bar]>Yes", "<![if !x]>Yes<![endif]>", "<!DOCTYPE [<!x", "<a b=&#xD800;>Yes &#xD800;",
                     "&#99999999999999999999;Yes", "<!-- Yes", "<![CDATA[Yes", "</ Yes", "<?php Yes"):
            with self.subTest(html):
                said(part("text/html", html)).encode()


class WhoMayReadTest(unittest.TestCase):
    """The free tiers that train on what they are sent never see an email."""

    def setUp(self):
        keys = patch.multiple(
            settings, groq_api_key="k", gemini_api_key="k", openrouter_api_key="k"
        )
        keys.start()
        self.addCleanup(keys.stop)

    def test_no_role_asks_one_that_trains_once_an_email_is_read(self):
        for role in models.Role:
            with self.subTest(role), run_context(user_id=str(uuid4()), run_id=None):
                router = models.get_model(role)
                self.assertIn("gemini", {c.provider for c in router._allowed()})
                note_email()
                providers = {c.provider for c in router._allowed()}
                self.assertEqual(providers, {"groq", "openrouter"})
                self.assertEqual({c.provider for c in models.available(role)}, providers)

    def test_openrouter_is_asked_for_hosts_that_keep_nothing(self):
        params = models._params(models.Role.WRITER, models.OPENROUTER_GLM, 0.3)
        self.assertEqual(params["provider"], {"data_collection": "deny"})

    def test_the_router_holds_to_it_whatever_it_was_given(self):
        trains = Candidate("gemini", "gemini/x", (0, 0), Budget("x"))
        router = Router([trains], expected_output=1)
        with run_context(user_id=str(uuid4()), run_id=None):
            note_email()
            with self.assertRaisesRegex(RuntimeError, "may only go to"):
                router.complete([{"role": "user", "content": "hi"}])
        self.assertNotIn("gemini", MAY_READ_EMAIL)


if __name__ == "__main__":
    unittest.main()
