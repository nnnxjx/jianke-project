"""独立环境下运行的抖音 Selenium 商品上架流程。"""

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

from douyin_sale.main import DyShelvesSelenium
from common.utils import base
from common.utils.driver import Driver, undriver_detection
from common.utils.profile import shop_profile_dir
from rpa_sdk import profiles
from rpa_sdk.shop import current_account
from common.utils.result import ResultWriter
from rpa_sdk import OtpClient, RequestsTransport
from selenium.webdriver.support.ui import WebDriverWait


RPA_SERVER_URL = "http://rpa-platform-api.dev.jianke.com"
DOUYIN_OTP_QUEUE_ID = "queue-0262652720fb4522980fbddc3a17d645"
OTP_TIMEOUT_SECONDS = 120


class DouyinSale(DyShelvesSelenium):
    def __init__(self, excel_file: Path, wait_login_seconds: int,
                 result_excel: Path | None = None,
                 result_writer=None,
                 shop_name: str = "",
                 login_mobile: str = "",
                 otp_client=None,
                 otp_queue_id: str = "",
                 otp_timeout_seconds: int = 120,
                 shop_account=None):
        self.shop_name = (shop_name or "").strip()
        self.login_mobile = (login_mobile or "").strip()
        self.otp_client = otp_client
        self.otp_queue_id = otp_queue_id
        self.otp_timeout_seconds = otp_timeout_seconds
        self.shop_account = shop_account
        managed_spec = profiles.managed()
        self.profile_dir = str(profiles.describe(managed_spec).path) if managed_spec else shop_profile_dir(self.shop_name)
        self.excel_file = str(excel_file)
        self.result_excel = str(result_excel or excel_file)
        self.wait_login_seconds = wait_login_seconds
        self.browser = profiles.start_selenium(undriver_detection) if managed_spec else undriver_detection(self.profile_dir)
        self.driver = Driver(self.browser)
        self.wait = WebDriverWait(self.browser, 10)
        self.error_message = ""
        self.error_code = ""
        self.current_item_summary = ""
        self.banned_preflight = None
        self._browser_quit = False
        self.result_writer = result_writer

    def save_results(self, df):
        base.writeFiles(self.result_excel, df)
        base.writeFiles(self.excel_file, df)


def main(argv=None) -> int:
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="抖音商品上架独立环境入口")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    args = parser.parse_args(argv)
    input_file = args.input or os.getenv("RPA_INPUT_FILE") or str(ROOT / "input.example.json")
    bot = None
    result_writer = None
    input_ready = False
    try:
        input_json = Path(input_file).resolve()
        inputs = json.loads(input_json.read_text(encoding="utf-8-sig"))
        shop_account = current_account(required=False)
        # The SDK consumes the credential file. Reuse its input identity
        # validation without trying to read the file a second time.
        os.environ.pop("RPA_SHOP_LOGIN_FILE", None)
        inputs = profiles.apply_login_config(inputs)
        excel_path = inputs.get("excelPath")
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
        work_dir = Path(inputs.get("workDir") or input_json.parent / "douyin-work").resolve()
        work_dir.mkdir(parents=True, exist_ok=True)
        output = work_dir / f"{source.stem}-result{source.suffix}"
        result_output = Path(args.output or os.getenv("RPA_OUTPUT_FILE")
                             or work_dir / f"{source.stem}-result.json").resolve()
        shop_name = str(inputs.get("shopName") or "").strip()
        result_writer = ResultWriter(result_output)
        result_writer.set_context(
            shopName=shop_name or None,
            profileDir=str(profiles.describe(profiles.managed()).path) if profiles.managed() else (os.getenv('DOUYIN_PROFILE_DIR') or "User Data"),
        )
        input_ready = True
        login_mobile = str(inputs.get("loginPhone") or "").strip()
        if not login_mobile:
            login_mobile = os.getenv("DOUYIN_LOGIN_MOBILE", "").strip()
        if shop_account is not None:
            login_mobile = shop_account.login_phone.strip() if shop_account.login_method == "SMS" else ""
            if shop_account.otp_channel_id and shop_account.login_method == "SMS":
                os.environ["DOUYIN_OTP_CHANNEL_ID"] = shop_account.otp_channel_id

        otp_client = None
        if login_mobile:
            otp_client = OtpClient(RequestsTransport(os.getenv("RPA_CENTER_URL") or RPA_SERVER_URL))

        os.chdir(work_dir)
        bot = DouyinSale(
            source,
            wait_login_seconds,
            result_excel=output,
            result_writer=result_writer,
            shop_name=shop_name,
            login_mobile=login_mobile,
            otp_client=otp_client,
            otp_queue_id=DOUYIN_OTP_QUEUE_ID,
            otp_timeout_seconds=OTP_TIMEOUT_SECONDS,
            **({"shop_account": shop_account} if shop_account is not None else {}),
        )
        bot.start()
        result = result_writer.flush(
            error=getattr(bot, "error_code", None)
            or ("PROCESS_FAILED" if bot.error_message else None)
        )
        return 0 if result["status"] == "SUCCEEDED" else 1
    except Exception as exc:
        if result_writer is not None:
            error_code = "INPUT_INVALID" if not input_ready else (
                getattr(bot, "error_code", None) or "PROCESS_FAILED"
            )
            result_writer.flush(error=error_code)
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
