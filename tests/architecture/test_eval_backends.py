"""Optional engine dependencies stay out of native Run and sibling adapters."""
import unittest
from tests.architecture.checks import ROOT, imported_modules


class EngineBoundaries(unittest.TestCase):
    def test_upstream_imports_stay_in_owner_and_backends_are_independent(self):
        for package in ('fruitfly_agent', 'fruitfly_eval'):
            for path in (ROOT / package).rglob('*.py'):
                code = path.read_text()
                if not any(key in code for key in ('tau2', 'appworld', 'harbor', 'workbuddy')):
                    continue
                module = '.'.join(path.relative_to(ROOT).with_suffix('').parts)
                for name in imported_modules(code, module, path.name == '__init__.py'):
                    if name.split('.')[0] in {'tau2', 'appworld'}:
                        self.assertTrue(module.startswith('fruitfly_eval.' + name.split('.')[0] + '.'), module)
                    for owner, sibling in (('tau2', 'appworld'), ('appworld', 'tau2')):
                        if module.startswith('fruitfly_eval.' + owner + '.'):
                            self.assertFalse(name.startswith(tuple('fruitfly_eval.' + other
                                for other in ('harbor', 'workbuddy', sibling))), (name, module))
