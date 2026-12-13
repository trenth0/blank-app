"""V04-I04: Python environment metadata stays consistent across files."""
import json
import re
import sys
import unittest

from tests.helpers import REPO_ROOT

SUPPORTED = ('3.10', '3.11', '3.12', '3.13')


def read(name):
    return (REPO_ROOT / name).read_text()


class TestEnvironmentConsistency(unittest.TestCase):
    def test_python_versions(self):
        pyproject = read('pyproject.toml')
        self.assertIn('requires-python = ">=3.10"', pyproject)
        self.assertIn(read('.python-version').strip(), SUPPORTED)
        matrix = re.search(r"python-version: \[(.*?)\]", read('.github/workflows/tests.yml')).group(1)
        for version in re.findall(r"'([0-9.]+)'", matrix):
            self.assertIn(version, SUPPORTED)
        self.assertNotIn('3.14', read('.devcontainer/devcontainer.json').split('"image"')[1].split(',')[0])

    def test_dependencies_agree(self):
        requirements = [line.strip() for line in read('requirements.txt').splitlines()
                        if line.strip() and not line.startswith('#')]
        dependencies = re.search(r'dependencies = \[(.*?)\]', read('pyproject.toml'), re.S).group(1)
        core = re.findall(r'"([^"]+)"', dependencies)
        self.assertEqual(requirements, core)
        self.assertEqual(core, ['numpy>=1.26,<3'])

    def test_streamlit_is_optional_dashboard_extra(self):
        pyproject = read('pyproject.toml')
        dependencies = re.search(r'dependencies = \[(.*?)\]', pyproject, re.S).group(1)
        self.assertNotIn('streamlit', dependencies)
        self.assertIn('dashboard = [', pyproject)
        self.assertTrue((REPO_ROOT / 'streamlit_app.py').exists())

    def test_engine_does_not_import_ui_or_numpy_at_top_level(self):
        for module in ('credit_engine/__init__.py', 'model.py'):
            text = read(module)
            self.assertNotIn('streamlit', text)
            self.assertNotIn('import numpy', text)

    def test_every_subpackage_is_packaged(self):
        listed = re.search(r'packages = \[(.*?)\]', read('pyproject.toml'), re.S).group(1)
        listed = set(re.findall(r'"([^"]+)"', listed))
        found = {str(p.parent.relative_to(REPO_ROOT)).replace('/', '.')
                 for p in (REPO_ROOT / 'credit_engine').rglob('__init__.py')}
        self.assertEqual(listed, found)

    def test_running_interpreter_supported(self):
        self.assertIn(f'{sys.version_info.major}.{sys.version_info.minor}', SUPPORTED)


if __name__ == '__main__':
    unittest.main()
