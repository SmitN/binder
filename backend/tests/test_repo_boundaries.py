import pathlib

FORBIDDEN_PATTERNS = ["session.query(", "select("]

APP_DIR = pathlib.Path(__file__).parent.parent / "app"
EXCLUDED_FILES = {APP_DIR / "db.py"}


def test_no_raw_queries_outside_repos() -> None:
    violations = []
    for path in APP_DIR.rglob("*.py"):
        if "repos" in path.parts or path in EXCLUDED_FILES:
            continue
        content = path.read_text()
        for pattern in FORBIDDEN_PATTERNS:
            if pattern in content:
                violations.append(f"{path}: contains '{pattern}' — queries must live in app/repos/")
    assert not violations, "\n".join(violations)
