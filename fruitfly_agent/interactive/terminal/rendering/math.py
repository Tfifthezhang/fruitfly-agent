"""Small terminal math notation with verbatim fallback for unsupported syntax."""
import re
import unicodedata

from markdown_it.rules_block import StateBlock
from markdown_it.rules_inline import StateInline

_INLINE = re.compile(r'\$(?![\s$])([^\n$]*?[^\s$]|[^\s$])\$(?![\d$])')
_FRACTION = re.compile(r'\\frac\{([\w +\-]+)\}\{([\w +\-]+)\}')
_COMMAND = re.compile(r'\\([a-zA-Z]+)')
_POWER = re.compile(r'\^(?:\{([0-9+\-]+)\}|([0-9]))')
_SUPERSCRIPT = str.maketrans('0123456789+-', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻')
_SYMBOLS = {'times': '×', 'cdot': '·', 'pm': '±', 'leq': '≤', 'geq': '≥',
            'infty': '∞', 'neq': '≠'}


def _symbol(match):
    name = match[1]
    if name in _SYMBOLS:
        return _SYMBOLS[name]
    character_case = 'CAPITAL' if name[0].isupper() else 'SMALL'
    try:
        return unicodedata.lookup(f'GREEK {character_case} LETTER {name.upper()}')
    except KeyError:
        return match[0]


def present_formula(content, delimiter):
    text = _FRACTION.sub(lambda match: f'({match[1]})⁄({match[2]})', content.strip())
    text = _COMMAND.sub(_symbol, text)
    text = _POWER.sub(lambda match: (match[1] or match[2]).translate(_SUPERSCRIPT), text)
    if any(character in text for character in '\\{}_^'):
        return delimiter + content + delimiter
    return text


def inline_math(state: StateInline, silent: bool) -> bool:
    if state.src[state.pos] != '$' or (state.pos > 0 and state.src[state.pos - 1] == '$'):
        return False
    match = _INLINE.match(state.src, state.pos, state.posMax)
    if match is None:
        return False
    if not silent:
        state.push('terminal_math_inline', '', 0).content = present_formula(match[1], '$')
    state.pos = match.end()
    return True


def block_math(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    def line(index):
        return state.src[state.bMarks[index] + state.tShift[index]:state.eMarks[index]]
    first = line(start)
    if not first.startswith('$$'):
        return False
    stop = start
    content = first[2:]
    if content.endswith('$$'):
        content = content[:-2]
    elif not content.strip():
        for stop in range(start + 1, end):
            if line(stop).strip() == '$$':
                content = state.getLines(start + 1, stop, state.blkIndent, False)
                break
        else:
            return False
    else:
        return False
    if not silent:
        state.push('terminal_math_block', '', 0).content = present_formula(content, '$$')
        state.line = stop + 1
    return True
