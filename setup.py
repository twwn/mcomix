"""Compiles the translation catalogues into the build.

Everything else about the build is in pyproject.toml.  Git carries each
catalogue as a .po file alone; the wheel carries the .mo gettext reads
instead, compiled by mcomix/catalogues.py, which is loaded by path
because MComix is not installed yet when this runs.
"""

import glob
import importlib.util
import os

from setuptools import setup
from setuptools.command.build_py import build_py

HERE = os.path.dirname(os.path.abspath(__file__))


def _catalogues():
    spec = importlib.util.spec_from_file_location(
        'mcomix_catalogues', os.path.join(HERE, 'mcomix', 'catalogues.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BuildPy(build_py):

    """Writes mcomix/messages/<lang>/LC_MESSAGES/mcomix.mo into the build
    for every .po beside it.  An editable install reads the .po
    instead, as a checkout does."""

    def _sources(self):
        return sorted(glob.glob(os.path.join(
            HERE, 'mcomix', 'messages', '*', 'LC_MESSAGES', '*.po')))

    def _target(self, source):
        relative = os.path.relpath(source, HERE)[:-len('.po')] + '.mo'
        return os.path.join(self.build_lib, relative)

    def run(self):
        super().run()
        if self.editable_mode:
            return
        catalogues = _catalogues()
        for source in self._sources():
            target = self._target(source)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, 'wb') as compiled:
                compiled.write(catalogues.compile_po(source))

    def get_outputs(self, include_bytecode=True):
        return (super().get_outputs(include_bytecode)
                + [self._target(source) for source in self._sources()])


setup(cmdclass={'build_py': BuildPy})
