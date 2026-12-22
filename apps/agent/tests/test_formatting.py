"""**bold** and `code` in a letter: drawn in HTML, dropped from the plain part."""

import unittest
import uuid
from email import message_from_bytes
from email.policy import default
from unittest.mock import patch

from clockwork import formatting, letters
from clockwork.config import settings


class MarksTest(unittest.TestCase):
    def test_bold_and_code(self):
        text = "1. **Purpose & Goals**  \n   - set `DEBUG` **now**."
        self.assertEqual(formatting.plain(text), "1. Purpose & Goals  \n   - set DEBUG now.")
        self.assertEqual(
            formatting.html(text),
            "1. <strong>Purpose &amp; Goals</strong>  <br>\n"
            "&nbsp;&nbsp;&nbsp;- set <code>DEBUG</code> <strong>now</strong>.",
        )

    def test_ordinary_asterisks_are_left_alone(self):
        for text in ("2 ** 3 ** 4", "a**b and c**d", "5 * 3", "** not this **", "my_file_name", "**open"):
            with self.subTest(text):
                self.assertFalse(formatting.has_marks(text))
                self.assertEqual(formatting.plain(text), text)

    def test_nothing_else_becomes_html(self):
        got = formatting.html('**<img src=x>** `</code><script>` <a href="x">')
        self.assertNotIn("<img", got)
        self.assertNotIn("<script", got)
        self.assertNotIn("<a ", got)


class LetterTest(unittest.TestCase):
    def compose(self, body: str):
        letter = {"id": str(uuid.uuid4()), "body": body, "to_email": "dana@client.example",
                  "subject": "Hello", "sender_name": "Sam"}
        with patch.object(settings, "web_url", "https://app.example"):
            mime = letters.compose(letter, user_id="u", sent_from="sam@studio.example", reply_to_id=None)
        return message_from_bytes(mime, policy=default), letter["id"]

    def test_a_marked_letter_has_both_parts(self):
        email, letter_id = self.compose("Hi Dana,\n\n**Timeline**: two weeks.")
        self.assertEqual(email.get_content_type(), "multipart/alternative")
        self.assertEqual(email[letters.LETTER_HEADER], letter_id)
        text = email.get_body(("plain",)).get_content()
        html = email.get_body(("html",)).get_content()
        self.assertIn("Timeline: two weeks.", text)
        self.assertNotIn("**", text + html)
        self.assertIn("<strong>Timeline</strong>: two weeks.", html)
        for part in (text, html):
            self.assertIn(f"https://app.example/stop/u/{letter_id}", part)

    def test_an_unmarked_letter_stays_plain_text(self):
        email, _ = self.compose("Hi Dana,\n\nTwo weeks.")
        self.assertEqual(email.get_content_type(), "text/plain")


if __name__ == "__main__":
    unittest.main()
