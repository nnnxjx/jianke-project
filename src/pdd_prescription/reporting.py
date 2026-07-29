from __future__ import annotations

import csv
import gzip
import json
import os
from datetime import date, datetime
from typing import Any, Iterable

import requests
from chardet.universaldetector import UniversalDetector


PRESCRIPTION_COLUMNS = ("处方单编号", "订单编号", "处方单原图")
REPORT_COLUMNS = {
    "处方单编号": "prescriptionNumber",
    "订单编号": "thirdOrderCode",
    "处方单原图": "prescriptionFile",
}
PRESCRIPTION_REPORT_URL = "http://ofc-order-business.internal.jianke.com/svc/thirdOrderSyncPrescription/syncBatch"


class PrescriptionReportService:
    def __init__(self, timeout: int = 60) -> None:
        self.timeout = timeout

    def presriptionReport(self, data: list[dict[str, Any]]) -> Any:
        response = requests.post(
            PRESCRIPTION_REPORT_URL,
            data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()


def detect_file_encoding(file_path: str) -> str:
    detector = UniversalDetector()
    with gzip.open(file_path, "rb") as handle:
        for line in handle:
            detector.feed(line)
            if detector.done:
                break
    detector.close()
    return detector.result.get("encoding") or "utf-8-sig"


def _clean_cell(value: Any) -> str:
    text = str(value or "").strip().replace("\ufeff", "")
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return text


def extract_prescriptions(file_path: str) -> list[dict[str, Any]]:
    encoding = detect_file_encoding(file_path)
    records: list[dict[str, Any]] = []

    with gzip.open(file_path, "rt", encoding=encoding, errors="ignore", newline="") as handle:
        reader = csv.DictReader(handle)
        missing_columns = [column for column in PRESCRIPTION_COLUMNS if column not in (reader.fieldnames or [])]
        if missing_columns:
            raise ValueError(f"CSV缺少字段: {missing_columns}")

        for row in reader:
            third_order_code = _clean_cell(row.get("订单编号"))
            if not third_order_code:
                continue

            prescription_file = _clean_cell(row.get("处方单原图"))
            item = {
                REPORT_COLUMNS["处方单编号"]: _clean_cell(row.get("处方单编号")),
                REPORT_COLUMNS["订单编号"]: third_order_code,
                REPORT_COLUMNS["处方单原图"]: [prescription_file] if prescription_file else [],
            }
            records.append(item)

    return records


def chunked(items: list[dict[str, Any]], chunk_size: int) -> Iterable[list[dict[str, Any]]]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")
    for index in range(0, len(items), chunk_size):
        yield items[index:index + chunk_size]


def _default_service_client():
    return PrescriptionReportService()


def report_prescription_records(
    records: list[dict[str, Any]],
    *,
    service_client: Any | None = None,
    chunk_size: int = 1000,
) -> dict[str, Any]:
    service_client = service_client or _default_service_client()
    total = len(records)
    success_batches = 0
    failed_batches: list[dict[str, Any]] = []

    for batch_index, chunk in enumerate(chunked(records, chunk_size), start=1):
        try:
            response = service_client.presriptionReport(chunk)
            success_batches += 1
            print(f"处方签信息上报成功（批次 {batch_index}，{len(chunk)} 条）: {response}")
        except Exception as error:
            failed_batches.append({"batch": batch_index, "error": str(error), "count": len(chunk)})
            print(f"批次 {batch_index} 上报失败，原因：{error}")

    return {
        "total": total,
        "success_batches": success_batches,
        "failed_batches": failed_batches,
    }


def report_prescription_file(
    file_path: str,
    *,
    service_client: Any | None = None,
    chunk_size: int = 1000,
) -> dict[str, Any]:
    if not os.path.isfile(file_path):
        raise FileNotFoundError(file_path)
    if not file_path.lower().endswith(".csv.gz"):
        raise ValueError(f"不是处方单csv.gz文件: {file_path}")

    records = extract_prescriptions(file_path)
    print(f"读取处方单文件: {file_path}，待上报 {len(records)} 条")
    summary = report_prescription_records(
        records,
        service_client=service_client,
        chunk_size=chunk_size,
    )
    print(f"处方签文件上报完成: {file_path}，结果: {summary}")
    return summary


def list_prescription_files(folder: str, *, on_date: date | None = None) -> list[str]:
    if not folder or not os.path.isdir(folder):
        return []

    files: list[str] = []
    for name in os.listdir(folder):
        if not name.startswith("处方单_") or not name.lower().endswith(".csv.gz"):
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        if on_date and datetime.fromtimestamp(os.path.getmtime(path)).date() != on_date:
            continue
        files.append(path)
    return sorted(files, key=os.path.getmtime)
