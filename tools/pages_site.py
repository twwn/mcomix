#!/usr/bin/env python3
"""Stage the manual for GitHub Pages, as .github/workflows/pages.yml runs it.

    python3 tools/pages_site.py <site folder> <base path>

Copies README.md (the front page), docs/ and the other pages they link
to into <site folder>, each at the path it has in the repository, and
writes the _config.yml Jekyll builds it with: the just-the-docs theme,
fetched from GitHub at the commit THEME names.

The files in the repository stay plain GitHub Markdown.  What the theme
needs is added to the copies only:

- a front matter with the page's title, its first "# " heading unless
  TITLES names another, and its place in the sidebar: the front page,
  the manual's index, the pages in the order docs/README.md links them,
  then LATER.  A page of docs/ the index does not link stops the
  staging, as does a page without a heading;
- on a page of docs/ with CONTENTS_FROM or more "## " sections, a
  folded list of them under its heading;
- GitHub's alerts ("> [!NOTE]"), which Jekyll would print as they
  are, as the theme's callouts;
- a link to one of the site's pages on GitHub, as README.md writes them
  for PyPI, as a link within the site;
- for a README.md, the address of its folder.
"""

import os
import re
import shutil
import sys

#: just-the-docs v0.12.0.
THEME = 'just-the-docs/just-the-docs@2ed4c0af735e95af5c0dcf7a605b07d903005b4e'

#: Titles that are not the page's heading: the ChangeLog's is the
#: latest release's.
TITLES = {'README.md': 'Home', 'docs/README.md': 'Manual',
          'ChangeLog.md': 'ChangeLog'}

#: The pages after the manual's, in this order.
LATER = ('ChangeLog.md', 'CONTRIBUTING.md', 'SECURITY.md')

#: Pages copied but kept out of the sidebar: they describe files.
UNLISTED = ('artwork/README.md', 'docs/images/README.md')

#: The other files the site serves: what the pages link to, the icon
#: for the sidebar and the browser's tab, and the picture a link to the
#: site shows in a chat or a post.
FILES = {'COPYING': 'COPYING', 'mcomix/images/mcomix.ico': 'favicon.ico',
         'share/icons/hicolor/scalable/apps/mcomix.svg': 'assets/mcomix.svg',
         'artwork/social-preview.png': 'assets/social-preview.png'}

#: GitHub's alerts and the just-the-docs callout each becomes.
ALERTS = {'NOTE': 'note', 'TIP': 'tip', 'IMPORTANT': 'important',
          'WARNING': 'warning', 'CAUTION': 'caution'}

#: The dark colours wherever the desktop asks for them: a stylesheet
#: built like the theme's own, which overrides the light one rule for
#: rule.
HEAD = '''<link rel="stylesheet" media="(prefers-color-scheme: dark)"
      href="{{ '/assets/css/just-the-docs-black.css' | relative_url }}">
'''

#: The dark colours: the theme's dark scheme on black rather than its
#: grey, as an OLED screen and a reader's dark desktop want them.
BLACK = '''@import "./color_schemes/dark";

$body-background-color: #000;
$sidebar-color: #000;
$feedback-color: #0a0a0a;
$code-background-color: #111;
$table-background-color: #111;
$search-background-color: #111;
$base-button-color: #1c1c1c;
$border-color: #2c2c2c;
'''

#: The stylesheet of that scheme, built as the theme builds its own.
BLACK_CSS = '''---
---
{% include css/just-the-docs.scss.liquid color_scheme="black" %}
'''

#: The sidebar's heading: the icon beside the name.  The theme's own
#: logo setting would show the icon in place of the name.
TITLE = '''<img src="{{ '/assets/mcomix.svg' | relative_url }}" alt=""
     width="32" height="32" style="margin-right: 0.5rem">{{ site.title }}
'''

#: Pages with this many sections or more get a list of them.
CONTENTS_FROM = 4

CONTENTS = '''{: .no_toc }

<details markdown="block">
<summary>On this page</summary>

- Contents
{:toc}
</details>
'''

CONFIG = '''title: MComix
description: A comic and manga reader for Linux and Windows, built on GTK 4.
remote_theme: {theme}
plugins:
  - jekyll-remote-theme
baseurl: "{base}"
favicon_ico: favicon.ico
search_enabled: true
heading_anchors: true
enable_copy_code_button: true
back_to_top: true
back_to_top_text: Back to top
aux_links:
  MComix on GitHub:
    - https://github.com/twwn/mcomix
gh_edit_link: true
gh_edit_link_text: Edit this page on GitHub
gh_edit_repository: https://github.com/twwn/mcomix
gh_edit_branch: main
gh_edit_view_mode: edit
footer_content: MComix is free software, under the GNU General Public License, version 2 or later.
callouts:
  note:
    title: Note
    color: blue
  tip:
    title: Tip
    color: green
  important:
    title: Important
    color: purple
  warning:
    title: Warning
    color: yellow
  caution:
    title: Caution
    color: red
defaults:
  - scope:
      path: ""
    values:
      image: /assets/social-preview.png
kramdown:
  toc_levels: 2..2
'''


