"""提取 probe_required_fields.py 里的内嵌 JS 常量，用 node 校验语法。

用途：JS 藏在 Python 三引号字符串里，linter 查不出错，
而手改很容易漏变量定义（实测漏过一次 const r，导致整批 ReferenceError）。
改完 JS 后跑一次本脚本：python check_js.py
"""
import ast
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "probe_required_fields.py"

NAMES = ("KIT_JS", "FIELD_JS", "MARK_JS", "LOCATE_JS",
         "SNAPSHOT_JS", "DIFF_JS", "CLOSE_JS", "COLUMN_JS",
         "PICK_JS", "CLICK_JS")

tree = ast.parse(SRC.read_text(encoding="utf-8"))
vals = {}
for node in ast.walk(tree):
    if (isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in NAMES):
        try:
            vals[node.targets[0].id] = ast.literal_eval(node.value)
        except Exception as exc:  # noqa: BLE001
            print(f"{node.targets[0].id}: literal_eval 失败 {exc}")

if not vals:
    print("未提取到任何 JS 常量")
    sys.exit(1)

print(f"提取到 {len(vals)} 个 JS 常量: {', '.join(vals)}")

try:
    subprocess.run(["node", "--version"], capture_output=True, check=True)
except Exception:  # noqa: BLE001
    print("node 不可用，跳过语法校验（请手动核对变量定义）")
    sys.exit(0)

failed = 0
for name, js in vals.items():
    body = js.replace("__LABEL__", '"x"').replace("__CLICK_ENUM__", "true")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                     encoding="utf-8") as fp:
        # DrissionPage 会把脚本包成 function(){ ... } 执行，这里模拟同样的包裹
        fp.write("function __probe__(){\n" + body + "\n}\n")
        path = fp.name
    result = subprocess.run(["node", "--check", path],
                            capture_output=True, text=True)
    os.unlink(path)
    if result.returncode == 0:
        print(f"  {name}: OK")
    else:
        failed += 1
        print(f"  {name}: 语法错误\n{result.stderr[:600]}")

sys.exit(1 if failed else 0)
