"""Media references retain session grants and runtime retirement."""
import unittest
from fruitfly_agent.lab.tools.media_resources import MediaResourceView
from fruitfly_agent.lab.tools.resources import ResourceRegistry


class MediaResourceTests(unittest.TestCase):
    def test_grant_check_and_retirement(self):
        registry = ResourceRegistry(scope='session')
        calls = []
        def read(identity):
            calls.append(identity)
            raise ValueError('ungranted')
        view = MediaResourceView(registry, read)
        with self.assertRaisesRegex(ValueError, 'ungranted'):
            registry.read(view.prefix + 'a' * 64)
        self.assertEqual(['sha256:' + 'a' * 64], calls)
        with self.assertRaises(ValueError):
            registry.read(view.prefix + '../secret')
        registry.close()
        with self.assertRaisesRegex(ValueError, 'retired'):
            registry.read(view.prefix + 'a' * 64)
