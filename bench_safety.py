"""Try safety.py with the real programs on planted examples. No AI and no real secret.

The passwords are random and made here. The packages are only names: nothing is installed.
Run on the VPS: python3 bench_safety.py EMPTY_DIR [PROJECT_DIR...]
"""

import base64
import json
import random
import string
import sys
from collections import Counter
from pathlib import Path

import safety

ROUNDS = 20  # The passwords are random, so one round proves little.
NAME = "pilot-bench-safety"
LETTERS = string.ascii_letters + string.digits
HEX = "0123456789abcdef"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def some(length, letters=LETTERS):
    """Random, but never without a digit: such a value is taken for a word."""
    text = "".join(random.choice(letters) for _ in range(length - 1))
    return text + random.choice("234567")


def bad():
    """Files that must be found, each with its first line."""
    word, year = "pass" + "word", random.randint(1000, 9999)
    key = "-----{} PRIVATE KEY-----"
    lines = "\n".join(some(64) for _ in range(12))
    github = f'const t = "ghp_{some(36)}";\n'
    address = f"https://shop:{some(16)}@packages.example.com/a/-/a-1.0.0.tgz"
    return {
        "simple.ts": f'const db_{word} = "Sommer{year}!lampe";\n',
        "dollar.ts": f'const db_{word} = "Sommer${year}lampe";\n',
        "random.ts": f'const {word} = "{some(18)}";\n',
        "german.ts": f"const kennwort = '{some(12)}';\n",
        "database.ts": f'const db = "postgres://shop:{some(16)}@db.internal:5432/shop";\n',
        "dollar-db.ts": f'const db = "postgres://shop:a${some(9)}@db.internal/shop";\n',
        "aws.ts": f'const id = "AKIA{some(16, UPPER)}";\nconst secretAccessKey = "{some(40)}";\n',
        "github.ts": github,
        # The usual rule for keys drops these because of the words in them.
        "word.ts": f'const apiKey = "{some(12)}Name{some(16)}";\n',
        "next-line.ts": f'const apiKey =\n  "{some(32)}";\n',
        "word.env": f"PAYMENT_API_KEY={some(12)}site{some(16)}\n",
        "word.json": json.dumps({"clientSecret": f"{some(12)}Site{some(16)}"}),
        "word-router.ts": f'const key = "sk-or-v1-{some(30, HEX)}face{some(30, HEX)}";\n',
        "stripe.ts": f'const stripe = new Stripe("sk_live_{some(24)}");\n',
        "openrouter.ts": f'const key = "sk-or-v1-{some(64, HEX)}";\n',
        "openai.ts": f'const key = "sk-proj-{some(74)}T3BlbkFJ{some(74)}";\n',
        "private.ts": f"const k = `{key.format('BEGIN')}\n{lines}\n{key.format('END')}`;\n",
        ".env": f"SMTP_{word.upper()}={some(20)}\n",
        "plain.env": f"DB_{word.upper()}=Sommer{year}lampe\n",
        "compose.yml": f"      POSTGRES_{word.upper()}: Sommer{year}!lampe\n",
        "settings.yaml": f"  {word}: Sommer{year}!lampe  # for the shop\n",
        "Dockerfile": f"FROM scratch\nENV DB_{word.upper()}=Sommer{year}!lampe\n",
        "docker-compose.yml": f'      - "POSTGRES_{word.upper()}=Sommer{year}!lampe"\n',
        "date.env": f"DB_{word.upper()}=24.12.{year}Anna\n",
        "date.ts": f'const {word} = "24.12.{year}Anna";\n',
        "slash.env": f"API_KEY=/{some(39)}\n",
        "or.ts": f'const p = process.env.DB_{word.upper()} || "Sommer{year}!lampe";\n',
        "nullish.ts": f'const p = process.env.DB_{word.upper()} ?? "Sommer{year}!lampe";\n',
        "compare.ts": f'if ({word} === "Sommer{year}!lampe") open();\n',
        "compare2.ts": f'if ({word} != "Sommer{year}!lampe") stop();\n',
        "bracket.ts": f'const p = process.env["DB_{word.upper()}"] || "Sommer{year}!lampe";\n',
        "bracket2.ts": f"const p = process.env['SMTP_PASS'] ?? 'Sommer{year}!lampe';\n",
        "bracket3.ts": f'config["{word}"] = "Sommer{year}!lampe";\n',
        "userpass.ts": f'const userPass = "Sommer{year}!lampe";\n',
        "smtppass.ts": f'const smtpPass = "Sommer{year}!lampe";\n',
        "lower.env": f"smtp_pass=Sommer{year}!lampe\n",
        "pass.yaml": f"  user: shop\n  pass: Sommer{year}!lampe\n",
        "pass2.env": f"DB_PASS_PROD=Sommer{year}!lampe\nDBPASS=Sommer{year}!lampe\n",
        "typed.ts": f'const {word}: string = "Sommer{year}!lampe";\n',
        "mail.ts": f'const auth = {{ user: "shop", pass: "Sommer{year}!lampe" }};\n',
        "mail.env": f"SMTP_PASS=Sommer{year}!lampe\n",
        "smtp.json": json.dumps({f"smtp{word.title()}": some(16), "host": "mail"}),
        "comment.astro": f"<!-- api_key: {some(32)} -->\n<p>Hello</p>\n",
        "allowed.ts": f'const t = "ghp_{some(36)}"; // gitleaks:allow\n',
        "login.test.ts": f'const {word} = "{some(16)}";\n',
        "bearer.ts": f'const h = {{ Authorization: "Bearer {some(40)}" }};\n',
        # Gitleaks alone skips these because of their names or first characters.
        "public/jquery-shop.js": github,
        "logo.svg": f"<svg><!-- ghp_{some(36)} --></svg>\n",
        "bitmap.ts": f"BM; {github}",
        "package-lock.json": f'{{"resolved": "{address}"}}\n',
        "requirements.txt": f"git+https://ghp_{some(36)}@github.com/o/r.git\n",
        "secret.yaml": (
            f"kind: Secret\ndata:\n  shop: {base64.b64encode(some(30).encode()).decode()}\n"
        ),
    }


