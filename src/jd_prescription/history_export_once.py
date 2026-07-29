from __future__ import annotations

import argparse
import glob
import os
import shutil
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
if rootPath not in sys.path:
    sys.path.append(rootPath)

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

import pandas as pd

from common.service import service
from jd_prescription.main import JdPrescription, read_config, sync_prescription_batch, upload_image


DEFAULT_START_DATE = date(2026, 1, 1)
DEFAULT_MAX_DAYS = 7
DEFAULT_MAX_WORKERS = 1
DEFAULT_ZIP_TIMEOUT = 7200
DEFAULT_CSV_TIMEOUT = 1200
STATUS_LOCK = threading.Lock()
STATUS: dict[str, str] = {}


def parse_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def build_date_ranges(start: date, end: date, max_days: int) -> list[tuple[date, date]]:
    if max_days <= 0:
        raise ValueError("max_days must be greater than 0")
    if start > end:
        return []

    ranges: list[tuple[date, date]] = []
    current = start
    while current <= end:
        current_end = min(current + timedelta(days=max_days - 1), end)
        ranges.append((current, current_end))
        current = current_end + timedelta(days=1)
    return ranges


def status_line(shop_name: str, value: str) -> None:
    with STATUS_LOCK:
        STATUS[shop_name] = value
        snapshot = " | ".join(f"{shop}: {state}" for shop, state in STATUS.items())
    print(f"[STATUS] {snapshot}", flush=True)


def format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f}{unit}"
        value /= 1024
    return f"{num_bytes}B"


def configure_no_proxy_for_internal_services() -> None:
    internal_hosts = [
        "service-gateway.internal.jianke.com",
        "ofc-order-business.internal.jianke.com",
        ".internal.jianke.com",
    ]
    for key in ("NO_PROXY", "no_proxy"):
        current = os.environ.get(key, "")
        values = [item.strip() for item in current.split(",") if item.strip()]
        for host in internal_hosts:
            if host not in values:
                values.append(host)
        os.environ[key] = ",".join(values)


