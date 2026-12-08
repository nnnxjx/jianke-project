from __future__ import annotations

import argparse
import json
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

from pdd_sale.base_flow import BasePDDSaleFlow
from common.utils.moli import create_moli_browser
from rpa_sdk.shop import current_account


class PddSale(BasePDDSaleFlow):
    def __init__(self, excel_path: Path, wait_login_seconds: int = 120, result_excel: Path | None = None):
        self._input_excel = excel_path
        self.wait_login_seconds = wait_login_seconds
        self.result_excel = result_excel or excel_path
        self.row_results: list[dict[str, str]] = []
        super().__init__()

    def save_results(self, dfs):
        dfs.to_excel(self.result_excel, index=False)
        dfs.to_excel(self._input_excel, index=False)

    def _create_browser(self):
        return create_moli_browser()

    def read_current_shop_account(self):
        """Read the lease-bound account once; local runs may have no platform context."""
        return current_account(required=False)

    def validate_current_shop(self, actual_shop_name):
        account = getattr(self, "current_shop_account", None)
        if account is None:
            return
        from common.service.banned_channel import normalize_shop_name
        if account.platform.casefold() not in {"pdd", "pinduoduo", "拼多多"}:
            raise RuntimeError("当前店铺平台与拼多多流程不一致，停止处理")
        if not account.shop_name:
            raise RuntimeError("当前店铺身份缺少店铺名称，停止处理")
        if normalize_shop_name(actual_shop_name) != normalize_shop_name(account.shop_name):
            raise RuntimeError("当前店铺与登录配置不一致，停止处理")

    def wait_for_login(self):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.common.exceptions import TimeoutException
        from urllib.parse import urlparse

        def merchant_ready(browser):
            url = urlparse(browser.current_url)
            if url.hostname != "mms.pinduoduo.com" or any(
                part in url.path.lower() for part in ("login", "passport")
            ):
                return False
            return bool(browser.find_elements(
                By.XPATH, '//a[contains(@href, "/goods/")]'
            ))

        try:
            WebDriverWait(self.browser, self.wait_login_seconds).until(merchant_ready)
            return True
        except TimeoutException:
            return False

    def start(self):
        from common.service.banned_channel import make_preflight, product_code_from_row
        from common.service.price_precheck import check_one_product, get_shared_client
        import pandas as pd

        if not os.getenv("BANNED_CHANNEL_USERNAME") or not os.getenv("BANNED_CHANNEL_PASSWORD"):
            raise RuntimeError("须通过运行环境配置禁售服务账号")
        if not os.getenv("PDD_PRICE_PRECHECK_USERNAME") or not os.getenv("PDD_PRICE_PRECHECK_PASSWORD"):
            raise RuntimeError("须通过运行环境配置控价服务账号")

        self.current_shop_account = self.read_current_shop_account()

        dfs = pd.read_excel(self._input_excel, dtype=str, header=0)
        if "结果" not in dfs.columns:
            dfs["结果"] = ""
        self.max_spec_num = max(
            [int(parts[1]) for col in dfs.columns if len(parts := col.split(".")) == 2 and parts[1].isdigit()] or [1]
        )
        self.browser.get("https://mms.pinduoduo.com/home")
        if not self.wait_for_login():
            raise RuntimeError("拼多多商家后台未登录或页面加载失败")
        self.banned_preflight = make_preflight(self.browser, "pdd", timeout=30, client=get_shared_client())
        self.validate_current_shop(self.banned_preflight.shop_name)
        failed = False
        for index, row in dfs.iterrows():
            if pd.notna(row["结果"]) and str(row["结果"]) not in ("", "nan"):
                continue
            try:
                decision = self.banned_preflight.check(product_code_from_row(row, "产品ID"))
                if not decision.allowed:
                    message = decision.message
                    failed = True
                else:
                    passed, message = check_one_product(
                        row, platform="pdd", shop_name=self.banned_preflight.shop_name, channel_code=None
                    )
                    if passed:
                        passed = self.process_single_product(index, row)
                        message = "上传成功" if passed else self.error_message or "系统错误"
                    if not passed:
                        failed = True
                dfs.at[index, "结果"] = message if message == "上传成功" else f"上传失败,{message}"
            except Exception as exc:
                failed = True
                dfs.at[index, "结果"] = f"上传失败,系统错误: {exc}"
            self.save_results(dfs)
            self.row_results.append({"productId": str(row.get("产品ID", "")), "status": str(dfs.at[index, "结果"])})
        if failed:
            raise RuntimeError("一个或多个商品处理失败，详情见结果工作簿")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="拼多多 Moli 独立流程入口")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    args = parser.parse_args(argv)
    input_file = args.input or os.getenv("RPA_INPUT_FILE")
    if not input_file:
        input_file = str(ROOT / "input.example.json")
    browser = None
    flow = None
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
        os.chdir(work_dir)
        flow = PddSale(source, wait_login_seconds=wait_login_seconds, result_excel=output)
        browser = flow.browser
        flow.start()
        return 0
    except Exception as exc:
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