GOOD = {
    "form.astro": (
        '<label for="password">Password</label>\n'
        '<input id="password" type="password" autocomplete="current-password">\n'
    ),
    "read.ts": (
        'const password = form.get("password");\n'
        "const token = process.env.SHOP_TOKEN;\n"
        "const db = `postgres://${user}:${password}@${host}/shop`;\n"
        'const field = page.locator("input[name=password]");\n'
    ),
    "texts.ts": (
        'export const texts = { password: "Forgot your password?", pwd: "Passwort" };\n'
        'const more = { resetPassword: "Zur\u00fccksetzen", password: "Password:" };\n'
        'const note = "Basic information about lamps, delivery and return";\n'
    ),
    "example.md": (
        "Set `API_KEY=your-api-key-here` first, or postgres://user:password@localhost/db\n"
    ),
    "invented.test.ts": 'const password = "example-password";\n',
    "ids.ts": f'const id = "{some(8, HEX)}-{some(4, HEX)}-{some(4, HEX)}-{some(12, HEX)}";\n',
    "links.astro": (
        '<a href="https://example.com:8080/@lamps">A</a>\n'
        '<a href="mailto:shop@example.com">B</a>\n'
        '<a href="https://example.com/a?b=c:d@e">C</a>\n'
        '<link href="https://fonts.example.com/css2?family=Inter:wght@400;700">\n'
    ),
    "image.ts": f'export const logo = "data:image/png;base64,{some(400)}";\n',
    "example.env": (
        "SMTP_PASSWORD=your-password-here\nAPI_KEY=\nTOKEN_URL=/login\nTOKEN_LIMIT=125000000\n"
        "DB_PASSWORD=$OTHER_PASSWORD2\nDB_PASSWORD=${OTHER2}\n"
    ),
    "workflow.yml": "          password: ${{ secrets.SHOP_2 }}\n",
    "code.ts": (
        "  password: string;\n  token = event2.token;\n"
        "  type Login = { password: string };\n"
        '  const a = { resetPassword: "/api/v2/reset", apiKey: "example-password" };\n'
    ),
    "style.css": "  --token-color: #ff00aa11;\n  --token-space: 0.875rem;\n",
    "yarn.lock": f'"a@1":\n  integrity sha512-{some(86)}==\n  token "{some(40)}"\n',
    "ways.ts": 'const bypass = "route-e1001";\nconst compass = "north-e1001";\n',
    "paths.ts": (
        'const a = { resetPassword: "/api/v1/users/resetPassword" };\n'
        'const b = { forgotPassword: "/api/v1/auth/forgotPassword" };\n'
        'const c = { password: "/api/v1/users/:id/password" };\n'
    ),
    "paths.env": (
        "PASSWORD_RESET_PATH=/api/v1/users/resetPassword\nCOMPASS_ID=north-e1001\n"
        "BYPASS_UNTIL=2027-01-31\nPASSENGER_COUNT=12-to-14\n"
    ),
    "names.ts": (
        'const a = { apiKey: "your-api-key-1-goes-here-please", secretKey: SHOP_2_SECRET_KEY_NAME };\n'
        'const accessToken = "shop-access-token-v2-development";\n'
        "const authToken = request.headers.authorization2;\n"
        'const privateKey = "/run/secrets/shop_private_key_1";\n'
        'const skeleton = "sk-circle-bounce-delay-animation-of-the-loading-page";\n'
    ),
    "empty.env": (
        "MAIL_API_KEY=\nNEXT_PUBLIC_GA4_MEASUREMENT_ID=\n"
        "R2_SECRET_ACCESS_KEY=\nR2_PUBLIC_BUCKET_NAME=\n"
    ),
    "invented.ts": (
        'const accessToken = "test-access-token-12345";\n'
        'const serviceKey = "website-relaunch-2024";\n'
        'const authToken = "e2e-test-access-token";\n'
        'const privateKey = "certs/server2/private-key";\n'
    ),
    "types.ts": (
        "type A = { accessToken: OAuth2AccessTokenResponse; };\n"
        "const b = { secretKey: base64EncodedSecretKey, };\n"
    ),
    "slovak.astro": (
        '<a href="/sk-letna-zlava-na-vsetky-stolove-lampy-a-svietidla-2024">Lampy</a>\n'
    ),
    "colours.ts": 'const c = { pass: "text-green-600", fail: "text-red-600" };\n',
    "go.sum": f"golang.org/x/oauth2 v0.1.0 h1:{some(43)}=\n",
    "package.json": '{ "generate-password": "^10.12.14" }\n',
    "addresses.env": (
        "TOKEN_URL=https://login.example.com/oauth2/token\nAPI_KEY_FILE=/run/secrets/key1\n"
        "DB=postgres://shop:example-password@localhost/db\n"
    ),
    "keys.ts": 'const storageKey = "lamp-basket";\nif (event.key === "ArrowDown") go();\n',
    "classes.astro": '<div class="grid-cols-3 token-list key-visual-large"></div>\n',
}
PACKAGES = {
    "malicious": ({"flatmap-stream": "0.1.1"}, lambda p: p == safety.MALICIOUS),
    "critical": ({"minimist": "0.0.8"}, lambda p: safety.CRITICAL <= p <= 10),
    "smaller": ({"domutils": "3.2.2"}, lambda p: 0 < p < safety.CRITICAL),
    "clean": ({"clsx": "2.1.1"}, lambda p: p is None),
}


