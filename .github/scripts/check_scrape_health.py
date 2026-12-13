import json
import re
import sys
from pathlib import Path

BASELINE_FILE = Path('.github/data/source_baseline.json')
MIN_RATIO = 0.25


def check(log, baseline):
    counts = {}
    for m in re.finditer(r'^(?:Competitor \[(\S+?)\]|(\S+)): (\d+) EE', log, re.M):
        counts[m.group(1) or m.group(2)] = int(m.group(3))

    problems = []
    for name, base in baseline['sources'].items():
        n = counts.get(name)
        if n == None:
            problems.append(f'{name}: no result in log')
        elif n == 0 or n < base * MIN_RATIO:
            problems.append(f'{name}: {n} candidates, baseline {base}')

    errors = len(re.findall(r'\berror\b', log, re.I))
    if errors > baseline['max_error_lines']:
        problems.append(f'{errors} error lines, max {baseline["max_error_lines"]}')
    return problems


def main():
    if len(sys.argv) < 2 or not Path(sys.argv[1]).exists():
        print('scrape log not found')
        sys.exit(1)
    log = Path(sys.argv[1]).read_text()
    baseline = json.loads(BASELINE_FILE.read_text())
    problems = check(log, baseline)
    for p in problems:
        print(f'UNHEALTHY {p}')
    if problems:
        sys.exit(1)
    print(f'All {len(baseline["sources"])} sources healthy')


if __name__ == '__main__':
    main()
