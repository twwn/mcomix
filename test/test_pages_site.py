"""tools/pages_site.py: the manual staged for GitHub Pages."""

import os
import re
import shutil

from test import MComixTest
from tools import pages_site

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def front_matter(path: str) -> dict[str, str]:
    """The keys of the front matter the staged page <path> opens with."""
    with open(path, encoding='utf-8') as fp:
        text = fp.read()
    found = re.match(r'---\n(.*?)\n---\n', text, re.S)
    assert found, path
    return dict(line.split(': ', 1) for line in found.group(1).splitlines())


class PagesSiteTest(MComixTest):

    def stage(self, root: str = ROOT) -> str:
        site = os.path.join(self.tmp_dir, 'site')
        pages_site.stage(root, site, '/mcomix')
        return site

    def test_every_page_of_the_manual_is_in_the_sidebar_in_the_index_order(
            self) -> None:
        site = self.stage()
        with open(os.path.join(ROOT, 'docs', 'README.md'),
                  encoding='utf-8') as fp:
            order = pages_site.manual_order(fp.read())
        places = [int(front_matter(os.path.join(site, 'docs', name))
                      ['nav_order']) for name in order]
        self.assertEqual(sorted(places), places)
        self.assertEqual(
            sorted(name for name in os.listdir(os.path.join(ROOT, 'docs'))
                   if name.endswith('.md') and name != 'README.md'),
            sorted(order))
        # Each title is the page's own heading.
        self.assertEqual('"Free up space"', front_matter(
            os.path.join(site, 'docs', 'free-up-space.md'))['title'])

    def test_the_site_holds_the_files_its_pages_link_to(self) -> None:
        site = self.stage()
        for path in ('README.md', 'COPYING', 'favicon.ico', 'ChangeLog.md',
                     'artwork/README.md', 'docs/images/mcomix-mainwindow.png'):
            with self.subTest(path):
                self.assertTrue(os.path.isfile(os.path.join(site, path)))
        self.assertEqual('true', front_matter(
            os.path.join(site, 'docs', 'images', 'README.md'))['nav_exclude'])
        with open(os.path.join(site, '_config.yml'), encoding='utf-8') as fp:
            config = fp.read()
        self.assertIn(f'remote_theme: {pages_site.THEME}\n', config)
        self.assertIn('baseurl: "/mcomix"\n', config)
        for alert in pages_site.ALERTS.values():
            with self.subTest(alert):
                self.assertIn(f'\n  {alert}:\n    title: ', config)
        for name in ('_includes/head_custom.html', '_includes/title.html',
                     '_sass/color_schemes/black.scss',
                     'assets/css/just-the-docs-black.scss'):
            with self.subTest(name):
                self.assertTrue(os.path.isfile(os.path.join(site, name)))
        for path in ('assets/mcomix.svg', 'assets/social-preview.png'):
            with self.subTest(path):
                self.assertTrue(os.path.isfile(os.path.join(site, path)))

    def test_a_long_page_of_the_manual_lists_its_sections_under_its_heading(
            self) -> None:
        site = self.stage()
        with open(os.path.join(site, 'docs', 'reading.md'),
                  encoding='utf-8') as fp:
            self.assertIn('# Reading\n' + pages_site.CONTENTS, fp.read())
        # A short page and a page outside docs/ go without.
        for path in ('docs/duplicates.md', 'ChangeLog.md'):
            with self.subTest(path), open(os.path.join(site, path),
                                          encoding='utf-8') as fp:
                self.assertNotIn('{:toc}', fp.read())

    def test_githubs_alerts_become_the_themes_callouts(self) -> None:
        self.assertEqual(
            '---\ntitle: "A \\"note\\""\nnav_order: 3\n---\n'
            '# A note\n\n{: .note }\n> Read this.\n',
            pages_site.staged('# A note\n\n> [!NOTE]\n> Read this.\n',
                              'docs/note.md', 'A "note"', 3, set()))

    def test_a_readme_is_served_at_its_folders_address(self) -> None:
        site = self.stage()
        for path, address in (('README.md', '/'), ('docs/README.md', '/docs/'),
                              ('docs/images/README.md', '/docs/images/')):
            with self.subTest(path):
                self.assertEqual(address, front_matter(
                    os.path.join(site, path))['permalink'])
        self.assertNotIn('permalink', front_matter(
            os.path.join(site, 'docs', 'reading.md')))

    def test_links_to_the_sites_pages_on_github_stay_within_the_site(
            self) -> None:
        blob = 'https://github.com/twwn/mcomix/blob/main/'
        text = (f'[a]({blob}docs/reading.md#fit-modes) [b]({blob}ChangeLog.md)'
                f' [c]({blob}mcomix/main.py) [d]({blob}docs/gone.md)')
        staged = {'docs/reading.md', 'ChangeLog.md'}
        self.assertEqual(
            '[a](docs/reading.md#fit-modes) [b](ChangeLog.md)'
            f' [c]({blob}mcomix/main.py) [d]({blob}docs/gone.md)',
            pages_site.site_links(text, 'README.md', staged))
        self.assertEqual('[b](../ChangeLog.md)', pages_site.site_links(
            f'[b]({blob}ChangeLog.md)', 'docs/install.md', staged))
        # The front page as staged links the manual within the site.
        with open(os.path.join(self.stage(), 'README.md'),
                  encoding='utf-8') as fp:
            self.assertIn('](docs/reading.md)', fp.read())

    def copy_of_the_checkout(self) -> str:
        root = os.path.join(self.tmp_dir, 'root')
        for path in ('README.md', 'ChangeLog.md', 'CONTRIBUTING.md',
                     'SECURITY.md', 'COPYING', 'artwork/README.md',
                     'mcomix/images/mcomix.ico'):
            os.makedirs(os.path.dirname(os.path.join(root, path)),
                        exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, path), os.path.join(root, path))
        shutil.copytree(os.path.join(ROOT, 'docs'), os.path.join(root, 'docs'))
        return root

    def test_a_page_the_index_does_not_link_stops_the_staging(self) -> None:
        root = self.copy_of_the_checkout()
        with open(os.path.join(root, 'docs', 'stray.md'), 'w',
                  encoding='utf-8') as fp:
            fp.write('# Stray\n')
        with self.assertRaisesRegex(SystemExit, 'links no stray.md'):
            self.stage(root)

    def test_a_page_without_a_heading_stops_the_staging(self) -> None:
        root = self.copy_of_the_checkout()
        with open(os.path.join(root, 'SECURITY.md'), 'w',
                  encoding='utf-8') as fp:
            fp.write('No heading.\n')
        with self.assertRaisesRegex(SystemExit, 'SECURITY.md: no "# " heading'):
            self.stage(root)
