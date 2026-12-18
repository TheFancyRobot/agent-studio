"""Validate the built site at its actual GitHub Pages project path."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1] / "docs/dist"
BASE = "/agent-studio/"


class Links(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids, self.refs = set(), []
        self.feed(path.read_text())

    def handle_starttag(self, tag, attrs):
        for key, val in attrs:
            if val and key == "id":
                self.ids.add(val)
            if val and key in {"href", "src"}:
                self.refs.append(val)


pages = {file: Links(file) for file in ROOT.rglob("*.html")}
errors = []
graph = {file: set() for file in pages}
for page, links in pages.items():
    for ref in links.refs:
        addr = urlsplit(urljoin(BASE + page.relative_to(ROOT).as_posix(), ref))
        if addr.scheme or addr.netloc:
            continue
        file = ROOT / unquote(addr.path.removeprefix(BASE))
        if file.is_dir():
            file /= "index.html"
        if not addr.path.startswith(BASE) or not file.is_file():
            errors.append(f"{page}: missing {ref}")
        elif file in pages:
            graph[page].add(file)
            if addr.fragment and unquote(addr.fragment) not in pages[file].ids:
                errors.append(f"{page}: missing anchor {ref}")

todo = [ROOT / "index.html"]
seen = set()
while todo:
    current = todo.pop()
    seen.add(current)
    todo.extend(graph[current] - seen)
for file in pages.keys() - seen - {ROOT / "404.html"}:
    errors.append(f"Unreachable: {file}")
if not (ROOT / "pagefind/pagefind.js").is_file():
    errors.append("Search index missing")
if errors:
    raise SystemExit("\n".join(sorted(set(errors))))
print(f"Checked navigation, links, assets and anchors on {len(pages)} pages.")
