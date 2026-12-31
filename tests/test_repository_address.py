"""The deploy workflow, public links and hosting addresses must agree.

GitHub Pages does not redirect after a repository changes owner, and a workflow
guard that names the old owner skips the deployment without an error.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class RepositoryAddressTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pages = read(".github/workflows/pages.yml")
        guards = re.findall(r"github\.repository\s*==\s*'([^']+)'", self.pages)
        self.assertEqual(len(guards), 1, "expected one guarded Pages build")
        self.repository = guards[0]
        owner, name = self.repository.split("/")
        hosting = json.loads(read("hosting.json"))
        self.site = hosting["official"]
        self.origin = self.site.removesuffix(f"/{name}/")
        self.mirror = hosting["mirror"]
        self.expected_mirror = f"https://{owner.lower()}.github.io/{name}/"

    def test_mirror_belongs_to_the_guarded_repository(self) -> None:
        self.assertEqual(self.mirror, self.expected_mirror)

    def test_indexnow_plan_uses_the_published_address(self) -> None:
        for path in (".github/workflows/pages.yml", "docs/SEO-GEO.md"):
            planned = re.findall(r'indexnow\.mjs plan _site "?(https://[^"\s]+)', read(path))
            self.assertEqual(planned, [self.site], path)

    def test_public_links_name_the_guarded_repository(self) -> None:
        for path in ("scripts/build_status_page.py", "README.md"):
            linked = re.findall(r"github\.com/([\w-]+/rerun)\b", read(path))
            self.assertTrue(linked, f"{path}: expected a repository link")
            self.assertEqual(set(linked), {self.repository}, path)

    def test_search_rules_name_the_current_origin(self) -> None:
        origins = re.findall(r"(https://[^/\s`]+)/robots\.txt", read("docs/SEO-GEO.md"))
        self.assertTrue(origins)
        self.assertEqual(set(origins), {self.origin})


if __name__ == "__main__":
    unittest.main()
