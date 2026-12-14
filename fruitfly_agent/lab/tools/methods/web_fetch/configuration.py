"""Typed owner settings derived from the registered fetch defaults."""
from dataclasses import dataclass, field
from fruitfly_agent.runtime_spec.documents import parameter_default


def default(name):
    return parameter_default(__package__, 'defaults.yaml', 'settings.' + name)


@dataclass(frozen=True)
class MediaSettings:
    media_backend: str = field(default_factory=lambda: default('media_backend'))
    media_max_response_bytes: int = field(default_factory=lambda: default('media_max_response_bytes'))
    resource_max_bytes: int = field(default_factory=lambda: default('resource_max_bytes'))
    media_cache_entries: int = field(default_factory=lambda: default('media_cache_entries'))
    max_media_items: int = field(default_factory=lambda: default('max_media_items'))

    def __post_init__(self):
        if not isinstance(self.media_backend, str) or not self.media_backend:
            raise ValueError('media_backend must name a registered media service')
        for name, low, high in (('resource_max_bytes', 1, 2**31), ('media_max_response_bytes', 1, 10_000_000),
                                ('media_cache_entries', 0, 16), ('max_media_items', 1, 100)):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f'{name} must be an integer from {low} to {high}')
