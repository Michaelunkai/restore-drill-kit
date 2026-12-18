"""Run both sides of the drill against generated, fictional office files."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='a new directory for the demo')
    root = parser.parse_args().output
    try:
        root.mkdir()
    except OSError as error:
        parser.error(f"cannot create a new demo directory: {error}")
    baseline = root / 'baseline'
    (baseline / 'operations').mkdir(parents=True)
    (baseline / 'office').mkdir()
    for name, contents in {
        'operations/stock.csv': 'sku,quantity\nA17,12\nB32,8\n',
        'operations/checklist.txt': 'Inspect cartons\nCount stock\n',
        'office/opening-hours.txt': 'Mon-Fri 09:00-17:00\n',
        'office/contact-card.txt': 'Example Warehouse\nFront desk\n',
    }.items():
        (baseline / name).write_bytes(contents.encode('ascii'))
    restored = root / 'restored'
    shutil.copytree(baseline, restored)
    tool = Path(__file__).with_name('restore_drill.py')
    manifest = root / 'manifest.json'
    subprocess.run([sys.executable, str(tool), 'capture', str(baseline), str(manifest)], check=True)

    def verify(label, expected):
        code = subprocess.run([sys.executable, str(tool), 'verify', str(restored), str(manifest),
                               '--html', str(root / f'{label}.html'),
                               '--json', str(root / f'{label}.json')]).returncode
        if code != expected:
            raise SystemExit(f'{label}: wanted exit {expected}, got {code}')

    verify('pass', 0)
    (restored / 'office/opening-hours.txt').unlink()
    # This changes the digest without changing the size.
    (restored / 'operations/stock.csv').write_bytes(b'sku,quantity\nA17,21\nB32,8\n')
    (restored / 'operations/import-note.txt').write_bytes(b'Unexpected file from an old restore.\n')
    verify('review', 1)
    print('Open pass.html and review.html in the new demo directory.')


if __name__ == '__main__':
    main()