def manual_order(index: str) -> list[str]:
    """The pages of docs/ in the order the index <index> links them."""
    order: list[str] = []
    for name in re.findall(r'\]\(([\w-]+\.md)[)#]', index):
        if name not in order:
            order.append(name)
    return order


def heading(text: str, path: str) -> str:
    """The first "# " heading of the page <text>, read from <path>."""
    found = re.search(r'^# (.+)$', text, re.M)
    if not found:
        raise SystemExit(f'{path}: no "# " heading to title the page')
    return found.group(1).strip()


def front_matter(path: str, title: str, order: int | None) -> str:
    """The front matter of the page <path> called <title>, <order>th in
    the sidebar, or out of it for None."""
    place = 'nav_exclude: true' if order is None else f'nav_order: {order}'
    # A title in double quotes, so that a colon in it stays text.
    quoted = title.replace('\\', '\\\\').replace('"', '\\"')
    lines = [f'title: "{quoted}"', place]
    # GitHub's jekyll-readme-index makes a README its folder's index
    # only while it has no front matter: with one, it would be served
    # as README.html and the folder's address would answer 404.
    if os.path.basename(path) == 'README.md':
        folder = os.path.dirname(path)
        lines.append(f'permalink: /{folder}/' if folder else 'permalink: /')
    return '---\n' + '\n'.join(lines) + '\n---\n'


def site_links(text: str, path: str, staged: set[str]) -> str:
    """<text> of the page <path> with its links to pages of the
    repository on GitHub turned into links within the site, where the
    site carries the page.  README.md links its pages so, because PyPI
    shows it too, where a relative link leads nowhere."""
    def relative(link: re.Match[str]) -> str:
        target = link.group(1)
        if target not in staged:
            return link.group(0)
        return (os.path.relpath(target, os.path.dirname(path) or '.')
                .replace(os.sep, '/') + (link.group(2) or ''))
    return re.sub(r'https://github\.com/twwn/mcomix/blob/main/'
                  r'([\w./-]+\.md)(#[\w-]+)?', relative, text)


def staged(text: str, path: str, title: str, order: int | None,
           staged_pages: set[str]) -> str:
    """The page <text> from <path> as the site carries it."""
    text = site_links(text, path, staged_pages)
    text = re.sub(r'^> \[!([A-Z]+)\]\n',
                  lambda alert: '{: .%s }\n' % ALERTS[alert.group(1)],
                  text, flags=re.M)
    if (path.startswith('docs/')
            and len(re.findall(r'^## ', text, re.M)) >= CONTENTS_FROM):
        text = re.sub(r'^# .+\n', lambda line: line.group(0) + CONTENTS,
                      text, count=1, flags=re.M)
    return front_matter(path, title, order) + text


def pages(root: str) -> list[tuple[str, int | None]]:
    """Each page of the site, from <root>, with its place in the
    sidebar."""
    with open(os.path.join(root, 'docs', 'README.md'), encoding='utf-8') as fp:
        order = manual_order(fp.read())
    found = sorted(name for name in os.listdir(os.path.join(root, 'docs'))
                   if name.endswith('.md') and name != 'README.md')
    missing = sorted(set(found) - set(order))
    if missing:
        raise SystemExit('docs/README.md links no ' + ', '.join(missing))
    listed = (['README.md', 'docs/README.md']
              + [f'docs/{name}' for name in order] + list(LATER))
    placed: list[tuple[str, int | None]] = list(
        zip(listed, range(1, len(listed) + 1)))
    return placed + [(path, None) for path in UNLISTED]


def stage(root: str, site: str, base: str) -> None:
    """Stage the site from the checkout <root> into <site>."""
    shutil.copytree(os.path.join(root, 'docs', 'images'),
                    os.path.join(site, 'docs', 'images'))
    listed = pages(root)
    staged_pages = {path for path, _place in listed}
    for path, place in listed:
        with open(os.path.join(root, path), encoding='utf-8') as fp:
            text = fp.read()
        title = TITLES.get(path) or heading(text, path)
        target = os.path.join(site, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w', encoding='utf-8') as fp:
            fp.write(staged(text, path, title, place, staged_pages))
    for path, name in FILES.items():
        os.makedirs(os.path.dirname(os.path.join(site, name)), exist_ok=True)
        shutil.copyfile(os.path.join(root, path), os.path.join(site, name))
    for name, text in (('_includes/head_custom.html', HEAD),
                       ('_includes/title.html', TITLE),
                       ('_sass/color_schemes/black.scss', BLACK),
                       ('assets/css/just-the-docs-black.scss', BLACK_CSS)):
        os.makedirs(os.path.dirname(os.path.join(site, name)), exist_ok=True)
        with open(os.path.join(site, name), 'w', encoding='utf-8') as fp:
            fp.write(text)
    with open(os.path.join(site, '_config.yml'), 'w', encoding='utf-8') as fp:
        fp.write(CONFIG.format(theme=THEME, base=base))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    stage(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
          sys.argv[1], sys.argv[2])
