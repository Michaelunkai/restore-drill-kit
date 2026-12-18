# Restore Drill Kit

**Did the files actually come back?** A local Python tool for checking a file restore against a known-good baseline. It produces an HTML report someone can review and a JSON report a scheduled check can read. It uses the Python standard library and does not need an internet connection.

![Synthetic restore review: one changed file, one missing file, one extra file, and two matching files](sample-report.png)

## Try a restore drill in one minute

With Python 3.10 or newer, run this in the repository directory (`python3` on many Unix setups, `py -3` on Windows if `python` isn't available):

```console
python demo.py restore-demo
python -m unittest discover -v
```

`restore-demo` must not exist. The demo generates four fictional office files, checks an intact copy, then removes a file, adds a file and changes a spreadsheet export without changing its size. It creates both `pass.html` and `review.html` (open them in any browser), plus the matching JSON reports.

```text
Captured 4 files.
PASS: 4 match, 0 changed, 0 missing, 0 extra, 0 unsupported
REVIEW: 2 match, 1 changed, 1 missing, 1 extra, 0 unsupported
```

## Use it on a real drill

1. Take a trusted, stable baseline copy. Capture its manifest and store it somewhere separate from the files being backed up. Protect it against editing: an untrusted baseline cannot prove a restore is good.
2. Restore the **same backup generation** into a separate, inactive directory. Do not compare a weeks-old restore to today's live files.
3. Verify the restored directory against the manifest. Keep the report with the drill record; investigate each difference before signing off.

```console
python restore_drill.py capture ./baseline ./baseline.json
python restore_drill.py verify ./restored ./baseline.json --html ./restore-check.html --json ./restore-check.json
```

The arguments in this example are placeholders for local folders. Outputs must be new paths outside the scanned folder. The script does not change either input tree. Reports contain relative filenames, sizes and (in JSON) SHA-256 hashes; handle them as internal records when real filenames are sensitive.

| Verify exit | Result | What it means |
|---:|---|---|
| `0` | `PASS` | All regular files match their original paths and bytes, with no unexpected or unsupported entries. |
| `1` | `REVIEW` | At least one file is changed, missing, unexpected, or unsupported. Both reports are written. |
| `2` | Error | The check could not complete, for example because the manifest is invalid, a file is unreadable, or an output already exists. Do not count the restore as verified. If writing fails midway, disregard leftover report files. |

## What the result covers

- Files are read in chunks. A matching size alone is never enough: the verifier checks the SHA-256 digest as well.
- Capture rejects a baseline with no regular files. Links and special entries are not counted as regular files; capture rejects them and verification flags them. Scan only trusted, static copies. This is not a sandbox and cannot validate a tree another process is changing during the scan.
- The comparison is case-sensitive by relative path. It does not check empty folders, permissions, timestamps, ownership or backup settings. It does not repair files, authenticate the manifest or prove an application will start. Check those separately if your restore plan depends on them.
- The automated suite runs the actual command against fresh temporary directories and checks the exit codes and output, including empty baselines, hidden changes, missing files, links, malformed manifests, repeatability and overwrite protection.

Standalone portfolio demo with generated sample files, not a customer deployment. [Automation services](https://fedorovsky-automation.pages.dev)
