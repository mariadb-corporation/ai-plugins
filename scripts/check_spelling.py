#!/usr/bin/env python3
#
# Copyright (c) 2026, MariaDB plc.
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License, version 2.0,
# as published by the Free Software Foundation.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See
# the GNU General Public License, version 2.0, for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin St, Fifth Floor, Boston, MA 02110-1301 USA

"""Checks the spelling of the documentation: typos, and American English.

The documentation's style guide asks for American English. This runs
codespell, with its typo dictionary and its British-to-American one, on every
tracked Markdown file: the reference docs in docs-ref/content/ (synced into
mariadb-docs), the DevHub pages in docs/, the skills in additional-skills/,
the README files and the engineering notes.

Not checked:
- the skills vendored into each plugin's skills/ folder by
  scripts/sync-skills.sh. Those from additional-skills/ are checked at their
  source; the others come from mariadb-docs (agent-skills/) and mariadb-shell
  (.claude/skills/), which are fixed there and synced again;
- CHANGELOG.md files, which record what each release said;
- .claude/ and graphify-out/.

Text in a code span (`...`) is not checked: it names something, such as a
status value, that is spelled as the code spells it (`cancelled`).

Usage: scripts/check_spelling.py [--codespell PATH] [FILE ...]
With no FILE, the files above are checked. Exits 1 when a word is flagged.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Real terms that codespell takes for typos.
IGNORE_WORDS = [
    "inout",  # the SQL parameter mode
]

# Code spans, which name things spelled as the code spells them.
IGNORE_REGEX = r"``[^`\n]*``|`[^`\n]*`"

SKIP = (".claude/", "graphify-out/", "node_modules/")

# <harness>/<plugin>/skills/: copies made by scripts/sync-skills.sh.
VENDORED = re.compile(r"^[^/]+/[^/]+/skills/")


def tracked_markdown():
    out = subprocess.run(["git", "ls-files", "*.md"], cwd=REPO, check=True,
                         capture_output=True, text=True).stdout
    return [f for f in out.splitlines()
            if not any(f.startswith(s) or "/" + s in f for s in SKIP)
            and not VENDORED.match(f)
            and os.path.basename(f) != "CHANGELOG.md"]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--codespell", default=shutil.which("codespell"),
                        help="the codespell executable")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    if not args.codespell:
        sys.exit("codespell not found: pip install codespell")

    files = args.files or tracked_markdown()
    command = [args.codespell, "--builtin", "clear,rare,en-GB_to_en-US",
               "--ignore-regex", IGNORE_REGEX]
    if IGNORE_WORDS:
        command += ["--ignore-words-list", ",".join(IGNORE_WORDS)]
    result = subprocess.run(command + files, cwd=REPO, capture_output=True,
                            text=True)
    report = (result.stdout + result.stderr).strip()
    if report:
        print(report)
        print("\nUse American English and fix the typos above; see "
              "scripts/check_spelling.py.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
