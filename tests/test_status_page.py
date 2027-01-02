import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_status_page  # noqa: E402

NOINDEX = '<meta name="robots" content="noindex">'
LOC = "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"


def listed(page):
    tree = ElementTree.fromstring(build_status_page.sitemap(page).encode())
    return [element.text for element in tree.iter(LOC)]


class StatusPageSitemapTests(unittest.TestCase):
    def test_noindex_page_is_not_listed(self):
        page = build_status_page.render("guide")
        self.assertIn(NOINDEX, page)
        self.assertEqual(listed(page), [])

    def test_page_is_listed_once_it_allows_indexing(self):
        page = build_status_page.render("guide").replace(NOINDEX, "")
        self.assertEqual(listed(page), [build_status_page.URL])


if __name__ == "__main__":
    unittest.main()
