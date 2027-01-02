"""Check the browser script of the design check with real pages in a real browser.

It needs node, Playwright and a browser, so it runs only where SHOTS_NODE names a folder
with the package @playwright/test. SHOTS_CHANNEL can name an installed browser.
"""

import base64
import json
import os
import re
import subprocess
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import project
from sandbox import OUTPUT

NODE = os.environ.get("SHOTS_NODE")
CHANNEL = os.environ.get("SHOTS_CHANNEL")
LAUNCH = f"chromium.launch({json.dumps({'channel': CHANNEL} if CHANNEL else {})})"
GREEN, BLUE, RED, WHITE = (0, 160, 0), (0, 0, 200), (200, 0, 0), (255, 255, 255)
HEAD = """<!doctype html><meta name="viewport" content="width=device-width">
<style>body { margin: 0 } div, img { display: block; width: 100% }
.blue { background: rgb(0 0 200) } .green { background: rgb(0 160 0); height: 100vh }
.red { background: rgb(200 0 0); height: 100vh }</style>"""
LONG = '<div class="blue" style="height: 3000px"></div><div class="green"></div>'
NOISE = """<svg width="1280" height="900" style="display: block; max-width: 100vw">
<filter id="f%d"><feTurbulence type="fractalNoise" baseFrequency="0.25" numOctaves="3"
 seed="%d" /><feColorMatrix values="3 0 0 0 -1  0 3 0 0 -1  0 0 3 0 -1  0 0 0 0 1" />
</filter><rect width="1280" height="900" filter="url(#f%d)" /></svg>"""
PAGES = {
    "/": f'{HEAD}<div class="red"></div>',
    "/long/": HEAD + LONG,
    "/short/": f'{HEAD}<div class="green"></div>',
    "/phone/": f"{HEAD}<style>@media (max-width: 600px) {{ .blue {{ height: 900px }} }}"
    '</style><div class="blue"></div><div class="green"></div>',
    # The pictures have no fixed size. They arrive late and push the end out of the window.
    "/late/": f'{HEAD}<div class="blue" style="height: 6000px"></div>'
    + "".join(f'<img loading="lazy" src="/{n}.svg">' for n in range(3))
    + '<div class="green" style="height: 50vh"></div>',
    "/fade/": f"""{HEAD}<style>.green {{ opacity: 0; transition: opacity .8s }}
.on {{ opacity: 1 }}</style>{LONG}<script>
new IntersectionObserver((all) => all.forEach((one) =>
  one.isIntersecting && one.target.classList.add("on")))
  .observe(document.querySelector(".green"));</script>""",
    "/old/": '<!doctype html><title>Redirecting</title><meta http-equiv="refresh" '
    'content="2;url=/long/"><body><a href="/long/">Redirecting</a></body>',
    "/now/": '<!doctype html><title>Redirecting</title><meta http-equiv="refresh" '
    'content="0;url=/long/"><body><a href="/long/">Redirecting</a></body>',
    "/thanks/": f'{HEAD}<meta http-equiv="refresh" content="5;url=/">{LONG}',
    "/gone/": '<!doctype html><meta http-equiv="refresh" content="0;url=/none/">',
    "/slow/": '<!doctype html><meta http-equiv="refresh" content="2;url=/wait/">',
    "/wait/": HEAD + LONG,
    "/clock/": f'{HEAD}<meta http-equiv="refresh" content="60">{LONG}',
    "/file.html": HEAD + LONG,
    # Only who pressed the button on the other page sees the green one.
    "/login/": HEAD + "<button onclick=\"localStorage.user = 'x'\">Sign in</button>",
    "/private/": f"""{HEAD}<div class="red"></div><script>
if (localStorage.user) setTimeout(() => {{
  document.querySelector(".red").outerHTML = '<div class="green" id="inside"></div>';
}}, 900);</script>""",
    # The same part twice: one for a large window and one for a phone.
    "/twice/": f"""{HEAD}<style>.green {{ display: none }}
@media (max-width: 600px) {{ .green + .green {{ display: block }} }}
@media (min-width: 601px) {{ .green:first-of-type {{ display: block }} }}
</style><div class="green"></div><div class="green"></div>""",
    "/frame/": HEAD + LONG + '<iframe src="/none/"></iframe>',
    "/noise/": HEAD + "".join(NOISE % (n, n, n) for n in range(3)),
}
PRESS = """export default async (page, { address }) => {
  await page.goto(new URL("/login/", address).href);
  await page.getByRole("button", { name: "Sign in" }).click();
  return "#inside";
};"""
# Return the colour at some points of a picture, and its check code as raw points.
READ = """
const { chromium } = require("@playwright/test");
(async () => {
  const browser = await LAUNCH, page = await browser.newPage();
  const { shots, points } = JSON.parse(require("fs").readFileSync(0, "utf8"));
  console.log(JSON.stringify(await page.evaluate(async ([shots, points]) => {
    const found = [];
    for (const shot of shots) {
      const image = new Image();
      image.src = "data:image/jpeg;base64," + shot;
      await image.decode();
      const canvas = document.createElement("canvas");
      canvas.width = image.width, canvas.height = image.height;
      const pen = canvas.getContext("2d");
      pen.drawImage(image, 0, 0);
      const at = (x, y) => [...pen.getImageData(x, y, 1, 1).data].slice(0, 3);
      const code = [...pen.getImageData(15, 785, 560, 70).data].map((n) => n > 60 ? 1 : 0);
      found.push({ colours: points.map(([x, y]) => at(x, y)), code: code.join("") });
    }
    return found;
  }, [shots, points])));
  await browser.close();
})();
""".replace("LAUNCH", LAUNCH)
# The middle of the desktop and of the phone, each near the top and near the bottom.
POINTS = [(575, 40), (575, 700), (1350, 40), (1350, 840)]


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        kind, body = "text/html", PAGES.get(self.path)
        if self.path == "/wait/":
            time.sleep(1.8)
        if self.path.endswith(".svg"):
            time.sleep(0.6)
            kind = "image/svg+xml"
            body = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 4 3'></svg>"
        data = (body or "not here").encode()
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def node(script, **more):
    words = ["node", "--input-type=commonjs", "-e", script]
    done = subprocess.run(
        words, cwd=NODE, capture_output=True, timeout=120, check=False, **more
    )
    return done.returncode, done.stdout