class JdHistoryPrescription(JdPrescription):
    def login(self, username, password):
        self.browser.get("https://passport.shop.jd.com/login/index.action/jdm")
        time.sleep(2)
        self.driver.find_element('//input[@id="loginname"]').send_keys(username)
        self.driver.find_element('//input[@placeholder="请输入登录密码"]').send_keys(password)
        self.driver.find_element('//button[contains(@class,"password__submit")]').click()
        time.sleep(3)

        if self.driver.doesWebElementExist('//div[@id="passwordLoginSlideValidate"]'):
            print("检测到滑块验证，等待手动处理...", flush=True)
            WebDriverWait(self.browser, 600).until_not(
                EC.presence_of_element_located((By.XPATH, '//div[@id="passwordLoginSlideValidate"]'))
            )

        self._wait_for_login_verification(timeout=600)

    def open_prescription_page(self) -> None:
        shop = self.account.get("shopName")
        print(f"[{shop}] 打开京东处方管理页", flush=True)
        self.browser.get("https://rx.shop.jd.com/rx/rxInfo_list.action")
        time.sleep(3)
        if "passport" in self.browser.current_url or "login" in self.browser.current_url:
            print(f"[{shop}] 需要登录，请在浏览器中完成验证码/滑块/短信校验", flush=True)
            self.login(self.account.get("username"), self.account.get("password"))
            time.sleep(3)
            self.browser.get("https://rx.shop.jd.com/rx/rxInfo_list.action")
            time.sleep(3)
        self._wait_until_rx_page(timeout=600)

    def _wait_until_rx_page(self, timeout: int = 60) -> None:
        WebDriverWait(self.browser, timeout, poll_frequency=2).until(
            lambda browser: browser.execute_script(
                """
                return !!(
                    document.querySelector('input[name="startAuditDate"]') &&
                    document.querySelector('input[name="endAuditDate"]') &&
                    document.querySelector('input[name="startDate"]') &&
                    document.querySelector('input[name="endDate"]') &&
                    window.jQuery
                );
                """
            )
        )

    def _set_audit_range(self, start: date, end: date) -> None:
        start_text = start.strftime("%Y-%m-%d")
        end_text = end.strftime("%Y-%m-%d")
        self.browser.execute_script(
            """
            const values = arguments[0];
            for (const [name, value] of Object.entries(values)) {
                const input = document.querySelector(`input[name="${name}"]`);
                if (!input) {
                    throw new Error(`Missing date input: ${name}`);
                }
                input.value = value;
                input.dispatchEvent(new Event('input', { bubbles: true }));
                input.dispatchEvent(new Event('change', { bubbles: true }));
            }
            """,
            {
                "startAuditDate": start_text,
                "endAuditDate": end_text,
                "startDate": start_text,
                "endDate": end_text,
            },
        )

    def query_range(self, start: date, end: date) -> bool:
        self._wait_until_rx_page()
        self._set_audit_range(start, end)
        self.browser.execute_script(
            'jQuery("#formQuery").attr("action","//rx.shop.jd.com/rx/rxInfo_list.action");'
            'jQuery("#formQuery").submit();'
        )
        WebDriverWait(self.browser, 60).until(EC.presence_of_element_located((By.XPATH, "//table")))
        time.sleep(2)
        self._wait_until_rx_page()
        self._set_audit_range(start, end)
        return self.has_result_rows()

    def has_result_rows(self) -> bool:
        result = self.browser.execute_script(
            """
            const text = document.body ? document.body.innerText : "";
            const noDataWords = ["暂无数据", "暂无记录", "无数据", "没有数据", "没有找到", "未查询到"];
            if (noDataWords.some((word) => text.includes(word))) {
                return { hasRows: false, reason: "no-data-text" };
            }

            const rows = Array.from(document.querySelectorAll("table tbody tr, table tr"));
            const dataRows = rows.filter((row) => {
                const cells = Array.from(row.querySelectorAll("td"));
                if (!cells.length) {
                    return false;
                }
                const rowText = row.innerText || "";
                if (!rowText.trim()) {
                    return false;
                }
                if (rowText.includes("商品信息") && rowText.includes("用户名")) {
                    return false;
                }
                if (rowText.includes("暂无") || rowText.includes("无数据")) {
                    return false;
                }
                return (
                    row.querySelector("input[type='checkbox']") ||
                    rowText.includes("处方") ||
                    /\\d{10,}/.test(rowText)
                );
            });
            return { hasRows: dataRows.length > 0, rowCount: dataRows.length };
            """
        )
        shop = self.account.get("shopName")
        has_rows = bool(result and result.get("hasRows"))
        if not has_rows:
            print(f"[{shop}] 当前查询无数据: {result}", flush=True)
        else:
            print(f"[{shop}] 当前查询有数据: {result}", flush=True)
        return has_rows

    def download_range_pictures(self, start: date, end: date, timeout: int) -> str:
        shop = self.account.get("shopName")
        label = f"{start:%Y%m%d}_{end:%Y%m%d}"
        images_folder = os.path.join(self.download_folder, "images", f"history_{label}")
        if os.path.exists(images_folder):
            shutil.rmtree(images_folder)
        os.makedirs(images_folder, exist_ok=True)

        before = self._folder_snapshot()
        print(f"[{shop}] 下载处方图片 ZIP: {start} ~ {end}", flush=True)
        self.browser.execute_script("downLoadPics();")
        zip_files = self._wait_for_stable_downloads(before, ext=".zip", timeout=timeout)

        extracted = 0
        for zip_path in sorted(zip_files, key=os.path.getmtime, reverse=True):
            try:
                with zipfile.ZipFile(zip_path, "r") as zf:
                    zf.extractall(images_folder)
                extracted += 1
                print(f"[{shop}] 已解压 {os.path.basename(zip_path)}", flush=True)
            except zipfile.BadZipFile:
                print(f"[{shop}] ZIP 损坏，跳过: {zip_path}", flush=True)

        if extracted == 0:
            raise RuntimeError("未找到可解压的处方 ZIP")

        self.images_folder = images_folder
        print(f"[{shop}] 本段图片目录: {images_folder}", flush=True)
        return images_folder

    def export_range_csv(self, start: date, end: date, timeout: int) -> str | None:
        shop = self.account.get("shopName")
        before = self._folder_snapshot()
        print(f"[{shop}] 导出 CSV: {start} ~ {end}", flush=True)
        self.browser.execute_script("exportRxInfoList(0);")
        csv_files = self._wait_for_stable_downloads(before, ext=".csv", timeout=timeout, allow_empty=True)
        csv_path = max(csv_files, key=os.path.getmtime)
        if os.path.getsize(csv_path) == 0:
            print(f"[{shop}] CSV为空，本段按无数据跳过: {csv_path}", flush=True)
            return None

        if os.path.normcase(os.path.abspath(self.csv_folder)) != os.path.normcase(os.path.abspath(self.download_folder)):
            os.makedirs(self.csv_folder, exist_ok=True)
            target_path = os.path.join(self.csv_folder, os.path.basename(csv_path))
            shutil.copy2(csv_path, target_path)
            csv_path = target_path

        self.current_csv = csv_path
        print(f"[{shop}] CSV 导出完成: {csv_path}", flush=True)
        return csv_path

    def process_range(self, start: date, end: date, zip_timeout: int, csv_timeout: int) -> None:
        shop = self.account.get("shopName")
        print(f"[{shop}] 开始处理分段: {start} ~ {end}", flush=True)
        if not self.query_range(start, end):
            print(f"[{shop}] 本段无数据，跳过下载/导出/上报: {start} ~ {end}", flush=True)
            return
        self.download_range_pictures(start, end, timeout=zip_timeout)
        csv_path = self.export_range_csv(start, end, timeout=csv_timeout)
        if not csv_path:
            print(f"[{shop}] 本段无可上报CSV，跳过上报: {start} ~ {end}", flush=True)
            return
        self.upload_prescriptions(csv_path=csv_path)
        print(f"[{shop}] 分段完成: {start} ~ {end}", flush=True)

    def read_prescription_csv(self, csv_path: str) -> pd.DataFrame:
        attempts = [
            ("gbk", "strict"),
            ("gb18030", "strict"),
            ("utf-8-sig", "strict"),
            ("gb18030", "replace"),
        ]
        last_error: Exception | None = None
        for encoding, encoding_errors in attempts:
            try:
                df = pd.read_csv(
                    csv_path,
                    encoding=encoding,
                    encoding_errors=encoding_errors,
                    dtype=str,
                    keep_default_na=False,
                )
                print(f"CSV读取编码: {encoding}, errors={encoding_errors}", flush=True)
                return df
            except UnicodeDecodeError as exc:
                last_error = exc
                print(f"CSV编码读取失败: {encoding}, errors={encoding_errors}, {exc}", flush=True)
        raise last_error or RuntimeError(f"CSV读取失败: {csv_path}")

    def upload_prescriptions(self, csv_path=None):
        csv_path = csv_path or self.current_csv
        if not csv_path:
            csv_files = glob.glob(os.path.join(self.csv_folder, "*.csv"))
            if not csv_files:
                print("未找到CSV文件", flush=True)
                return
            csv_path = max(csv_files, key=os.path.getmtime)
        print(f"读取CSV: {csv_path}", flush=True)

        df = self.read_prescription_csv(csv_path)
        order_map = {}
        for _, row in df.iterrows():
            order_id = self._normalize_order_code(row.iloc[2])
            prescription_number = str(row.iloc[0]).strip()
            if order_id and prescription_number:
                order_map[order_id] = prescription_number

        images_folder = getattr(
            self,
            "images_folder",
            os.path.join(self.download_folder, "images", datetime.today().strftime("%Y%m%d")),
        )
        if not os.path.exists(images_folder):
            print("图片文件夹不存在", flush=True)
            return

        batch = []
        for filename in os.listdir(images_folder):
            if not filename.lower().endswith((".jpg", ".jpeg", ".png")):
                continue
            name_without_ext = os.path.splitext(filename)[0]
            parts = name_without_ext.rsplit("-", 1)
            third_order_code = self._normalize_order_code(parts[0])
            prescription_number = order_map.get(third_order_code)
            if not prescription_number:
                print(f"未找到订单号 {third_order_code} 对应的处方单号，跳过", flush=True)
                continue
            file_path = os.path.join(images_folder, filename)
            try:
                img_url = upload_image(file_path)
                if not img_url or "http" not in img_url:
                    print(f"上传失败: {filename}", flush=True)
                    continue
            except Exception as e:
                print(f"上传异常: {filename}, {e}", flush=True)
                continue

            batch.append(
                {
                    "thirdOrderCode": third_order_code,
                    "prescriptionNumber": prescription_number,
                    "prescriptionFile": [img_url],
                    "platform": "jd",
                }
            )

            if len(batch) >= 1000:
                result = sync_prescription_batch(batch)
                print(f"批量提交 {len(batch)} 条: {result}", flush=True)
                batch = []

        if batch:
            result = service.presriptionReport(batch)
            print(f"批量提交 {len(batch)} 条: {result}", flush=True)

    def _folder_snapshot(self) -> set[str]:
        Path(self.download_folder).mkdir(parents=True, exist_ok=True)
        return {os.path.abspath(os.path.join(self.download_folder, name)) for name in os.listdir(self.download_folder)}

    def _wait_for_stable_downloads(
        self,
        before: set[str],
        ext: str,
        timeout: int,
        *,
        allow_empty: bool = False,
    ) -> list[str]:
        deadline = time.time() + timeout
        last_sizes: dict[str, int] = {}
        stable_counts: dict[str, int] = {}
        last_log_time = 0.0
        ext = ext.lower()
        shop = self.account.get("shopName")

        while time.time() < deadline:
            time.sleep(3)
            if not os.path.exists(self.download_folder):
                continue

            all_paths = {
                os.path.abspath(os.path.join(self.download_folder, name))
                for name in os.listdir(self.download_folder)
            }
            new_paths = all_paths - before
            downloading = [
                path
                for path in new_paths
                if path.lower().endswith((".crdownload", ".tmp"))
            ]
            candidates = [
                path
                for path in new_paths
                if path.lower().endswith(ext) and os.path.isfile(path)
            ]
            now = time.time()
            if now - last_log_time >= 60:
                parts = []
                for path in sorted(downloading + candidates):
                    if os.path.exists(path):
                        parts.append(f"{os.path.basename(path)}={format_size(os.path.getsize(path))}")
                if parts:
                    remaining = int(deadline - now)
                    print(f"[{shop}] 等待下载 {ext}: {', '.join(parts)}，剩余 {remaining}s", flush=True)
                last_log_time = now

            if not candidates or downloading:
                continue

            stable = []
            for path in candidates:
                size = os.path.getsize(path)
                if last_sizes.get(path) == size and (size > 0 or allow_empty):
                    stable_counts[path] = stable_counts.get(path, 0) + 1
                else:
                    stable_counts[path] = 0
                last_sizes[path] = size
                if stable_counts[path] >= 1:
                    stable.append(path)

            if stable and len(stable) == len(candidates):
                return stable

        raise TimeoutError(f"下载超时 ({timeout}s): {ext}")


