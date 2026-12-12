"""Audit uv.lock against the advisory database, honouring audit.toml.

Every known vulnerability in any locked package fails, whatever its severity,
unless audit.toml sets it aside until a date no more than three months out.
Once that date passes, the entry fails on its own, named, until it is removed
or renewed with a fresh reason.

Run from the repository's root: uv run --no-project .github/audit.py
"""

import datetime
import subprocess
import sys
import tomllib
from pathlib import Path

ENTRIES = Path(__file__).with_name("audit.toml")
LONGEST = datetime.timedelta(days=92)


def main() -> int:
    today = datetime.date.today()
    entries = tomllib.loads(ENTRIES.read_text(encoding="utf-8")).get("set-aside", [])
    ignore, failed = [], False
    for entry in entries:
        advisory, reason, until = (
            entry.get("id"),
            entry.get("reason"),
            entry.get("until"),
        )
        if not (
            isinstance(advisory, str)
            and isinstance(reason, str)
            and reason.strip()
            and type(until) is datetime.date
        ):
            print(
                f"{ENTRIES.name}: an entry needs an id, a reason and an until date: {entry}"
            )
            failed = True
        elif until < today:
            print(f"{advisory}: set aside until {until}, which has passed")
            failed = True
        elif until - today > LONGEST:
            print(f"{advisory}: set aside until {until}, more than three months out")
            failed = True
        else:
            print(f"{advisory}: set aside until {until}")
            ignore += ["--ignore", advisory]
    audit = ["uv", "audit", "--locked", "--preview-features", "audit-command", *ignore]
    sys.stdout.flush()
    return 1 if subprocess.run(audit, check=False).returncode or failed else 0


if __name__ == "__main__":
    sys.exit(main())
