"""Keep task collaborators independently replaceable."""
import ast
import unittest
from tests.architecture.checks import ROOT, imported_modules


class TaskBoundaryTests(unittest.TestCase):
    def test_task_owners_consume_ports(self):
        lab = ROOT / 'fruitfly_agent/lab'
        management = 'agents.task_management'
        verification = 'agents.verification'
        context = 'context_manager.augmentation.task_context'
        external = 'context_manager.externalization'
        rules = {
            management: (verification, context, external),
            verification: (management + '.service', management + '.methods', context, external),
            context: (management + '.service', management + '.methods', verification),
            external: (management, verification, context),
            'agents.evidence': (management, verification, 'context_manager'),
        }
        for owner, disallowed in rules.items():
            prefix = tuple('fruitfly_agent.lab.' + name for name in disallowed)
            for path in lab.joinpath(*owner.split('.')).rglob('*.py'):
                code = path.read_text(encoding='utf-8')
                package = path.name == '__init__.py'
                parts = path.relative_to(ROOT).with_suffix('').parts
                module = '.'.join(parts[:-1] if package else parts)
                imports = imported_modules(code, module, package)
                with self.subTest(module=module):
                    self.assertFalse([name for name in imports if name.startswith(prefix)])
                    if owner == management:
                        strings = [n.value for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Constant)]
                        self.assertNotIn('verify_progress', strings)