@unittest.skipUnless(NODE, "needs a browser, see SHOTS_NODE")
class ShotsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def shoot(self, page, codes="1234,5678", sign_in=""):
        script = project.SHOTS.replace("chromium.launch()", LAUNCH)
        script = script.replace("25_000", "1_500")  # Nobody wants to wait here.
        address = f"http://127.0.0.1:{self.server.server_port}"
        env = dict(os.environ, BASE_URL=address, PAGE=page, CODES=codes)
        env["SIGN_IN"] = base64.b64encode(sign_in.encode()).decode()
        self.code, self.log = node(script, env=env)
        found = re.findall(rb"^SHEET ([A-Za-z0-9+/=]+)\r?$", self.log, re.MULTILINE)
        return [shot.decode() for shot in found]

    def read(self, shots):
        question = json.dumps({"shots": shots, "points": POINTS}).encode()
        code, answer = node(READ, input=question)
        self.assertEqual(code, 0)
        return json.loads(answer)

    def assert_colours(self, sheet, *expected):
        for place, found, wanted in zip(
            POINTS, sheet["colours"], expected, strict=True
        ):
            near = all(abs(a - b) < 12 for a, b in zip(found, wanted, strict=True))
            self.assertTrue(near, f"{place}: {found}, not {wanted}")

    def test_long_page_gives_its_beginning_and_its_end(self):
        first, end = self.read(self.shoot("/long/"))
        self.assertEqual(self.code, 0)
        self.assert_colours(first, *[BLUE] * 4)
        self.assert_colours(end, *[GREEN] * 4)

    def test_page_that_cannot_scroll_gives_one_picture(self):
        (sheet,) = self.read(self.shoot("/short/"))
        self.assert_colours(sheet, *[GREEN] * 4)

    def test_page_that_scrolls_only_on_the_phone_gives_two(self):
        first, end = self.read(self.shoot("/phone/"))
        self.assert_colours(first, GREEN, GREEN, BLUE, BLUE)
        self.assert_colours(end, *[GREEN] * 4)

    def test_end_is_photographed_after_late_pictures_arrived(self):
        _, end = self.read(self.shoot("/late/"))
        self.assert_colours(end, WHITE, GREEN, WHITE, GREEN)

    def test_end_is_photographed_after_it_faded_in(self):
        _, end = self.read(self.shoot("/fade/"))
        self.assert_colours(end, *[GREEN] * 4)

    def test_redirect_shows_the_page_behind_it(self):
        for page in ("/old/", "/now/", "/slow/"):
            with self.subTest(page):
                first, end = self.read(self.shoot(page))
                self.assert_colours(first, *[BLUE] * 4)
                self.assert_colours(end, *[GREEN] * 4)

    def test_page_that_reloads_itself_is_no_redirect(self):
        self.assertEqual(len(self.shoot("/clock/")), 2)

    def test_page_that_leads_on_later_is_photographed_itself(self):
        first, _ = self.read(self.shoot("/thanks/"))
        self.assert_colours(first, *[BLUE] * 4)

    def test_redirect_to_a_missing_page_is_reported(self):
        self.assertEqual(self.shoot("/gone/"), [])
        self.assertIn(b"FAILED /gone/ answers 404", self.log)

    def test_page_that_is_built_as_a_file_is_found(self):
        self.assertEqual(len(self.shoot("/file/")), 2)

    def test_missing_page_is_reported(self):
        self.assertEqual(self.shoot("/none/"), [])
        self.assertEqual(self.code, 1)
        self.assertIn(b"FAILED /none/ answers 404", self.log)

    def test_missing_page_in_a_frame_is_not_the_page_itself(self):
        self.assertEqual(len(self.shoot("/frame/")), 2, self.log)

    def test_page_behind_a_sign_in_is_photographed_inside(self):
        (sheet,) = self.read(self.shoot("/private/"))
        self.assert_colours(sheet, *[RED] * 4)
        (sheet,) = self.read(self.shoot("/private/", sign_in=PRESS))
        self.assert_colours(sheet, *[GREEN] * 4)

    def test_data_in_the_browser_can_be_the_sign_in(self):
        program = """export default async (page) => {
          await page.addInitScript(() => { localStorage.user = "x"; });
          return "#inside"; };"""
        (sheet,) = self.read(self.shoot("/private/", sign_in=program))
        self.assert_colours(sheet, *[GREEN] * 4)

    def test_page_in_front_of_the_sign_in_is_not_taken_for_the_real_one(self):
        program = 'export default async () => "#inside";'
        self.assertEqual(self.shoot("/private/", sign_in=program), [])
        self.assertIn(b"FAILED /private/ does not show #inside", self.log)
        self.assertNotIn(b"SIGN_IN", self.log)

    def test_visible_one_of_two_equal_parts_is_enough(self):
        program = 'export default async () => ".green";'
        (sheet,) = self.read(self.shoot("/twice/", sign_in=program))
        self.assert_colours(sheet, *[GREEN] * 4)

    def test_failed_sign_in_is_named(self):
        for program in (
            'export default async () => { throw new Error("no code"); };',
            "export const other = 1;",
            "this is no program",
            "export default async () => { throw null; };",
            "export default (page, { address }) => page.goto(address);",
            "export default () => new Promise(() => {});",
            (
                "export default async () => { Promise.reject(new Error('late'));"
                " await new Promise((done) => setTimeout(done, 300)); };"
            ),
        ):
            with self.subTest(program):
                self.assertEqual(self.shoot("/private/", sign_in=program), [])
                self.assertIn(b"FAILED SIGN_IN ", self.log)

    def test_every_picture_shows_its_own_code(self):
        same = [sheet["code"] for sheet in self.read(self.shoot("/long/", "1111,1111"))]
        other = [
            sheet["code"] for sheet in self.read(self.shoot("/long/", "1111,8888"))
        ]
        self.assertEqual(same[0], same[1])
        self.assertEqual(other[0], same[0])
        self.assertNotEqual(other[1], other[0])

    def test_two_pictures_full_of_detail_fit_into_the_output(self):
        shots = self.shoot("/noise/")
        self.assertEqual(len(shots), 2)
        self.assertLess(len(self.log), OUTPUT)
        self.assertTrue(base64.b64decode(shots[1]).startswith(b"\xff\xd8"))


if __name__ == "__main__":
    unittest.main()
