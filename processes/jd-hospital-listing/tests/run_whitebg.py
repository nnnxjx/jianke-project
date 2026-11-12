"""直接对真实接口测试白底图识别：GET 商品接口 → 取 images 数组 → 按序识别白底。

用法:
    .\.venv\Scripts\python.exe tests/run_whitebg.py <商品ID> [输出目录]

不依赖浏览器/page，仅用 requests 拉接口 + PIL 判白底。日志用桩 Runtime 打印到控制台。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.modules.image_tool import ImageTool


class ConsoleRuntime:
    def __init__(self, work: Path):
        self.work = work

    def log(self, event, message, step, level="INFO", **fields):
        extra = " ".join(f"{k}={v}" for k, v in fields.items())
        line = f"[{level}] {event}: {message}"
        if extra:
            line += " | " + extra
        print(line)


def main():
    if len(sys.argv) < 2:
        print("用法: python tests/run_whitebg.py <商品ID> [输出目录]")
        return
    pid = sys.argv[1]
    work = Path(sys.argv[2]) if len(sys.argv) > 2 else (ROOT / "work_test")
    work.mkdir(parents=True, exist_ok=True)
    rt = ConsoleRuntime(work)
    tool = ImageTool(None, rt)
    try:
        out = tool.select_white_bg(pid, work)
        print("\n✅ 选用白底图:", out)
    except Exception as exc:
        print("\n❌ 失败:", type(exc).__name__, exc)


if __name__ == "__main__":
    main()
# -*- coding: utf-8 -*-
