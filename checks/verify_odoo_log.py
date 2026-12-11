"""Fail closed on missing runtime summary or zero tests."""
import re
import sys
from pathlib import Path


def verify(log, exit_code):
    if exit_code != 0:
        raise ValueError("Odoo returned a nonzero exit code")
    summaries = re.findall(
        r"(\d+) (?:failed|failures?),\s*(\d+) error(?:s|\(s\))? (?:of|out of) (\d+) tests?", log
    )
    if not summaries:
        raise ValueError("No Odoo test summary found")
    counts = [tuple(map(int, row)) for row in summaries]
    if any(fail or err for fail, err, _ in counts):
        raise ValueError("Odoo reported test failures/errors")
    if not any(total > 0 for _, _, total in counts):
        raise ValueError("No tests executed")
    if re.search(r"\b(?:ERROR|CRITICAL)\b[^\n]*(?:Failed to load registry|Failed to initialize database)", log):
        raise ValueError("Odoo registry or database initialization failed")
    return max(total for _, _, total in counts)


if __name__ == "__main__":
    try:
        total = verify(Path(sys.argv[1]).read_text(errors="replace"), int(sys.argv[2]))
    except (OSError, ValueError, IndexError) as error:
        sys.exit(str(error))
    print("Runtime test summary verified:", total, "tests")