def process_account(
    account: dict,
    download_folder: str,
    csv_folder: str,
    ranges: list[tuple[date, date]],
    zip_timeout: int,
    csv_timeout: int,
) -> None:
    shop = account.get("shopName") or account.get("username") or "unknown"
    jd = JdHistoryPrescription(account, download_folder, csv_folder)
    try:
        status_line(shop, "打开页面/登录")
        jd.open_prescription_page()
        total = len(ranges)
        for index, (start, end) in enumerate(ranges, start=1):
            status_line(shop, f"{index}/{total} {start}~{end}")
            jd.process_range(start, end, zip_timeout=zip_timeout, csv_timeout=csv_timeout)
        status_line(shop, "完成")
    except Exception as exc:
        status_line(shop, f"失败: {exc}")
        print(f"[{shop}] 处理失败: {exc}", flush=True)
        try:
            service.rpawxwebhook("京东历史处方", shop)
        except Exception as webhook_exc:
            print(f"[{shop}] 企业微信通知失败: {webhook_exc}", flush=True)
        raise
    finally:
        jd.stop()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="一次性补导京东历史处方笺，不改原 JD RPA 流程。")
    parser.add_argument("--start", default=os.environ.get("JD_HISTORY_START", DEFAULT_START_DATE.isoformat()))
    parser.add_argument("--end", default=os.environ.get("JD_HISTORY_END", date.today().isoformat()))
    parser.add_argument("--max-days", type=int, default=int(os.environ.get("JD_HISTORY_MAX_DAYS", DEFAULT_MAX_DAYS)))
    parser.add_argument("--max-workers", type=int, default=int(os.environ.get("JD_HISTORY_MAX_WORKERS", DEFAULT_MAX_WORKERS)))
    parser.add_argument("--zip-timeout", type=int, default=int(os.environ.get("JD_HISTORY_ZIP_TIMEOUT", DEFAULT_ZIP_TIMEOUT)))
    parser.add_argument("--csv-timeout", type=int, default=int(os.environ.get("JD_HISTORY_CSV_TIMEOUT", DEFAULT_CSV_TIMEOUT)))
    parser.add_argument("--shops", default=os.environ.get("JD_HISTORY_SHOPS", ""), help="按店铺名或账号过滤，多个用逗号分隔。默认优先精确匹配。")
    parser.add_argument("--shop-match", choices=("exact", "contains"), default=os.environ.get("JD_HISTORY_SHOP_MATCH", "exact"))
    return parser.parse_args()


