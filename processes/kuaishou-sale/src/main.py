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
from rpa_sdk import profiles
from common.utils.result import ResultWriter
from kuaishou_sale.shops import (
    ShopConfigError,
    cleanup_backups,
    load_shop_config,
    prepare_profile_dir,
    profile_lock,
    resolve_shop,
)


class KuaishouSale(KuaishouSaleSelenium):
    def __init__(self, excel_file: Path, wait_login_seconds: int, result_excel: Path | None = None,
                 result_writer=None, shop_profile=None):
        self.excel = str(excel_file)
        self.result_excel = str(result_excel or excel_file)
        self.wait_login_seconds = wait_login_seconds
        self.shop_profile = shop_profile or self._default_shop_profile()
        self.cache_status = ""
        self.browser = profiles.start_selenium(undriver_detection) if profiles.managed() else undriver_detection(self.shop_profile.profile_dir)
        self.driver = Driver(self.browser)
        self.error_message = ""
        self.error_code = ""
        self.current_item_summary = ""
        self.banned_preflight = None
        self._browser_quit = False
        self.result_writer = result_writer

    def save_results(self, df):
        base.writeFiles(self.result_excel, df)
        base.writeFiles(self.excel, df)

    def start(self):
        # 服务账号优先取运行环境（.env.local 或 Agent 注入的变量）；
        # 未注入时由 banned_channel / price_precheck 各自使用内置联调默认值，
        # 这里不再重复写死凭据（会被 tests/test_package.py 判为凭据外泄）。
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
        inputs = profiles.apply_login_config(inputs)
        frozen = getattr(sys, "frozen", False)
        # 双击运行（无参数文件）时以 exe 所在目录为基准：运营只要把 data 和 exe
        # 放在同一目录即可，不依赖盘符或当前工作目录。
        if cfg_path is not None:
            base_dir = cfg_path.parent
        elif frozen:
            base_dir = Path(sys.executable).resolve().parent
        else:
            base_dir = Path.cwd()
        for key in ("excelPath", "workDir"):
            val = inputs.get(key)
            if val:
                p = Path(os.path.expandvars(val))
                if not p.is_absolute():
                    p = base_dir / p
                inputs[key] = str(p)

        excel_path = inputs.get("excelPath")
        if not excel_path:
            # 兜底：exe/脚本同级的 data/kuaishou.xlsx。
            # 打包态只认 exe 目录与当前目录，避免误命中其它盘上的同名文件。
            if frozen:
                _base = Path(sys.executable).resolve().parent
                _candidates = [
                    _base / "data" / "kuaishou.xlsx",
                    Path.cwd() / "data" / "kuaishou.xlsx",
                ]
            else:
                _base = Path(__file__).resolve().parent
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
        work_dir = Path(inputs.get("workDir") or base_dir / "kuaishou-work").resolve()
        work_dir.mkdir(parents=True, exist_ok=True)
        output = work_dir / f"{source.stem}-result{source.suffix}"
        result_output = Path(args.output or os.getenv("RPA_OUTPUT_FILE")
                             or work_dir / f"{source.stem}-result.json").resolve()
        result_writer = ResultWriter(result_output)
        # 预检：没有待处理行时不要启动浏览器。
        # 否则表现为“浏览器打开、跳一下、立刻关闭”，很容易被误判为闪退。
        try:
            pending_df = base.readFiles(source)
            if "结果" in pending_df.columns:
                pending = int(
                    (~pending_df["结果"].apply(KuaishouSaleSelenium._has_result)).sum()
                )
            else:
                pending = len(pending_df)
        except Exception:
            # Excel 读不出来时交给下面的正式流程报错，保持原有行为
            pending = None
        if pending is not None:
            print(f"[快手] 读取: {source}；待处理 {pending} 行 / 共 {len(pending_df)} 行")
        if pending == 0:
            result_writer.skip(len(pending_df))
            result = result_writer.flush()
            print(
                f"[快手] 没有待处理商品：{len(pending_df)} 行的「结果」列均已填写，"
                f"跳过并退出（未启动浏览器）"
            )
            return 0 if result["status"] == "SUCCEEDED" else 1
        os.chdir(work_dir)
        shop_name = str(inputs.get("shopName") or os.getenv("KS_SHOP_NAME") or "").strip()
        login_phone = str(inputs.get("loginPhone") or inputs.get("phone") or os.getenv("KS_SHOP_PHONE") or "").strip()
        config_path = os.getenv("KS_SHOPS_FILE") or str(ROOT / "shops.json")
        shop_config = load_shop_config(config_path)
        shop_profile = resolve_shop(
            shop_name,
            shop_config,
            phone=login_phone,
            phone_fallback=os.getenv("KS_LOGIN_PHONE", ""),
            role_fallback=os.getenv("KS_LOGIN_ROLE", "staff"),
        )
        managed_spec = profiles.managed()
        if managed_spec:
            from dataclasses import replace
            shop_profile = replace(shop_profile, profile_dir=str(profiles.describe(managed_spec).path))
        else:
            prepare_profile_dir(shop_profile)
        cleanup_backups()
        print(
            f"[快手] 店铺会话: shop={shop_profile.shop_name or '(默认)'} "
            f"phone={shop_profile.phone_masked or '(未配置)'} "
            f"cache={os.path.basename(shop_profile.profile_dir)}"
        )
        import contextlib
        with (contextlib.nullcontext() if managed_spec else profile_lock(shop_profile.profile_dir)):
            bot = KuaishouSale(source, wait_login_seconds, result_excel=output,
                               result_writer=result_writer, shop_profile=shop_profile)
            bot.start()
            result = result_writer.flush(
                error=(bot.error_code or "PROCESS_FAILED") if bot.error_message else None,
                context={
                    "shopName": shop_profile.shop_name,
                    "phoneMasked": shop_profile.phone_masked,
                    "cacheStatus": getattr(bot, "cache_status", "") or "NOT_STARTED",
                },
            )
        return 0 if result["status"] == "SUCCEEDED" else 1
    except ShopConfigError as exc:
        # 店铺没配置、缓存被占用、缓存损坏等：错误码要区分于输入参数错误
        if result_writer is not None:
            result_writer.flush(error=exc.code)
        print(f"流程失败: {exc.message}", file=sys.stderr)
        return 1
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
    _exit_code = main()
    # 双击运行（无参数）时停在最后，避免窗口一闪而过看不到结果或报错
    if getattr(sys, "frozen", False) and len(sys.argv) <= 1:
        try:
            input("运行结束，按回车键退出...")
        except Exception:
            pass
    raise SystemExit(_exit_code)
