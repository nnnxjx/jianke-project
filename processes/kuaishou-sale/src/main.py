"""独立环境下运行的快手 Selenium 商品上架流程。"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
local_env = ROOT / ".env.local"
if local_env.is_file():
    for line in local_env.read_text(encoding="utf-8-sig").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#") or "=" not in entry:
            continue
        name, value = entry.split("=", 1)
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if name and name not in os.environ:
            os.environ[name] = value
sys.path.insert(0, str(SRC))

from kuaishou_sale.main_selenium import KuaishouSaleSelenium
from common.utils import base
from common.utils.driver import Driver, undriver_detection
from common.utils.result import ResultWriter


class KuaishouSale(KuaishouSaleSelenium):
    def __init__(self, excel_file: Path, wait_login_seconds: int, result_excel: Path | None = None,
                 result_writer=None):
        self.excel = str(excel_file)
        self.result_excel = str(result_excel or excel_file)
        self.wait_login_seconds = wait_login_seconds
        self.browser = undriver_detection()
        self.driver = Driver(self.browser)
        self.error_message = ""
        self.current_item_summary = ""
        self.banned_preflight = None
        self._browser_quit = False
        self.result_writer = result_writer

    def save_results(self, df):
        base.writeFiles(self.result_excel, df)
        base.writeFiles(self.excel, df)

    def start(self):
        # 运行环境未注入时使用内置默认账号，不中断流程；
        # 若注入了同名变量则以运行环境为准。
        os.environ.setdefault("BANNED_CHANNEL_USERNAME", "mall_app")
        os.environ.setdefault("BANNED_CHANNEL_PASSWORD", "JKapp.123")
        os.environ.setdefault("PDD_PRICE_PRECHECK_USERNAME", "ofc_app")
        os.environ.setdefault("PDD_PRICE_PRECHECK_PASSWORD", "f9b2b1dcd9c928de")
        super().start()


def load_inputs(args):
    """参数文件定位：显式指定 > 打包态 exe 旁 input.json > 空配置。

    不回退 input.example.json（它只是模板）；无参数时返回空字典，
    由主流程的 data/kuaishou.xlsx 多路径探测兜底。
    """
    input_path = args.input or os.getenv("RPA_INPUT_FILE")
    if input_path:
        path = Path(input_path).resolve()
        if not path.is_file():
            raise ValueError(f"找不到参数文件: {path}")
        inputs = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(inputs, dict):
            raise ValueError("参数须为 JSON 对象")
        return inputs, path

    if getattr(sys, "frozen", False):
        path = Path(sys.executable).resolve().parent / "input.json"
        if path.is_file():
            inputs = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(inputs, dict):
                return inputs, path
    return {}, None


def main(argv=None) -> int:
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="快手商品上架独立环境入口")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    args = parser.parse_args(argv)
    bot = None
    result_writer = None
    try:
        inputs, cfg_path = load_inputs(args)
        # 相对路径基准：有参数文件用其目录，否则用 cwd（对齐 jd-health-create-dpage）
        cfg_dir = cfg_path.parent if cfg_path is not None else Path.cwd()
        for key in ("excelPath", "workDir"):
            val = inputs.get(key)
            if val:
                p = Path(os.path.expandvars(val))
                if not p.is_absolute():
                    p = cfg_dir / p
                inputs[key] = str(p)

        excel_path = inputs.get("excelPath")
        if not excel_path:
            # 兜底：没有任何配置时，依次在脚本/可执行文件同级、流程包根、仓库根、cwd 下找 data/kuaishou.xlsx
            _base = (
                Path(sys.executable).resolve().parent
                if getattr(sys, "frozen", False)
                else Path(__file__).resolve().parent
            )
            _candidates = [
                _base / "data" / "kuaishou.xlsx",
                _base.parent / "data" / "kuaishou.xlsx",
                _base.parents[2] / "data" / "kuaishou.xlsx",
                Path.cwd() / "data" / "kuaishou.xlsx",
            ]
            for _candidate in _candidates:
                if _candidate.is_file():
                    excel_path = str(_candidate)
                    break
        if not excel_path:
            raise ValueError("缺少 excelPath 参数")
        source = Path(excel_path).resolve()
        if not source.is_file() or source.suffix.lower() not in {".xlsx", ".xls"}:
            raise ValueError("excelPath 须指向存在的 .xlsx 或 .xls 文件")
        wait_login_seconds = inputs.get("waitLoginSeconds", 300)
        if isinstance(wait_login_seconds, bool) or not isinstance(wait_login_seconds, int):
            raise ValueError("waitLoginSeconds 须为整数")
        if not 30 <= wait_login_seconds <= 3600:
            raise ValueError("waitLoginSeconds 须在 30 到 3600 秒之间")
        work_dir = Path(inputs.get("workDir") or cfg_dir / "kuaishou-work").resolve()
        work_dir.mkdir(parents=True, exist_ok=True)
        output = work_dir / f"{source.stem}-result{source.suffix}"
        result_output = Path(args.output or os.getenv("RPA_OUTPUT_FILE")
                             or work_dir / f"{source.stem}-result.json").resolve()
        result_writer = ResultWriter(result_output)
        os.chdir(work_dir)
        bot = KuaishouSale(source, wait_login_seconds, result_excel=output,
                           result_writer=result_writer)
        bot.start()
        result = result_writer.flush(error="PROCESS_FAILED" if bot.error_message else None)
        return 0 if result["status"] == "SUCCEEDED" else 1
    except Exception as exc:
        if result_writer is not None:
            result_writer.flush(error="INPUT_INVALID")
        print(f"流程失败: {exc}", file=sys.stderr)
        return 1
    finally:
        browser = getattr(bot, "browser", None)
        if browser is not None and not getattr(bot, "_browser_quit", False):
            try:
                browser.quit()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
