"""Whether what the CI installs with pip is locked, and fits pyproject.toml.

The workflows install from lock files that name each version with its
hashes, .github/requirements/*.txt and .github/floors/floors.txt.  Nothing
else notices when a dependency or a floor changes in pyproject.toml and
not there: the CI would go on testing the old one.
"""

import glob
import os
import re
import tomllib
import unittest

from mcomix.archive import pdf_multi

GITHUB = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), '.github')

#: A requirement's distribution, and the version it is pinned to, if any.
REQUIREMENT = re.compile(r'^([A-Za-z0-9][\w.-]*)(?:==([^\s;\\]+))?',
                         re.MULTILINE)


def read(*parts):
    with open(os.path.join(GITHUB, *parts), encoding='utf-8') as fp:
        return fp.read()


def normalised(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def requirements(text):
    """{distribution: the version it is pinned to, or ''}."""
    return {normalised(name): version
            for name, version in REQUIREMENT.findall(text)}


class CIRequirementsTest(unittest.TestCase):

    def setUp(self):
        with open(os.path.join(os.path.dirname(GITHUB), 'pyproject.toml'),
                  'rb') as fp:
            project = tomllib.load(fp)['project']
        #: {distribution: its floor, or ''} of what MComix runs with.
        self.floors = {}
        for requirement in (project['dependencies']
                            + project['optional-dependencies']['fileformats']):
            name, _, floor = requirement.partition('>=')
            self.floors[normalised(name)] = floor

    def test_every_lock_pins_what_its_source_names(self):
        sources = sorted(glob.glob(os.path.join(GITHUB, '*', '*.in')))
        self.assertGreater(len(sources), 1)
        for source in sources:
            with self.subTest(source=os.path.relpath(source, GITHUB)):
                wanted = requirements(read(source))
                text = read(os.path.splitext(source)[0] + '.txt')
                locked = requirements(text)
                self.assertEqual(set(), set(wanted) - set(locked))
                self.assertNotIn('', locked.values())
                self.assertEqual(
                    {name: version for name, version in wanted.items()
                     if version},
                    {name: locked[name] for name, version in wanted.items()
                     if version})
                self.assertGreaterEqual(text.count('--hash=sha256:'),
                                        len(locked))

    def test_the_tests_run_with_every_dependency(self):
        named = requirements(read('requirements', 'tests.in'))
        self.assertEqual(set(), set(self.floors) - set(named))

    def test_the_floors_job_installs_the_floors(self):
        """For PDF, the oldest PyMuPDF the reader takes, not the
        pymupdf-lite pip installs: distributions ship PyMuPDF."""
        del self.floors['pymupdf-lite']
        self.floors['pymupdf'] = pdf_multi.PYMUPDF_VERSION_REQUIRED
        named = requirements(read('floors', 'floors.in'))
        self.assertEqual(self.floors,
                         {name: named.get(name) for name in self.floors})

    def test_the_workflows_install_from_locks_alone(self):
        installs = []
        for path in sorted(glob.glob(
                os.path.join(GITHUB, 'workflows', '*.yml'))):
            for line in read(path).splitlines():
                if ' -m pip install ' in line:
                    installs.append('%s: %s' % (os.path.basename(path),
                                                line.strip()))
        self.assertGreater(len(installs), 1)
        self.assertEqual(
            [], [line for line in installs
                 if '--require-hashes -r .github/' not in line
                 and not line.endswith(' --no-deps --no-build-isolation -e .')])


if __name__ == '__main__':
    unittest.main()