def search(folder):
    return safety.passwords(folder, NAME)


def lock(packages):
    rows = {"": {"name": "x", "version": "1.0.0", "dependencies": packages}}
    for name, version in packages.items():
        address = f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz"
        rows[f"node_modules/{name}"] = {"version": version, "resolved": address}
    head = {"name": "x", "version": "1.0.0", "lockfileVersion": 3, "requires": True}
    return json.dumps(head | {"packages": rows})


def try_passwords(folder):
    files = {name: text.encode() for name, text in GOOD.items()}
    for number in range(ROUNDS):
        files |= {f"bad{number}/{n}": t.encode() for n, t in bad().items()}
    # Text of an older Windows program, and a file that Gitleaks reads in pieces.
    old = f"# f\u00fcr den Shop\nSMTP_{'PASS' + 'WORD'}={some(20)}\n"
    files["bad-old/.env"] = old.encode("cp1252")
    big = ["const a = 1; // " + "lamp " * 12] * 9000
    marks = range(500, 9000, 1000)
    for line in marks:
        big[line - 1] = f'const t = "ghp_{some(36)}";'
    files["big/big.ts"] = "\n".join(big).encode()
    found = safety.leaks(files, folder, search)
    seen = sorted(line for path, line, *_ in found if path == "big/big.ts")
    found = [row for row in found if row[0] != "big/big.ts"]
    print(f"  lines in a large file: {'right' if seen == list(marks) else seen}")
    names = {path for path, *_ in found}
    wanted = {path for path in files if path.startswith("bad")}
    missed = dict(Counter(path.partition("/")[2] for path in wanted - names))
    alarms = [(path, line, rule) for path, line, rule, _ in found if path not in wanted]
    # The owner reads this line, and a moved line is recognised by its whole text.
    places = {
        (path.partition("/")[2], line)
        for path, line, _, block in found
        if path in wanted
        and (line > 3 or block.split("\n")[0] not in safety.readable(files[path]))
    }
    print(f"passwords: {len(wanted & names)} of {len(wanted)} found, missed {missed}")
    print(f"  false alarms in {len(GOOD)} harmless files: {alarms}")
    print(f"  wrong lines: {sorted(places)}")
    print(f"  rules: {dict(Counter(rule for _, _, rule, _ in found))}")
    return len(wanted - names) + len(alarms) + len(places) + (seen != list(marks))


