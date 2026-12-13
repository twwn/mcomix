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
  TITLES names another, the date of its last commit, and its place in
  the sidebar: the front page, the manual's index, then a page for
  each "## " group of docs/README.md holding the pages it links, in
  its order.  A page of docs/ the index does not link stops the
  staging, as does a page without a heading;
- on the front page, buttons to the latest release and the manual;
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
import subprocess
import sys

#: just-the-docs v0.12.0.
THEME = 'just-the-docs/just-the-docs@2ed4c0af735e95af5c0dcf7a605b07d903005b4e'

#: Titles that are not the page's heading: the ChangeLog's is the
#: latest release's.
TITLES = {'README.md': 'Home', 'docs/README.md': 'Manual',
          'ChangeLog.md': 'ChangeLog'}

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
$link-color: #f8b178;
$btn-primary-color: #8a4f1f;
'''

#: The light colours the theme takes before its own: links in a brown
#: of the MComix icon rather than the theme's purple, dark enough to
#: read on white (5.4:1) and on the sidebar's grey; the dark scheme
#: takes the icon's own orange (11.6:1 on black).  White on the
#: buttons' brown reads at 6.5:1.
SETUP = '''$link-color: #9a5b28;
$btn-primary-color: #8a4f1f;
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

#: The front page's buttons, under its heading and tagline.
BUTTONS = '''
[Download](https://github.com/twwn/mcomix/releases/latest){: .btn .btn-primary .mr-2 }
[Read the manual](docs/){: .btn }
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
last_edit_timestamp: true
last_edit_time_format: "%-d %B %Y"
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


def manual_groups(index: str) -> list[tuple[str, list[str]]]:
    """The "## " groups of the index <index>, each with the pages it
    links, as paths in the repository, in its order."""
    groups: list[tuple[str, list[str]]] = []
    for line in index.splitlines():
        if line.startswith('## '):
            groups.append((line[3:].strip(), []))
            continue
        for up, name in re.findall(r'\]\((\.\./)?([\w-]+\.md)[)#]', line):
            path = name if up else f'docs/{name}'
            if groups and path not in groups[-1][1]:
                groups[-1][1].append(path)
    return groups


def manual_order(index: str) -> list[str]:
    """The pages of docs/ in the order the index <index> links them."""
    return [path.removeprefix('docs/')
            for _group, paths in manual_groups(index)
            for path in paths if path.startswith('docs/')]


def group_page(index: str, title: str) -> str:
    """The text of the page of the index's group <title>: its heading
    and the list of pages the index gives under it."""
    found = re.search(r'^## ' + re.escape(title) + r'\n(.*?)(?=^## |\Z)',
                      index, re.M | re.S)
    assert found, title
    listed = [line for line in found.group(1).splitlines()
              if line.startswith('- ')]
    return f'# {title}\n\n' + '\n'.join(listed) + '\n'


def slug(title: str) -> str:
    """The address within docs/ of the page of the group <title>."""
    return re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')


def is_shallow(root: str) -> bool:
    """Whether the checkout <root> is a shallow clone, whose files would
    all seem last changed by its one commit."""
    try:
        answer = subprocess.run(
            ['git', '-C', root, 'rev-parse', '--is-shallow-repository'],
            capture_output=True, text=True, check=False)
    except OSError:
        return False
    return answer.stdout.strip() == 'true'


def last_modified(root: str, path: str) -> str | None:
    """The date of the last commit that changed <path> in the checkout
    <root>, as YYYY-MM-DD; None outside a git checkout, in a shallow
    clone, or for a file no commit holds.  The author's date, which a
    rebase keeps."""
    if is_shallow(root):
        return None
    try:
        answer = subprocess.run(
            ['git', '-C', root, 'log', '-1', '--format=%as', '--', path],
            capture_output=True, text=True, check=False)
    except OSError:
        return None
    return answer.stdout.strip() or None


def heading(text: str, path: str) -> str:
    """The first "# " heading of the page <text>, read from <path>."""
    found = re.search(r'^# (.+)$', text, re.M)
    if not found:
        raise SystemExit(f'{path}: no "# " heading to title the page')
    return found.group(1).strip()


def quoted(text: str) -> str:
    """<text> in double quotes, so that a colon in it stays text."""
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def front_matter(path: str, title: str, order: int | None,
                 parent: str | None = None,
                 modified: str | None = None) -> str:
    """The front matter of the page <path> called <title>, <order>th in
    the sidebar, or out of it for None, under the page <parent>, last
    changed on <modified>."""
    place = 'nav_exclude: true' if order is None else f'nav_order: {order}'
    lines = [f'title: {quoted(title)}', place]
    if parent is not None:
        lines.append(f'parent: {quoted(parent)}')
    if modified is not None:
        lines.append(f'last_modified_date: {modified}')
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
           staged_pages: set[str], parent: str | None = None,
           modified: str | None = None) -> str:
    """The page <text> from <path> as the site carries it."""
    text = site_links(text, path, staged_pages)
    if path == 'README.md':
        text = re.sub(r'^# .+\n\n.+\n', lambda top: top.group(0) + BUTTONS,
                      text, count=1, flags=re.M)
    text = re.sub(r'^> \[!([A-Z]+)\]\n',
                  lambda alert: '{: .%s }\n' % ALERTS[alert.group(1)],
                  text, flags=re.M)
    if (path.startswith('docs/')
            and len(re.findall(r'^## ', text, re.M)) >= CONTENTS_FROM):
        text = re.sub(r'^# .+\n', lambda line: line.group(0) + CONTENTS,
                      text, count=1, flags=re.M)
    return front_matter(path, title, order, parent, modified) + text


#: Where the front page and the index sit in the sidebar; the index's
#: groups follow them.
TOP = ('README.md', 'docs/README.md')


def pages(root: str) -> list[tuple[str, int | None, str | None]]:
    """Each page of the site, from <root>, with its place in the
    sidebar and the group it sits under there."""
    with open(os.path.join(root, 'docs', 'README.md'), encoding='utf-8') as fp:
        groups = manual_groups(fp.read())
    order = [path.removeprefix('docs/') for _group, paths in groups
             for path in paths if path.startswith('docs/')]
    found = sorted(name for name in os.listdir(os.path.join(root, 'docs'))
                   if name.endswith('.md') and name != 'README.md')
    missing = sorted(set(found) - set(order))
    if missing:
        raise SystemExit('docs/README.md links no ' + ', '.join(missing))
    taken = sorted({f'{slug(group)}.md' for group, _paths in groups} & set(found))
    if taken:
        raise SystemExit('a group of docs/README.md takes the address of '
                         + ', '.join(taken))
    placed: list[tuple[str, int | None, str | None]] = [
        (path, place, None) for place, path in enumerate(TOP, start=1)]
    for group, paths in groups:
        placed += [(path, place, group)
                   for place, path in enumerate(paths, start=1)]
    return placed + [(path, None, None) for path in UNLISTED]


def stage(root: str, site: str, base: str) -> None:
    """Stage the site from the checkout <root> into <site>."""
    shutil.copytree(os.path.join(root, 'docs', 'images'),
                    os.path.join(site, 'docs', 'images'))
    listed = pages(root)
    staged_pages = {path for path, _place, _group in listed}
    for path, place, group in listed:
        with open(os.path.join(root, path), encoding='utf-8') as fp:
            text = fp.read()
        title = TITLES.get(path) or heading(text, path)
        target = os.path.join(site, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w', encoding='utf-8') as fp:
            fp.write(staged(text, path, title, place, staged_pages, group,
                            last_modified(root, path)))
    with open(os.path.join(root, 'docs', 'README.md'), encoding='utf-8') as fp:
        index = fp.read()
    for place, (group, _paths) in enumerate(manual_groups(index),
                                            start=len(TOP) + 1):
        # The group's page lists its pages as the index does; its edit
        # link leads to the index, where the list is written.
        with open(os.path.join(site, 'docs', f'{slug(group)}.md'), 'w',
                  encoding='utf-8') as fp:
            fp.write(f'---\ntitle: {quoted(group)}\nnav_order: {place}\n'
                     'has_children: true\nhas_toc: false\n'
                     f'permalink: /docs/{slug(group)}/\n'
                     'path: docs/README.md\n---\n'
                     + group_page(index, group))
    for path, name in FILES.items():
        os.makedirs(os.path.dirname(os.path.join(site, name)), exist_ok=True)
        shutil.copyfile(os.path.join(root, path), os.path.join(site, name))
    for name, text in (('_includes/head_custom.html', HEAD),
                       ('_includes/title.html', TITLE),
                       ('_sass/color_schemes/black.scss', BLACK),
                       ('_sass/custom/setup.scss', SETUP),
                       ('assets/css/just-the-docs-black.scss', BLACK_CSS)):
        os.makedirs(os.path.dirname(os.path.join(site, name)), exist_ok=True)
        with open(os.path.join(site, name), 'w', encoding='utf-8') as fp:
            fp.write(text)
    with open(os.path.join(site, '_config.yml'), 'w', encoding='utf-8') as fp:
        fp.write(CONFIG.format(theme=THEME, base=base))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    checkout = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if is_shallow(checkout):
        raise SystemExit('A shallow clone dates every page by its one '
                         'commit: check out with fetch-depth 0.')
    stage(checkout, sys.argv[1], sys.argv[2])
