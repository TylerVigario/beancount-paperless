"""Fail unless each dependency is installed at the oldest version allowed.

CI's oldest-dependencies job runs this before the tests, in the same
environment, so the job can't pass while testing something newer than the
lower bound pyproject.toml gives. A resolution can rise above that bound
without anything saying so: from Python 3.11.5 the dev group's Fava, which
needs Beancount 3.2, holds Beancount there, though the dev group isn't
installed.

Run in the environment under test: python .github/oldest.py
"""

import importlib.metadata
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.version import Version

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def main() -> int:
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    wrong = 0
    for requirement in map(Requirement, project["dependencies"]):
        if requirement.marker and not requirement.marker.evaluate():
            continue
        floors = [
            Version(s.version) for s in requirement.specifier if s.operator == ">="
        ]
        if not floors:
            print(f"{requirement.name}: pyproject.toml gives no lower bound to test")
            wrong += 1
            continue
        floor = max(floors)
        installed = Version(importlib.metadata.version(requirement.name))
        if installed == floor:
            print(f"{requirement.name} {installed}, the oldest pyproject.toml allows")
        else:
            print(
                f"{requirement.name} {installed} is installed; the oldest pyproject.toml allows is {floor}"
            )
            wrong += 1
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