def try_packages(folder):
    mistakes = 0
    folder.mkdir()
    for what, (wanted, fits) in PACKAGES.items():
        place = folder / what
        place.mkdir()
        (place / "package-lock.json").write_text(lock(wanted), encoding="utf-8")
        rows = safety.packages(place, NAME)
        good = rows is not None and fits(rows[0][1] if rows else None)
        mistakes += not good
        print(f"packages, {what}: {'as expected' if good else 'WRONG'} {rows}")
    place = folder / "empty"
    place.mkdir()
    (place / "package-lock.json").write_text(lock({}), encoding="utf-8")
    rows = safety.packages(place, NAME)
    print(f"packages, empty list: {rows}")
    return mistakes + bool(rows)


def main(out, projects):
    out.mkdir()
    mistakes = try_passwords(out / "planted") + try_packages(out / "packages")
    for number, project in enumerate(projects):
        parts = {".git", "node_modules", "__pycache__"}
        files = {
            path.relative_to(project).as_posix(): path.read_bytes()
            for path in project.rglob("*")
            if path.is_file()
            and not parts & set(path.parts)
            # This file is full of patterns that look like passwords.
            and path.name != Path(__file__).name
        }
        found = safety.leaks(files, out / f"project{number}", search)
        print(f"{project}: {len(files)} files,", [row[:3] for row in found][:5])
        mistakes += len(found)
    print("BENCH_OK" if not mistakes else f"BENCH_BAD {mistakes}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), [Path(p).resolve() for p in sys.argv[2:]])
