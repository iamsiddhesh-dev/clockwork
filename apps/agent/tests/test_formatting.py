"""Markdown in a letter: drawn in the HTML part, gone from the plain one, and
never hiding where a link goes."""

import unittest
import uuid
from email import message_from_bytes
from email.policy import default
from unittest.mock import patch

from clockwork import formatting, letters
from clockwork.config import settings

DRAFT = """Hi Dana,

## Next steps

1. **Purpose & Goals**  
   - What is the page for?
   - Who is it *for*?
2. ~~Old price~~ `USD 800`

| Item | Price |
| --- | ---: |
| Landing page | 800 |

> When do you need it?

```
npm run build
```

Best,
Sam"""


class HtmlTest(unittest.TestCase):
    def test_every_kind_of_markdown_is_drawn(self):
        got = formatting.html(DRAFT)
        for piece in (
            "<h2>Next steps</h2>", "<ol>", "<ul>", "<strong>Purpose &amp; Goals</strong>",
            "<em>for</em>", "<s>Old price</s>", "<code>USD 800</code>", "<blockquote>",
            "<pre><code>npm run build", '<td style="border:1px solid #ccc;padding:4px 8px">',
            'style="text-align:right;border:1px solid #ccc', "Best,<br />\nSam",
        ):
            with self.subTest(piece):
                self.assertIn(piece, got)

    def test_nothing_else_becomes_html(self):
        got = formatting.html('<img src=x onerror=a> **<script>** <a href="x">hi</a> <!-- c -->')
        for tag in ("<img", "<script", "<a ", "<!--"):
            self.assertNotIn(tag, got)
        self.assertIn("&lt;!-- c --&gt;", got)

    def test_a_link_cannot_hide_where_it_goes(self):
        got = formatting.html("[your invoice](https://evil.example/pay)")
        self.assertIn('>your invoice</a> (https://evil.example/pay)', got)
        for text in ("<https://a.example/x>", "<sam@studio.example>", "[https://a.example](https://a.example)"):
            with self.subTest(text):
                self.assertNotIn(" (", formatting.html(text))

    def test_an_image_is_never_loaded(self):
        got = formatting.html("![logo](https://track.example/p.png) ![](https://t.example/q)")
        self.assertNotIn("<img", got)
        self.assertIn("logo (https://track.example/p.png) https://t.example/q", got)

    def test_a_script_link_stays_as_typed(self):
        got = formatting.html("[pay](javascript:alert(1))")
        self.assertNotIn("<a ", got)
        self.assertIn("(javascript:alert(1))", got)


class PlainTest(unittest.TestCase):
    def test_the_marks_go_and_the_layout_stays(self):
        self.assertEqual(formatting.plain(DRAFT), """Hi Dana,

Next steps

1. Purpose & Goals
   - What is the page for?
   - Who is it for?
2. Old price USD 800

Item | Price
Landing page | 800

> When do you need it?

npm run build

Best,
Sam""")

    def test_links_and_images_keep_their_address(self):
        self.assertEqual(
            formatting.plain("See [the plan](https://a.example/p) ![](https://a.example/i)"),
            "See the plan (https://a.example/p) https://a.example/i",
        )

    def test_ordinary_writing_is_not_touched(self):
        for text in (
            "Hi,\n\nThat is 5 * 3 hours.\n\nSam", "[Price]: USD800", "a < b & c > d",
            "my_file_name.txt", "Line one  \nLine two",
        ):
            with self.subTest(text):
                self.assertEqual(formatting.plain(text), text)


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
