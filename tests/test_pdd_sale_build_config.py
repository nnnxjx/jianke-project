import ast
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MAIN_FILE = ROOT / "src" / "pdd_sale" / "main.py"
SPEC_FILE = ROOT / "pdd_sale.spec"
BUILD_MANIFEST_FILE = ROOT / "requirements-pdd-sale-build.txt"
BUILD_SCRIPT_FILE = ROOT / "build_pdd_sale.ps1"


def read_main_text() -> str:
    return MAIN_FILE.read_text(encoding="utf-8")


def read_spec_text() -> str:
    return SPEC_FILE.read_text(encoding="utf-8")


def read_build_manifest_lines() -> list[str]:
    return [
        line.strip()
        for line in BUILD_MANIFEST_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def read_build_script_text() -> str:
    return BUILD_SCRIPT_FILE.read_text(encoding="utf-8")


def main_import_statements() -> set[str]:
    tree = ast.parse(read_main_text(), filename=str(MAIN_FILE))
    imports: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imports.add(node.module)

    return imports


def spec_analysis_call() -> ast.Call:
    tree = ast.parse(read_spec_text(), filename=str(SPEC_FILE))

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not isinstance(node.value, ast.Call):
            continue
        if not isinstance(node.value.func, ast.Name):
            continue
        if node.value.func.id == "Analysis":
            return node.value

    raise AssertionError("Could not locate the Analysis() call in pdd_sale.spec")


def spec_exe_call() -> ast.Call:
    tree = ast.parse(read_spec_text(), filename=str(SPEC_FILE))

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not isinstance(node.value, ast.Call):
            continue
        if not isinstance(node.value.func, ast.Name):
            continue
        if node.value.func.id == "EXE":
            return node.value

    raise AssertionError("Could not locate the EXE() call in pdd_sale.spec")


def keyword_value(call: ast.Call, keyword_name: str) -> ast.expr:
    for keyword in call.keywords:
        if keyword.arg == keyword_name:
            return keyword.value

    raise AssertionError(f"Could not locate `{keyword_name}=` in spec call")


def literal_runtime_datas() -> list[tuple[object, ...]]:
    datas_value = keyword_value(spec_analysis_call(), "datas")
    return ast.literal_eval(datas_value)


def test_pdd_sale_main_excludes_packaging_hostile_imports() -> None:
    imports = main_import_statements()

    assert "doctest" not in imports
    assert "numpy.matrixlib.defmatrix" not in imports


def test_pdd_sale_spec_disables_debug_builds() -> None:
    debug_value = keyword_value(spec_exe_call(), "debug")

    assert isinstance(debug_value, ast.Constant)
    assert debug_value.value is False


def test_pdd_sale_spec_keeps_python_archive_enabled() -> None:
    noarchive_value = keyword_value(spec_analysis_call(), "noarchive")

    assert isinstance(noarchive_value, ast.Constant)
    assert noarchive_value.value is False


def test_pdd_sale_spec_does_not_bundle_entire_resources_tree() -> None:
    datas = literal_runtime_datas()

    assert ("resources", "resources") not in datas


def test_pdd_sale_spec_includes_stealth_script_as_runtime_data() -> None:
    datas = literal_runtime_datas()

    assert ("resources/stealth.min.js", "resources") in datas


def test_pdd_sale_spec_keeps_app_icon_out_of_runtime_datas() -> None:
    datas = literal_runtime_datas()

    assert ("resources/icon/pdd.ico", "resources/icon") not in datas


def test_pdd_sale_build_manifest_lists_required_packages() -> None:
    assert read_build_manifest_lines() == [
        "pyinstaller",
        "pandas",
        "openpyxl",
        "selenium",
        "requests",
        "beautifulsoup4",
        "pyautogui",
        "pyperclip",
        "webdriver-manager",
        "undetected-chromedriver",
    ]


def test_build_script_exists_and_uses_uv() -> None:
    assert BUILD_SCRIPT_FILE.exists()

    script = read_build_script_text()

    assert re.search(r"Get-Command\s+uv", script)
    assert re.search(r"uv\s+venv\s+\$VenvPath", script)
    assert re.search(
        r"uv\s+pip\s+install\s+--python\s+\$PythonPath\s+--upgrade\s+-r\s+\$RequirementsPath",
        script,
    )
    assert re.search(r"Push-Location\s+\$Root", script)
    assert re.search(r"--distpath\s+\$DistPath", script)
    assert re.search(r"--workpath\s+\$WorkPath", script)
    assert re.search(r"\$PythonPath\s+-m\s+PyInstaller[\s\S]*\$SpecPath", script)
    assert ".venv-pdd-sale-build" in script
    assert "requirements-pdd-sale-build.txt" in script
    assert "pdd_sale.spec" in script
