import subprocess
import sys
from pathlib import Path


def test_script_directory_does_not_shadow_stdlib_selectors() -> None:
    script_directory = Path(__file__).parents[1] / "src" / "jd_drug_sale"
    code = (
        "import sys; "
        f"sys.path.insert(0, {str(script_directory)!r}); "
        "import selectors; "
        "assert hasattr(selectors, 'DefaultSelector'), selectors.__file__; "
        "from selenium.webdriver.support import expected_conditions"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
