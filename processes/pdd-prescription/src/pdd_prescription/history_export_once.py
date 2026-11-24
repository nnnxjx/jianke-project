from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT / "src"))

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from common.utils.driver import Driver, detection
from pdd_prescription.export_history import (
    build_export_date_ranges,
    date_end_millis,
    date_start_millis,
    find_report_for_range,
    unwrap_pdd_response,
)
from pdd_prescription.reporting import report_prescription_file


DEFAULT_START = "2026-01-01"
DEFAULT_MAX_DAYS = 31
DEFAULT_MAX_WORKERS = 3
DEFAULT_EXPORT_TIMEOUT = 3600
DEFAULT_DOWNLOAD_TIMEOUT = 600

INTERNAL_HOSTS = [
    "service-gateway.internal.jianke.com",
    "ofc-order-business.internal.jianke.com",
    ".internal.jianke.com",
]

def ensure_internal_no_proxy() -> None:
    for key in ("NO_PROXY", "no_proxy"):
        current = os.environ.get(key, "")
        parts = [item.strip() for item in current.split(",") if item.strip()]
        for host in INTERNAL_HOSTS:
            if host not in parts:
                parts.append(host)
        os.environ[key] = ",".join(parts)


def read_config(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        config = json.load(handle)

    for folder_key in ("watch_folder", "download_folder"):
        folder = config.get(folder_key)
        if folder:
            config[folder_key] = os.path.expandvars(folder)

    accounts = config.get("accounts")
    if not isinstance(accounts, list) or not accounts:
        raise ValueError("accounts 必须至少包含一个店铺")
    for index, account in enumerate(accounts):
        if not isinstance(account, dict) or not account.get("username"):
            raise ValueError(f"accounts[{index}].username 为必填项")
        password = account.get("password") or os.environ.get(
            f"PDD_PRESCRIPTION_PASSWORD_{index + 1}", ""
        ).strip() or os.environ.get("PDD_PRESCRIPTION_PASSWORD", "").strip()
        if not password:
            raise ValueError(
                f"未设置店铺 {account.get('shopName') or account['username']} 的密码；"
                f"请设置 PDD_PRESCRIPTION_PASSWORD_{index + 1} 或 PDD_PRESCRIPTION_PASSWORD"
            )
        account["password"] = password
    return config


def parse_date(value: str | None, fallback: date | None = None) -> date:
    if not value:
        if fallback is None:
            raise ValueError("date value is required")
        return fallback
    return datetime.strptime(value[:10], "%Y-%m-%d").date()


def safe_name(value: str) -> str:
    text = re.sub(r'[\\/:*?"<>|]+', "_", value.strip())
    return text or "unknown"


def resolve_download_root(configured: str | None) -> str:
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    candidates.append(os.path.join(str(Path.home()), "Downloads"))
    candidates.append(os.getcwd())

    for candidate in candidates:
        try:
            os.makedirs(candidate, exist_ok=True)
            probe = os.path.join(candidate, ".pdd_history_probe")
            with open(probe, "w", encoding="utf-8") as handle:
                handle.write("ok")
            os.remove(probe)
            return candidate
        except OSError:
            continue
    raise RuntimeError("没有可写下载目录")


def filter_accounts(accounts: list[dict[str, Any]], shops: str) -> list[dict[str, Any]]:
    keywords = [item.strip() for item in shops.split(",") if item.strip()]
    if not keywords:
        return accounts

    selected: list[dict[str, Any]] = []
    for account in accounts:
        values = {
            str(account.get("shopName", "")).strip(),
            str(account.get("username", "")).strip(),
        }
        if any(keyword in values for keyword in keywords):
            selected.append(account)
    return selected


class PddHistoryPrescription:
    def __init__(self, account: dict[str, Any], download_folder: str) -> None:
        self.account = account
        self.shop = account.get("shopName") or account.get("username") or "unknown"
        self.download_folder = download_folder
        self.browser = detection(
            f"pdd_prescription_{account.get('username')}",
            download_dir=download_folder,
        )
        self.driver = Driver(self.browser)
        self.browser.set_script_timeout(120)

    def login_if_needed(self) -> None:
        self.browser.get("https://mms.pinduoduo.com/orders/medicine/export")
        time.sleep(2)
        if "login" not in self.browser.current_url:
            return

        print(f"[{self.shop}] 需要登录，请在浏览器里完成验证码/短信校验", flush=True)
        self.browser.get("https://mms.pinduoduo.com/login/")
        time.sleep(1)
        tab = self.driver.find_element('//div[@class="tab-operate"]//div[.="账号登录"]')
        if tab:
            tab.click()
        self.driver.find_element('//input[@id="usernameId"]').send_keys(self.account.get("username"))
        self.driver.find_element('//input[@id="passwordId"]').send_keys(self.account.get("password"))
        self.driver.find_element('//button[@data-testid="beast-core-button"]').click()
        WebDriverWait(self.browser, 180).until(lambda driver: "login" not in driver.current_url)
        self.browser.get("https://mms.pinduoduo.com/orders/medicine/export")
        WebDriverWait(self.browser, 120).until(
            EC.presence_of_element_located((By.XPATH, '//*[contains(.,"生成报表")]'))
        )

    def call_pdd_api(self, path: str, payload: dict[str, Any]) -> Any:
        script = """
            const path = arguments[0];
            const payload = arguments[1];
            const done = arguments[2];
            fetch(path, {
                method: 'POST',
                credentials: 'include',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(payload)
            }).then(async response => {
                const text = await response.text();
                let data = text;
                try { data = JSON.parse(text); } catch (err) {}
                done({ok: response.ok, status: response.status, data});
            }).catch(error => done({ok: false, status: 0, error: String(error)}));
        """
        result = self.browser.execute_async_script(script, path, payload)
        if not result.get("ok"):
            raise RuntimeError(f"PDD API失败 {path}: {result}")
        return unwrap_pdd_response(result.get("data"))

    def build_export_payload(self, start: date, end: date) -> dict[str, Any]:
        return {
            "pageNum": 1,
            "pageSize": 10,
            "source": "MMS",
            "queryType": "drug_store",
            "queryBeginTime": date_start_millis(start),
            "queryEndTime": date_end_millis(end),
            "status": None,
        }

    def query_total(self, start: date, end: date) -> int:
        payload = self.build_export_payload(start, end)
        data = self.call_pdd_api("/medicine/mms/queryExportList", payload)
        return int(data.get("totalCount") or 0)

    def create_export(self, start: date, end: date) -> None:
        payload = self.build_export_payload(start, end)
        result = self.call_pdd_api("/medicine/mms/export", payload)
        if result is False:
            raise RuntimeError("生成报表失败")
        print(f"[{self.shop}] 已提交报表生成任务: {start} ~ {end}", flush=True)

    def get_download_reports(self) -> list[dict[str, Any]]:
        reports: list[dict[str, Any]] = []
        for page in range(1, 11):
            data = self.call_pdd_api(
                "/medicine/mms/queryDownloadList",
                {"pageNum": page, "pageSize": 20, "source": "MMS"},
            )
            reports.extend(data.get("orders") or [])
            if len(reports) >= int(data.get("totalCount") or 0):
                break
        return reports

    def wait_report(self, start: date, end: date, timeout: int) -> dict[str, Any]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            report = find_report_for_range(self.get_download_reports(), start, end)
            if report:
                status = report.get("offlineStatus")
                if status == 1:
                    print(f"[{self.shop}] 报表已生成完成: {start} ~ {end}", flush=True)
                    return report
                if status == 2:
                    raise RuntimeError(f"报表生成失败: {start} ~ {end}")
            print(f"[{self.shop}] 报表生成中，等待下载: {start} ~ {end}", flush=True)
            time.sleep(60)
        raise TimeoutError(f"等待报表超时: {start} ~ {end}")

    def trigger_download(self, report: dict[str, Any]) -> None:
        payload = {
            "id": report.get("id"),
            "operatorId": report.get("operatorId"),
            "operatorName": report.get("operatorName"),
            "source": "MMS",
        }
        urls = self.call_pdd_api("/medicine/mms/downloadList", payload)
        if isinstance(urls, str):
            urls = [urls]
        if not urls:
            raise RuntimeError(f"未获取到下载链接: {payload}")

        script = """
            const urls = arguments[0];
            for (const url of urls) {
                const a = document.createElement('a');
                a.href = url;
                a.target = '_blank';
                a.rel = 'noopener';
                document.body.appendChild(a);
                a.click();
                a.remove();
            }
        """
        self.browser.execute_script(script, urls)
        print(f"[{self.shop}] 报表下载已触发: {report.get('id')}", flush=True)

    def wait_downloaded_files(self, known_files: set[str], started_at: float, timeout: int) -> list[str]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            active = [
                name
                for name in os.listdir(self.download_folder)
                if name.endswith((".crdownload", ".tmp"))
            ]
            candidates = []
            for name in os.listdir(self.download_folder):
                if not (name.startswith("处方单_") and name.lower().endswith(".csv.gz")):
                    continue
                path = os.path.join(self.download_folder, name)
                if name not in known_files and os.path.getmtime(path) >= started_at - 2:
                    candidates.append(path)
            if candidates and not active:
                return sorted(candidates, key=os.path.getmtime)
            time.sleep(2)
        raise TimeoutError("等待处方单下载超时")

    def process_range(
        self,
        start: date,
        end: date,
        *,
        export_timeout: int,
        download_timeout: int,
    ) -> None:
        print(f"[{self.shop}] 处理分段: {start} ~ {end}", flush=True)
        total = self.query_total(start, end)
        if total <= 0:
            print(f"[{self.shop}] 该时间段无处方单，跳过: {start} ~ {end}", flush=True)
            return

        print(f"[{self.shop}] 该时间段共 {total} 条处方单，开始生成报表", flush=True)
        known_files = set(os.listdir(self.download_folder))
        self.create_export(start, end)
        report = self.wait_report(start, end, export_timeout)
        started_at = time.time()
        self.trigger_download(report)
        files = self.wait_downloaded_files(known_files, started_at, download_timeout)
        for file_path in files:
            summary = report_prescription_file(file_path)
            if summary.get("failed_batches"):
                raise RuntimeError(f"存在上报失败批次: {summary}")
        print(f"[{self.shop}] 分段完成: {start} ~ {end}", flush=True)

    def stop(self) -> None:
        print(f"[{self.shop}] 关闭浏览器", flush=True)
        self.browser.quit()


def process_account(
    account: dict[str, Any],
    download_root: str,
    ranges: list[tuple[date, date]],
    *,
    export_timeout: int,
    download_timeout: int,
) -> dict[str, Any]:
    shop = account.get("shopName") or account.get("username") or "unknown"
    download_folder = os.path.join(download_root, "pdd_prescription_history", safe_name(str(account.get("username") or shop)))
    os.makedirs(download_folder, exist_ok=True)
    pdd = PddHistoryPrescription(account, download_folder)
    try:
        pdd.login_if_needed()
        for index, (start, end) in enumerate(ranges, start=1):
            print(f"店铺 {shop} 处理第 {index}/{len(ranges)} 段: {start} ~ {end}", flush=True)
            pdd.process_range(
                start,
                end,
                export_timeout=export_timeout,
                download_timeout=download_timeout,
            )
        return {"shop": shop, "success": True}
    except Exception as exc:
        print(f"店铺 {shop} 处理失败: {exc}", flush=True)
        return {"shop": shop, "success": False, "error": str(exc)}
    finally:
        pdd.stop()


def main() -> int:
    ensure_internal_no_proxy()
    parser = argparse.ArgumentParser(description="一次性补导 PDD 历史处方单。")
    parser.add_argument("--input", default=os.environ.get("PDD_PRESCRIPTION_CONFIG") or os.environ.get("RPA_INPUT_FILE") or str(PACKAGE_ROOT / "input.local.json"))
    parser.add_argument("--start", default=os.environ.get("PDD_HISTORY_START", DEFAULT_START))
    parser.add_argument("--end", default=os.environ.get("PDD_HISTORY_END", ""))
    parser.add_argument("--shops", default=os.environ.get("PDD_HISTORY_SHOPS", ""))
    parser.add_argument("--max-days", type=int, default=int(os.environ.get("PDD_HISTORY_MAX_DAYS", DEFAULT_MAX_DAYS)))
    parser.add_argument("--max-workers", type=int, default=int(os.environ.get("PDD_HISTORY_MAX_WORKERS", DEFAULT_MAX_WORKERS)))
    parser.add_argument("--export-timeout", type=int, default=int(os.environ.get("PDD_HISTORY_EXPORT_TIMEOUT", DEFAULT_EXPORT_TIMEOUT)))
    parser.add_argument("--download-timeout", type=int, default=int(os.environ.get("PDD_HISTORY_DOWNLOAD_TIMEOUT", DEFAULT_DOWNLOAD_TIMEOUT)))
    args = parser.parse_args()

    if not Path(args.input).is_file():
        parser.error(
            f"输入 JSON 不存在：{args.input}。请将 input.example.json 复制为 input.local.json，"
            "或通过 --input / RPA_INPUT_FILE 指定路径"
        )
    try:
        config = read_config(args.input)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))

    accounts = filter_accounts(config.get("accounts", []), args.shops)
    if not accounts:
        raise RuntimeError("未匹配到 PDD 店铺")

    try:
        start = parse_date(args.start)
        end = parse_date(args.end, fallback=date.today())
        ranges = build_export_date_ranges(start, end, max_days=args.max_days)
    except ValueError as exc:
        parser.error(str(exc))
    download_root = resolve_download_root(
        config.get("download_folder") or config.get("watch_folder")
    )
    max_workers = max(1, min(args.max_workers, len(accounts)))

    print(
        f"PDD 历史处方一次性补导: 店铺 {len(accounts)} 个，并发 {max_workers}，"
        f"范围 {start} ~ {end}，每段最多 {args.max_days} 天，下载根目录 {download_root}",
        flush=True,
    )

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(
                process_account,
                account,
                download_root,
                ranges,
                export_timeout=args.export_timeout,
                download_timeout=args.download_timeout,
            )
            for account in accounts
        ]
        for future in as_completed(futures):
            results.append(future.result())

    failures = [result for result in results if not result.get("success")]
    print(f"店铺处理完成: 成功 {len(results) - len(failures)}/{len(results)}", flush=True)
    if failures:
        print("存在失败店铺:", flush=True)
        for item in failures:
            print(f"- {item.get('shop')}: {item.get('error')}", flush=True)
        return 1
    print("PDD 历史处方一次性补导全部完成", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
