"""Check ordinary local Markdown links in current guides, not historical URLs."""
import re
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
LINKS = re.compile(r'\]\(([^)\s]+)\)|(?:href|src)="([^"]+)"')
HEADINGS = re.compile(r'^#{1,6}\s+(.+?)\s*#*$', re.M)


def prose(text):
    # Current guides use fenced code blocks; don't interpret examples as links.
    return re.sub(r'^\s*(`{3,}|~{3,})[^\n]*\n.*?^\s*\1\s*$', '', text, flags=re.M | re.S)


def anchors(text):
    text = prose(text)
    found = set(re.findall(r'<a\s+(?:name|id)="([^"]+)"', text))
    used = set()
    for heading in HEADINGS.findall(text):
        slug = re.sub(r'[^\w\- ]', '', heading.lower()).replace(' ', '-')
        anchor, suffix = slug, 1
        while anchor in used:
            anchor = '{}-{}'.format(slug, suffix)
            suffix += 1
        used.add(anchor)
    return found | used


def broken_links(root, documents):
    for file in documents:
        for match in LINKS.finditer(prose(file.read_text(encoding='utf-8'))):
            destination = next(value for value in match.groups() if value is not None)
            url = urlsplit(destination)
            if url.scheme or url.netloc:
                continue  # no remote requests from regression
            target = (file.parent / unquote(url.path)).resolve() if url.path else file
            try:
                target.relative_to(root)
            except ValueError:
                yield '{}: {} is outside the checkout'.format(file.relative_to(root), destination)
                continue
            if not target.exists():
                yield '{}: missing {}'.format(file.relative_to(root), destination)
            elif url.fragment and target.is_file() and target.suffix.lower() == '.md':
                if unquote(url.fragment) not in anchors(target.read_text(encoding='utf-8')):
                    yield '{}: missing anchor {}'.format(file.relative_to(root), destination)


class DocumentationTests(unittest.TestCase):
    def test_current_guides_and_example_links(self):
        documents = [ROOT / name for name in ('README.md', 'AGENTS.md', 'TODO.md')]
        documents += sorted((ROOT / 'docs').glob('*.md'))
        documents += sorted((ROOT / 'docs' / 'verification').glob('*.md'))
        documents += sorted((ROOT / 'docs' / 'assets').rglob('README.md'))
        documents += sorted((ROOT / 'examples').rglob('README.md'))
        self.assertGreater(len(documents), 20)
        self.assertEqual(list(broken_links(ROOT, documents)), [])

    def test_heading_anchors_and_fenced_examples(self):
        text = '# Example\n## Example\n<a name="manual"></a>\n```sh\n# Not a heading\n```\n'
        self.assertEqual(anchors(text), {'example', 'example-1', 'manual'})
        self.assertNotIn('Not a heading', prose(text))
