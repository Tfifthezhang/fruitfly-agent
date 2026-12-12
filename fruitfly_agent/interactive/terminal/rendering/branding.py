"""Static semantic character assets inspired by the project logo."""
from __future__ import annotations

FRUIT_FLY_PARTS = (
    (('limb', '        ╲   ╱        '),),
    (('limb', '       '), ('eye', '◉'), ('gold', ' ▄▄▄ '), ('eye', '◉'), ('limb', '       ')),
    (('wing', '    ╭───'), ('body', '╲███╱'), ('wing', '───╮    ')),
    (('wing', '   ╱  ·  '), ('body', '███'), ('wing', '  ·  ╲   ')),
    (('wing', '   ╲  ╱ '), ('gold', '╱═══╲'), ('wing', ' ╲  ╱   ')),
    (('wing', '    ╰── '), ('gold', '▕═══▏'), ('wing', ' ──╯    ')),
    (('limb', '       ╱ '), ('body', '╲▄╱'), ('limb', ' ╲       ')),
)
FRUIT_FLY_EMBLEM = tuple(''.join(text for _, text in row) for row in FRUIT_FLY_PARTS)
FRUIT_FLY_MINI_EMBLEM = ('  ╲ ╱  ', ' ◉═█═◉ ', '  ╱ ╲  ')
FRUIT_FLY_TINY_EMBLEM = ('╲ ╱', '◉█◉', '╱ ╲')
FRUIT_FLY_ICON = '🪰'
