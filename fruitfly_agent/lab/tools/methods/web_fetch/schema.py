"""Complete fetch schema and strict action combinations."""
import re
from fruitfly_agent.core.tool_runtime.schema import validate_tool_arguments
from fruitfly_agent.core.errors import Result
from fruitfly_agent.lab.tools.web.client import WebError


def fetch_schema(max_media_items=100, resource_limit=None):
    properties = {
        'url': {'type': 'string', 'description': 'Known public HTTP(S) source URL.'},
        'action': {'type': 'string', 'enum': ['text', 'extract_media', 'download_image'],
                   'description': 'Operation; omission means text.'},
        'offset': {'type': 'integer', 'minimum': 1, 'description': 'Text only: first extracted line, starting at 1.'},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200, 'description': 'Text only: maximum lines.'},
    }
    properties.update({
            'cursor': {'type': 'string', 'description': 'extract_media only: next_cursor from the same page.'},
            'max_items': {'type': 'integer', 'minimum': 1, 'maximum': max_media_items, 'description': 'extract_media only: requested candidates, within host ceiling.'},
            'source_page_url': {'type': 'string', 'description': 'download_image only: optional source page; association is not independently verified.'},
            'min_long_edge': {'type': 'integer', 'minimum': 0, 'description': 'download_image only: minimum actual longest edge in pixels.'},
        })
    if resource_limit is not None:
        properties['action']['enum'].append('resource')
        properties['action']['description'] += f' Original resources up to {resource_limit} bytes.'
    return {'type': 'object', 'required': ['url'], 'additionalProperties': False, 'properties': properties}


def check_arguments(arguments, *, max_media_items, resource_limit=None):
    if not isinstance(arguments, dict):
        raise WebError('invalid_arguments', 'Provide an argument object.')
    action = arguments.get('action', 'text')
    schema = fetch_schema(max_media_items, resource_limit)
    if action not in schema['properties']['action']['enum']:
        raise WebError('unsupported_action', 'Use an action advertised in the tool schema.')
    allowed = {'url', 'action'} | {
        'text': {'offset', 'limit'},
        'extract_media': {'max_items', 'cursor'},
        'download_image': {'source_page_url', 'min_long_edge'},
        'resource': set(),
    }[action]
    if set(arguments) - allowed or any(value is None for value in arguments.values()):
        raise WebError('invalid_arguments', 'Remove null or unrelated arguments for the selected action.')
    for name in ('offset', 'limit', 'max_items', 'min_long_edge'):
        if name in arguments and type(arguments[name]) is not int:
            raise WebError('invalid_arguments', f'{name} must be an integer.')
    if 'cursor' in arguments and (not isinstance(arguments['cursor'], str)
            or not re.fullmatch(r'[a-f0-9]{64}:[1-9][0-9]{0,6}', arguments['cursor'])):
        raise WebError('invalid_arguments', 'Use next_cursor from an earlier extraction.')
    if 'max_items' in arguments and arguments['max_items'] > max_media_items:
        raise WebError('invalid_arguments', f'max_items exceeds the host ceiling of {max_media_items}.')
    checked = validate_tool_arguments(schema, arguments)
    if not checked.is_ok:
        raise WebError('invalid_arguments', checked.error)
    return checked.unwrap()


def argument_validator(max_media_items, resource_limit=None):
    def validate(arguments):
        try:
            return Result.success(check_arguments(arguments, max_media_items=max_media_items, resource_limit=resource_limit))
        except WebError as exc:
            return Result.failure(str(exc))
    return validate
