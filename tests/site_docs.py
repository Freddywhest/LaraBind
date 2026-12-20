"""Validate local Docusaurus output, installation claims and PHP examples."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"
OUTPUT = SITE / "build"


class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag in ("a", "img"):
            link = data.get("href" if tag == "a" else "src", "")
            path = urlsplit(link).path
            if path.startswith("/"):
                target = OUTPUT / path.lstrip("/")
                if not (target.is_file() or (target / "index.html").is_file()):
                    raise RuntimeError(f"missing documentation route {path}")


name = json.loads((ROOT / "composer.json").read_text())["name"]
if name != "roddy/larabind" or name not in (SITE / "docs/installation.md").read_text():
    raise RuntimeError("Composer name mismatch")
for page in sorted((SITE / "docs").glob("*.md*")):
    folder = OUTPUT if page.stem == "index" else OUTPUT / page.stem
    Links().feed((folder / "index.html").read_text())
    text = page.read_text()
    if re.search(r"cargo build|go build|larabind/laravel|larabind.py (init|build|setup)", text):
        raise RuntimeError(f"source installation instruction in {page}")
    for code in re.findall(r"```php\n(.*?)```", text, re.S):
        php = code if code.startswith("<?php") else "<?php\n" + code
        subprocess.run(["php", "-l"], input=php, text=True, check=True, stdout=subprocess.DEVNULL)
    for code in re.findall(r"```json\n(.*?)```", text, re.S):
        json.loads(code)
    for code in re.findall(r"```bash\n(.*?)```", text, re.S):
        subprocess.run(["bash", "-n"], input=code, text=True, check=True)
    print(page.name, "passed")
