"""A local restore drill for a static directory tree. Uses Python 3.10+."""

import argparse
from collections import Counter
import hashlib
from html import escape
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys


class DrillError(Exception):
    pass


def signature(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        before = os.fstat(handle.fileno())
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
        after = os.fstat(handle.fileno())
    current = path.lstat()

    def stamp(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    if stamp(before) != stamp(after) or stamp(after) != stamp(current):
        raise DrillError(f'File changed while reading: {path.name!r}. Re-run on a static copy.')
    return {'bytes': after.st_size, 'sha256': digest.hexdigest()}


def scan(root):
    if not stat.S_ISDIR(root.lstat().st_mode) or is_link(root):
        raise DrillError('Input root must be a real directory, not a link.')
    files = {}
    unsafe = []
    pending = [root]
    while pending:
        parent = pending.pop()
        for path in parent.iterdir():
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if is_link(path):
                unsafe.append(relative)
            elif stat.S_ISDIR(mode):
                pending.append(path)
            elif stat.S_ISREG(mode) and portable_path(relative):
                files[relative] = signature(path)
            else:
                unsafe.append(relative)
    return files, sorted(unsafe)


def is_link(path):
    info = path.lstat()
    # A Windows directory junction can look like a directory to lstat().
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def portable_path(name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        return False
    if any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in name):
        return False
    parts = PurePosixPath(name)
    return not parts.is_absolute() and parts.as_posix() == name and all(
        part not in ('', '.', '..') for part in name.split('/')
    )


def load_manifest(path):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise DrillError('Manifest contains a duplicate key.')
            result[key] = value
        return result

    data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_keys)
    if (not isinstance(data, dict) or set(data) != {'version', 'files'}
            or type(data['version']) is not int or data['version'] != 1
            or not isinstance(data['files'], dict) or not data['files']):
        raise DrillError('Expected a nonempty version 1 restore manifest.')
    for name, info in data['files'].items():
        if (not portable_path(name) or not isinstance(info, dict) or set(info) != {'bytes', 'sha256'}
                or type(info['bytes']) is not int or info['bytes'] < 0
                or not isinstance(info['sha256'], str)
                or not re.fullmatch(r'[0-9a-f]{64}', info['sha256'])):
            raise DrillError('Manifest contains an invalid file record.')
    return data['files']


LABELS = {'match': 'Match', 'changed': 'Changed', 'missing': 'Missing',
          'extra': 'Extra', 'unsupported': 'Unsupported'}


def compare(expected, actual, unsupported):
    blocked = set(unsupported)
    rows = []
    for name in sorted(expected.keys() | actual.keys() | blocked):
        old, new = expected.get(name), actual.get(name)
        if name in blocked:
            status = 'unsupported'
        elif old is None:
            status = 'extra'
        elif new is None:
            status = 'missing'
        elif old != new:
            status = 'changed'
        else:
            status = 'match'
        rows.append({'path': name, 'status': status, 'baseline': old, 'restored': new})
    rows.sort(key=lambda row: (row['status'] == 'match', row['path']))
    counts = Counter(row['status'] for row in rows)
    return {'result': 'REVIEW' if counts['match'] != len(rows) else 'PASS',
            'counts': {key: counts[key] for key in LABELS}, 'rows': rows}


def report_html(report):
    def size(record):
        return f"{record['bytes']:,}" if record is not None else '&mdash;'

    tiles = ''.join(
        f'<div class="tile"><strong>{report["counts"][key]}</strong><span>{label}</span></div>'
        for key, label in LABELS.items()
    )
    table = ''.join(
        f'<tr><td><code>{escape(row["path"])}</code></td>'
        f'<td><span class="badge s-{row["status"]}">{LABELS[row["status"]]}</span></td>'
        f'<td class="number">{size(row["baseline"])}</td>'
        f'<td class="number">{size(row["restored"])}</td></tr>' for row in report['rows']
    )
    outcome = report['result']
    summary = ('Every inventoried file matched the baseline, and no extra or unsupported entries were found.'
               if outcome == 'PASS' else
               'This restore differs from the baseline. Review the entries below before signing it off.')
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Restore drill result</title><style>
*{{box-sizing:border-box}} body{{margin:0;background:#eef3f7;color:#173046;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:980px;margin:auto;padding:clamp(18px,5vw,48px)}}
.hero{{border-radius:16px;background:#102b40;color:#f1f7fc;padding:clamp(20px,4vw,36px)}}
.eyebrow{{font-size:.75rem;font-weight:750;letter-spacing:.15em;color:#b5d7ea}} h1{{margin:.3rem 0 0;font-size:clamp(1.65rem,5vw,2.6rem);line-height:1.12}}
.hero p{{margin:.75rem 0 0;max-width:66ch;color:#d7e7f2}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px;margin:16px 0 24px}}
.tile{{background:white;border:1px solid #cad7e3;border-radius:10px;padding:12px 14px}}
.tile strong{{display:block;font-size:1.6rem;line-height:1.25}} .tile span{{font-size:.84rem}}
.panel{{border:1px solid #cad7e3;border-radius:12px;background:white;padding:clamp(12px,3vw,22px)}} h2{{margin:0;font-size:1.18rem}}
.panel p,footer{{margin:.25rem 0 .8rem;color:#40576b;font-size:.85rem}}
.scroll{{overflow:auto}} table{{width:100%;min-width:430px;border-collapse:collapse;text-align:left}} th,td{{padding:9px 7px;border-bottom:1px solid #dbe5ec;vertical-align:top}} tr:last-child td{{border-bottom:0}}
.number{{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}} code{{overflow-wrap:anywhere}}
.badge{{display:inline-block;font-weight:700;font-size:.72rem;padding:2px 7px;border-radius:8px;background:#deefe8;color:#14513e}}
.badge:not(.s-match){{background:#ffe8c8;color:#603909}} footer{{margin-top:14px}}
@media(max-width:550px){{
.stats{{grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;margin:12px 0 16px}}
.tile{{padding:7px 8px}} .tile strong{{font-size:1.25rem}} .tile span{{font-size:.74rem}}
table{{min-width:0; font-size:.82rem}} th:first-child{{width:43%}} th,td{{padding-left:4px;padding-right:4px}}
}}
</style></head><body><main><header class="hero"><div class="eyebrow">RESTORE DRILL KIT / FILE INTEGRITY</div>
<h1>Restore drill: {outcome}</h1><p>{summary}</p></header><section class="stats" aria-label="File totals">{tiles}</section>
<section class="panel"><h2>File comparison</h2><p>Differences are listed first. Sizes are in bytes. Equal sizes do not imply equal contents.</p>
<div class="scroll" tabindex="0" role="region" aria-label="File comparison table"><table>
<thead><tr><th scope="col">Relative path</th><th scope="col">Status</th><th scope="col" class="number">Before</th>
<th scope="col" class="number">After</th></tr></thead><tbody>{table}</tbody></table></div></section>
<footer>Compares regular file paths, sizes and SHA-256 digests. It does not verify permissions, empty folders, or whether an application can start.</footer>
</main></body></html>'''


def write_new(path, contents):
    # Never overwrite evidence. Use exclusive creation even after the preflight.
    with path.open('x', encoding='utf-8', newline='\n') as handle:
        handle.write(contents)


def prepare_paths(root, output, manifest=None):
    paths = [path.resolve() for path in output]
    root_path = root.resolve()
    if len(set(paths)) != len(paths) or (manifest and manifest.resolve() in paths):
        raise DrillError('Use distinct report and manifest paths.')
    for original, path in zip(output, paths):
        if path.is_relative_to(root_path):
            raise DrillError('Write output outside the scanned directory.')
        if original.exists() or original.is_symlink():
            raise DrillError(f'Output already exists: {original.name!r}. Choose a new path.')
        if not path.parent.is_dir():
            raise DrillError(f'Output folder does not exist for {original.name!r}.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='cmd', required=True)
    capture = commands.add_parser('capture', help='record a trusted baseline')
    capture.add_argument('baseline', type=Path)
    capture.add_argument('manifest', type=Path)
    verify = commands.add_parser('verify', help='compare a restored copy against the baseline')
    verify.add_argument('restored', type=Path)
    verify.add_argument('manifest', type=Path)
    verify.add_argument('--html', required=True, type=Path)
    verify.add_argument('--json', required=True, type=Path, dest='json_path')
    args = parser.parse_args(argv)
    try:
        if args.cmd == 'capture':
            prepare_paths(args.baseline, [args.manifest])
            files, unsafe = scan(args.baseline)
            if unsafe:
                raise DrillError('Baseline contains unsupported entries: ' + ', '.join(map(repr, unsafe[:5])))
            if not files:
                raise DrillError('Baseline contains no regular files; refusing a vacuous pass.')
            write_new(args.manifest, json.dumps({'version': 1, 'files': files}, sort_keys=True, indent=2) + '\n')
            print(f'Captured {len(files)} files.')
            return 0
        prepare_paths(args.restored, [args.html, args.json_path], args.manifest)
        expected = load_manifest(args.manifest)
        actual, unsafe = scan(args.restored)
        report = compare(expected, actual, unsafe)
        write_new(args.html, report_html(report) + '\n')
        write_new(args.json_path, json.dumps(report, indent=2) + '\n')
        print(report['result'] + ': ' + ', '.join(f'{n} {key}' for key, n in report['counts'].items()))
        return 0 if report['result'] == 'PASS' else 1
    except (OSError, ValueError, DrillError) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