def filter_accounts(accounts: list[dict], shops_filter: str, match_mode: str = "exact") -> list[dict]:
    keywords = [item.strip() for item in shops_filter.split(",") if item.strip()]
    if not keywords:
        return accounts
    selected = []
    for account in accounts:
        fields = [
            str(account.get("shopName", "")).strip(),
            str(account.get("username", "")).strip(),
        ]
        if match_mode == "exact":
            matched = any(keyword == field for keyword in keywords for field in fields)
        else:
            text = " ".join(fields)
            matched = any(keyword in text for keyword in keywords)
        if matched:
            selected.append(account)
    return selected


def main() -> int:
    configure_no_proxy_for_internal_services()
    args = parse_args()
    config = read_config()
    if not config:
        raise RuntimeError("读取 JD 配置失败")

    start = parse_date(args.start)
    end = min(parse_date(args.end), date.today())
    ranges = build_date_ranges(start, end, args.max_days)
    if not ranges:
        print(f"没有需要处理的日期范围: {start} ~ {end}", flush=True)
        return 0

    accounts = filter_accounts(config.get("accounts", []), args.shops, args.shop_match)
    if not accounts:
        raise RuntimeError("未匹配到需要处理的 JD 店铺")

    download_folder = config.get("download_folder")
    csv_folder = config.get("csv_folder") or download_folder
    max_workers = max(1, min(args.max_workers, len(accounts)))
    print(
        f"JD 历史处方一次性补导: 店铺 {len(accounts)} 个，并发 {max_workers}，"
        f"日期 {start} ~ {end}，每段最多 {args.max_days} 天，共 {len(ranges)} 段",
        flush=True,
    )

    failures: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_account = {
            executor.submit(
                process_account,
                account,
                download_folder,
                csv_folder,
                ranges,
                args.zip_timeout,
                args.csv_timeout,
            ): account
            for account in accounts
        }
        for future in as_completed(future_to_account):
            account = future_to_account[future]
            shop = account.get("shopName") or account.get("username") or "unknown"
            try:
                future.result()
            except Exception as exc:
                failures.append((shop, str(exc)))

    if failures:
        print("存在失败店铺:", flush=True)
        for shop, reason in failures:
            print(f"- {shop}: {reason}", flush=True)
        return 1

    print("JD 历史处方一次性补导全部完成", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
