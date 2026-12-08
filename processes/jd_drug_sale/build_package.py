"""打包独立流程，沿用京东健康极致建品的预检默认配置。"""

import argparse
import ast
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
PRECHECK_SOURCE = ROOT.parent / "jd-health-create-dpage/src/modules/precheck.py"
DEFAULTS_MEMBER = "src/modules/_precheck_defaults.json"


def read_precheck_defaults(source):
    tree = ast.parse(source.read_text(encoding="utf-8-sig"))
    keys_by_function = {
        "_banned_auth": {"BANNED_CHANNEL_USERNAME", "BANNED_CHANNEL_PASSWORD"},
        "_price_headers": {"PRICE_PRECHECK_AUTH"},
    }
    defaults = {}
    for function in tree.body:
        if not isinstance(function, ast.FunctionDef) or function.name not in keys_by_function:
            continue
        keys = keys_by_function[function.name]
        for node in ast.walk(function):
            if (not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute)
                    or not isinstance(node.func.value, ast.Name) or node.func.value.id != "os"
                    or node.func.attr != "getenv" or len(node.args) != 2):
                continue
            name, value = node.args
            if (isinstance(name, ast.Constant) and name.value in keys
                    and isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value):
                defaults[name.value] = value.value
    missing = set().union(*keys_by_function.values()) - defaults.keys()
    if missing:
        raise ValueError(f"京东健康预检默认配置无法同步：{', '.join(sorted(missing))}")
    return defaults


def build_package(output):
    defaults = read_precheck_defaults(PRECHECK_SOURCE)
    files = [ROOT / name for name in (
        "rpa.yaml", "pyproject.toml", "uv.lock", "requirements.lock", ".python-version",
        "README.md", "DESIGN.md", "input.example.json", "schemas/result.json",
    )]
    files.extend((ROOT / "src").rglob("*.py"))
    files.extend((ROOT / "resources/wheels").glob("*.whl"))
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, path.relative_to(ROOT).as_posix())
        member = ZipInfo(DEFAULTS_MEMBER)
        member.compress_type = ZIP_DEFLATED
        archive.writestr(member, json.dumps(defaults, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "package.zip")
    options = parser.parse_args()
    build_package(options.output)
    print(options.output.resolve())
