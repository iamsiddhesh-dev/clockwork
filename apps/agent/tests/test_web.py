"""Reading a page at an address somebody else gave us."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from clockwork import importer
from clockwork.sources.verify import verify_url


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<p>secret</p>")

    def log_message(self, *_):
        pass


class InsideTest(unittest.TestCase):
    """A server only this machine can reach, as a database or a cloud's
    metadata address is."""

    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        self.server.asked = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_port

    def test_a_portfolio_at_an_inside_address_is_not_read(self):
        for host in ("127.0.0.1", "localhost", "2130706433", "[::ffff:127.0.0.1]"):
            with self.subTest(host):
                got = importer.gather(website=f"http://{host}:{self.port}/")
                self.assertEqual((got.blocks, got.skipped), ([], ["that website didn't respond"]))
        self.assertEqual(self.server.asked, [])

    def test_nor_is_a_posting_checked_at_one(self):
        self.assertEqual(verify_url(f"http://127.0.0.1:{self.port}/").status, "unreachable")
        self.assertEqual(self.server.asked, [])
