from __future__ import annotations

import argparse
import json
import os
import sys
import time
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

from pdd_sale.base_flow import BasePDDSaleFlow
from pdd_sale.login import LoginError, LoginSettings, ensure_logged_in
from common.utils.driver import undriver_detection
from common.utils.result import ResultWriter


class PddSale(BasePDDSaleFlow):
    def __init__(self, excel_path: Path, wait_login_seconds: int = 120, result_excel: Path | None = None,
                 result_writer=None, login_settings: LoginSettings | None = None):
        self._input_excel = excel_path
        self.wait_login_seconds = wait_login_seconds
        self.login_settings = login_settings or LoginSettings()
        self.result_excel = result_excel or excel_path
        self.row_results: list[dict[str, str]] = []
        self.result_writer = result_writer
        self._record_started = None
        self._record_row = None
        super().__init__()

    def _record(self, row, index, status, error_code=None, message=None):
        if self.result_writer is None:
            return
        product_id = str(row.get("产品ID", "")) if hasattr(row, "get") else ""
        duration_ms = round((time.monotonic() - self._record_started) * 1000) if self._record_started is not None else 0
        self.result_writer.record(product_id, int(index) + 1, status,
                                  error_code=error_code, message=message,
                                  duration_ms=duration_ms)

    def save_results(self, dfs):
        dfs.to_excel(self.result_excel, index=False)
        dfs.to_excel(self._input_excel, index=False)

    def _create_browser(self):
        return undriver_detection(userdata=self.login_settings.profile_name())

    def start(self):
        from common.service.banned_channel import BannedChannelPreflight, product_code_from_row
        from common.service.price_precheck import check_one_product, get_shared_client
        import pandas as pd

        # 运行环境未注入时使用内置默认账号，不中断流程；
        # 若注入了同名变量则以运行环境为准。
        os.environ.setdefault("BANNED_CHANNEL_USERNAME", "mall_app")
        os.environ.setdefault("BANNED_CHANNEL_PASSWORD", "JKapp.123")
        os.environ.setdefault("PDD_PRICE_PRECHECK_USERNAME", "ofc_app")
        os.environ.setdefault("PDD_PRICE_PRECHECK_PASSWORD", "f9b2b1dcd9c928de")

        dfs = pd.read_excel(self._input_excel, dtype=str, header=0)
        if "结果" not in dfs.columns:
            dfs["结果"] = ""
        self.max_spec_num = max(
            [int(parts[1]) for col in dfs.columns if len(parts := col.split(".")) == 2 and parts[1].isdigit()] or [1]
        )
        shop_name = ensure_logged_in(self.browser, self.login_settings, self.wait_login_seconds)
        self.banned_preflight = BannedChannelPreflight("pdd", shop_name, client=get_shared_client())
        failed = False
        for index, row in dfs.iterrows():
            if pd.notna(row["结果"]) and str(row["结果"]) not in ("", "nan"):
                continue
            self._record_started = time.monotonic()
            status = "FAILED"
            error_code = "PROCESS_FAILED"
            try:
                decision = self.banned_preflight.check(product_code_from_row(row, "产品ID"))
                if not decision.allowed:
                    message = decision.message
                    failed = True
                    status = "BLOCKED"
                    error_code = "BANNED_BLOCKED"
                else:
                    passed, message = check_one_product(
                        row, platform="pdd", shop_name=self.banned_preflight.shop_name, channel_code=None
                    )
                    if not passed:
                        failed = True
                        status = "BLOCKED"
                        error_code = "PRICE_BLOCKED"
                    else:
                        passed = self.process_single_product(index, row)
                        message = "上传成功" if passed else self.error_message or "系统错误"
                        if passed:
                            status = "SUCCEEDED"
                            error_code = None
                        else:
                            failed = True
                dfs.at[index, "结果"] = message if message == "上传成功" else f"上传失败,{message}"
            except Exception as exc:
                failed = True
                message = f"上传失败,系统错误: {exc}"
                dfs.at[index, "结果"] = message
            self.save_results(dfs)
            self.row_results.append({"productId": str(row.get("产品ID", "")), "status": str(dfs.at[index, "结果"])})
            self._record(row, index, status, error_code=error_code, message=str(dfs.at[index, "结果"]))
        if failed:
            error = RuntimeError("一个或多个商品处理失败，详情见结果工作簿")
            error.rows_recorded = True
            raise error


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="拼多多旧流程独立环境入口")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    args = parser.parse_args(argv)
    input_file = args.input or os.getenv("RPA_INPUT_FILE")
    if not input_file:
        input_file = str(ROOT / "input.example.json")
    browser = None
    flow = None
    result_writer = None
    try:
        input_json = Path(input_file).resolve()
        inputs = json.loads(input_json.read_text(encoding="utf-8-sig"))
        excel_path = inputs.get("excelPath")
        if not excel_path:
            # 兜底：没有任何配置时，依次在脚本/可执行文件同级、流程包根、仓库根、cwd 下找 data/pdd.xlsx
            _base = (
                Path(sys.executable).resolve().parent
                if getattr(sys, "frozen", False)
                else Path(__file__).resolve().parent
            )
            _candidates = [
                _base / "data" / "pdd.xlsx",
                _base.parent / "data" / "pdd.xlsx",
                _base.parents[2] / "data" / "pdd.xlsx",
                Path.cwd() / "data" / "pdd.xlsx",
            ]
            for _candidate in _candidates:
                if _candidate.is_file():
                    excel_path = str(_candidate)
                    break
        if not excel_path:
            raise ValueError("缺少 excelPath 参数")
        wait_login_seconds = inputs.get("waitLoginSeconds", 120)
        if isinstance(wait_login_seconds, bool) or not isinstance(wait_login_seconds, int):
            raise ValueError("waitLoginSeconds 须为整数")
        if not 30 <= wait_login_seconds <= 3600:
            raise ValueError("waitLoginSeconds 须在 30 到 3600 秒之间")
        source = Path(excel_path).resolve()
        if not source.is_file() or source.suffix.lower() not in {".xlsx", ".xls"}:
            raise ValueError("excelPath 须指向存在的 .xlsx 或 .xls 文件")
        work_dir = Path(inputs.get("workDir") or input_json.parent / "pdd-work").resolve()
        work_dir.mkdir(parents=True, exist_ok=True)
        output = work_dir / f"{source.stem}-result{source.suffix}"
        result_output = Path(args.output or os.getenv("RPA_OUTPUT_FILE")
                             or work_dir / f"{source.stem}-result.json").resolve()
        result_writer = ResultWriter(result_output)
        os.chdir(work_dir)
        flow = PddSale(source, wait_login_seconds=wait_login_seconds, result_excel=output,
                       result_writer=result_writer, login_settings=LoginSettings.from_input(inputs))
        browser = flow.browser
        flow.start()
        result = result_writer.flush(error="PROCESS_FAILED" if flow.error_message else None)
        return 0 if result["status"] == "SUCCEEDED" else 1
    except Exception as exc:
        if result_writer is not None:
            # 商品行失败在 start() 内已逐行 record；这里只兜底启动/输入阶段异常。
            if isinstance(exc, LoginError):
                result_writer.flush(error=exc.code)
            else:
                result_writer.flush(error=None if getattr(exc, "rows_recorded", False) else "INPUT_INVALID")
        print(f"流程失败: {exc}", file=sys.stderr)
        return 1
    finally:
        active_browser = getattr(flow, "browser", None) or browser
        if active_browser is not None:
            try:
                active_browser.quit()
            except (AttributeError, OSError, RuntimeError):
                pass


if __name__ == "__main__":
    raise SystemExit(main())
