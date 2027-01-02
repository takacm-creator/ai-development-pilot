import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import order
import publisher

GOOD = """Show a discount

Milan's wish: "ten percent & more, from 100 EUR".

May change: src, tests

Look at: /order/
"""


class Order(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patcher = patch.object(order, "EXCHANGE", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_it(self, *words):
        out = io.StringIO()
        with redirect_stdout(out):
            code = order.main(*words)
        return code, out.getvalue()

    def check(self, text):
        path = self.root / "order.md"
        path.write_text(text, encoding="utf-8")
        return self.run_it("check", str(path))

    def test_link_holds_exactly_the_order(self):
        code, said = self.check(GOOD)
        self.assertEqual(code, 0, said)
        (link,) = [line for line in said.splitlines() if line.startswith("https://")]
        parts = urlsplit(link)
        self.assertEqual(parts.netloc, "github.com")
        self.assertEqual(parts.path, "/takacm-creator/ai-webapp-pilot/issues/new")
        found = {key: value[0] for key, value in parse_qs(parts.query).items()}
        self.assertEqual(set(found), {"title", "body"})  # It never sets the label.
        wanted = publisher.scope({"title": "Show a discount", "body": found["body"]})
        self.assertEqual(wanted["paths"], ["src", "tests"])
        self.assertEqual(wanted["look"], ["/order/"])
        self.assertIn('"ten percent & more, from 100 EUR"', found["body"])

    def test_bad_orders_get_no_link(self):
        for text, reason in (
            (GOOD.replace("May change: src, tests", ""), "May change"),
            (GOOD.replace("src, tests", "package.json"), "protected"),
            (GOOD.replace("/order/", "the order page"), "Look at"),
            (GOOD.replace("Look at:", "Look  at:"), "Look at"),
            (GOOD.replace("Look at:", "- look at :"), "Look at"),
            (GOOD.replace("Look at:", "Look at the page"), "Look at"),
            (GOOD + "x" * 20_000, "too long"),
            ("\n\n" + GOOD.partition("\n")[2], "title"),
            ("x" * 257 + GOOD, "title"),
        ):
            with self.subTest(reason):
                code, said = self.check(text)
                self.assertEqual(code, 1)
                self.assertIn(reason, said)
                self.assertNotIn("https://", said)

    def test_ordinary_sentence_is_no_page(self):
        code, said = self.check(GOOD + "\nLook at the second card.\n")
        self.assertEqual(code, 0, said)

    def test_file_that_cannot_be_read(self):
        path = self.root / "order.md"
        path.write_bytes(b"\xff\xfeT")
        for name in (path, self.root / "missing.md"):
            code, said = self.run_it("check", str(name))
            self.assertEqual(code, 1)
            self.assertIn("cannot be read", said)
        path.write_bytes(b"\xef\xbb\xbf" + GOOD.encode())
        self.assertIn(
            "new?title=Show%20a%20discount&", self.run_it("check", str(path))[1]
        )

    def test_long_order_is_pasted_by_hand(self):
        code, said = self.check(GOOD + "word " * 2_000)
        self.assertEqual(code, 0)
        (link,) = [line for line in said.splitlines() if line.startswith("https://")]
        self.assertNotIn("body=", link)
        self.assertIn("too long for a link", said)

    def test_state_of_orders(self):
        code, said = self.run_it("status")
        self.assertEqual((code, said), (1, "No state is available.\n"))
        folder = self.root / "webapp" / "status"
        folder.mkdir(parents=True)
        self.assertEqual(self.run_it("status")[1], "No order yet.\n")
        for number, state in ((9, "closed"), (17, "accepted")):
            data = {"issue": number, "title": f"T{number}", "order": state}
            (folder / f"{number}.json").write_text(json.dumps(data), encoding="utf-8")
        code, said = self.run_it("status")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(said)["issue"], 17)  # The newest one.
        self.assertEqual(json.loads(self.run_it("status", "9")[1])["order"], "closed")
        self.assertEqual(self.run_it("status", "8"), (1, "Order 8 is unknown.\n"))

    def test_wrong_use_is_explained(self):
        for words in ((), ("start",), ("check",), ("status", "../x")):
            code, said = self.run_it(*words)
            self.assertEqual(code, 2)
            self.assertIn("pilot-order check FILE", said)


if __name__ == "__main__":
    unittest.main()
