"""Підготувати відтворювані Parquet-дані та незалежний еталон DPC ЛР4."""

import subprocess
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True)


def main() -> None:
    run("cp", str(ROOT / "dpc/tools/generator"), "spark-master:/tmp/c01-generator")
    run("exec", "-T", "spark-master", "python", "/tmp/c01-generator/generate_history.py",
        "/tmp/c01-generator/spec.c01.large.json", "--out", "/data/c01-lab4")
    temporary = f"/data/c01-lab4/reference-{uuid4().hex}.json"
    run("exec", "-T", "spark-master", "python", "/jobs/report_reference.py",
        "/data/c01-lab4", "--out", temporary)
    run("exec", "-T", "spark-master", "mv", "-f", temporary, "/data/c01-lab4/reference.json")


if __name__ == "__main__":
    main()
