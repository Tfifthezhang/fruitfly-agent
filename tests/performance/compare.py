"""Compare matching offline runs only after checking every result digest."""
import argparse
import json
from pathlib import Path


def read_run(path):
    with path.open(encoding='utf-8') as stream:
        header = stream.readline().strip()
        cases = {}
        for line in stream:
            item = json.loads(line)
            name = item['case']
            if name in cases:
                raise ValueError(f'{path} repeats {name}')
            cases[name] = item
    if not header or not cases:
        raise ValueError(f'{path} contains no benchmark results')
    return header, cases


def compare(before, after):
    settings, baseline = read_run(before)
    current_settings, current = read_run(after)
    if settings != current_settings:
        raise ValueError('Interpreter, platform or benchmark settings differ')
    if baseline.keys() != current.keys():
        raise ValueError(f'Unpaired cases {sorted(baseline.keys() ^ current.keys())}')
    mismatch = [name for name, item in baseline.items()
                if item['result_sha256'] != current[name]['result_sha256']]
    if mismatch:
        raise ValueError(f'Different results for {mismatch}')
    for name, item in baseline.items():
        old, new = item['median_ms'], current[name]['median_ms']
        yield {'case': name, 'before_ms': old, 'after_ms': new,
               'speedup': round(old / new, 3) if new else None,
               'before_peak_bytes': item['peak_bytes'], 'after_peak_bytes': current[name]['peak_bytes']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    args = parser.parse_args()
    try:
        for row in compare(args.before, args.after):
            print(json.dumps(row))
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))
