from datetime import date
import gzip
import threading

from src.pdd_prescription.export_history import (
    build_export_date_ranges,
    find_report_for_range,
    format_pdd_timestamp,
    unwrap_pdd_response,
)


def test_build_export_date_ranges_splits_history_into_31_day_windows() -> None:
    ranges = build_export_date_ranges(date(2026, 1, 1), date(2026, 3, 5))

    assert ranges == [
        (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 3, 3)),
        (date(2026, 3, 4), date(2026, 3, 5)),
    ]


def test_build_export_date_ranges_clamps_future_end_to_today() -> None:
    ranges = build_export_date_ranges(
        date(2026, 1, 1),
        date(2026, 1, 3),
        today=date(2026, 1, 2),
    )

    assert ranges == [(date(2026, 1, 1), date(2026, 1, 2))]


def test_format_pdd_timestamp_accepts_seconds_and_milliseconds() -> None:
    assert format_pdd_timestamp(1767225600) == "2026-01-01"
    assert format_pdd_timestamp(1767225600000) == "2026-01-01"


def test_find_report_for_range_matches_query_time_by_day() -> None:
    report = find_report_for_range(
        [
            {
                "id": 1,
                "queryBeginTime": 1767225600000,
                "queryEndTime": 1769817600000,
                "offlineStatus": 0,
            },
            {
                "id": 2,
                "queryBeginTime": 1769904000000,
                "queryEndTime": 1772496000000,
                "offlineStatus": 1,
            },
        ],
        date(2026, 2, 1),
        date(2026, 3, 3),
    )

    assert report["id"] == 2


def test_unwrap_pdd_response_accepts_common_backend_shapes() -> None:
    assert unwrap_pdd_response({"success": True, "result": {"orders": []}}) == {
        "orders": []
    }
    assert unwrap_pdd_response({"success": True, "data": ["/download.csv"]}) == [
        "/download.csv"
    ]
    assert unwrap_pdd_response([1, 2, 3]) == [1, 2, 3]


def test_run_accounts_processes_shops_concurrently() -> None:
    from src.pdd_prescription.main import run_accounts

    lock = threading.Lock()
    both_started = threading.Event()
    started_usernames = []
    stopped_usernames = []

    class FakePddPrescription:
        def __init__(self, account, watch_folder, **kwargs):
            self.account = account
            self.watch_folder = watch_folder
            self.kwargs = kwargs

        def start(self):
            with lock:
                started_usernames.append(self.account["username"])
                if len(started_usernames) == 2:
                    both_started.set()
            if not both_started.wait(timeout=1):
                raise AssertionError("second shop did not start concurrently")

        def stop(self):
            stopped_usernames.append(self.account["username"])

    results = run_accounts(
        {
            "watch_folder": "C:/Downloads",
            "max_parallel_shops": 2,
            "history_start_date": "2026-01-01",
            "accounts": [
                {"shopName": "shop-a", "username": "a"},
                {"shopName": "shop-b", "username": "b"},
            ],
        },
        pdd_factory=FakePddPrescription,
    )

    assert [result["success"] for result in results] == [True, True]
    assert sorted(started_usernames) == ["a", "b"]
    assert sorted(stopped_usernames) == ["a", "b"]


def test_resolve_watch_folder_falls_back_to_current_user_downloads() -> None:
    from src.pdd_prescription.main import resolve_watch_folder

    attempted_paths = []

    def fake_makedirs(path, exist_ok=False):
        attempted_paths.append(path.replace("\\", "/"))
        if path.replace("\\", "/") == "C:/Users/Administrator/Downloads":
            raise PermissionError("blocked")

    resolved = resolve_watch_folder(
        "C:/Users/Administrator/Downloads",
        home_dir="C:/Users/taohe",
        make_dirs=fake_makedirs,
    )

    assert resolved.replace("\\", "/") == "C:/Users/taohe/Downloads"
    assert attempted_paths == [
        "C:/Users/Administrator/Downloads",
        "C:/Users/taohe/Downloads",
    ]


def test_build_export_payload_includes_mms_source() -> None:
    from src.pdd_prescription.main import PddPrescription

    pdd = object.__new__(PddPrescription)

    payload = pdd.buildExportPayload(date(2026, 1, 1), date(2026, 1, 31))

    assert payload["source"] == "MMS"
    assert payload["queryType"] == "drug_store"


def test_get_download_reports_includes_mms_source() -> None:
    from src.pdd_prescription.main import PddPrescription

    pdd = object.__new__(PddPrescription)
    payloads = []

    def fake_call(path, payload):
        payloads.append((path, payload))
        return {"orders": []}

    pdd.callPddApi = fake_call

    assert pdd.getDownloadReports() == []
    assert payloads == [
        ("/medicine/mms/queryDownloadList", {"pageNum": 1, "pageSize": 20, "source": "MMS"})
    ]


def test_wait_downloads_finished_ignores_stale_temp_files(tmp_path) -> None:
    from src.pdd_prescription.main import PddPrescription

    stale = tmp_path / "old.zip.crdownload"
    stale.write_bytes(b"old")

    pdd = object.__new__(PddPrescription)
    pdd.watch_folder = str(tmp_path)

    pdd.waitDownloadsFinished(timeout=1, started_at=stale.stat().st_mtime + 60)


def test_report_prescription_file_reads_pdd_gzip_csv(tmp_path) -> None:
    from src.pdd_prescription.reporting import report_prescription_file

    csv_path = tmp_path / "处方单_2026-01-01~2026-01-31_记录abc.csv.gz"
    content = (
        "处方单编号,订单编号,处方单原图,其他\n"
        "RX001,ORDER001,https://example.com/a.jpg,x\n"
        "RX002,,https://example.com/b.jpg,x\n"
    )
    with gzip.open(csv_path, "wt", encoding="utf-8", newline="") as handle:
        handle.write(content)

    submitted = []

    class FakeService:
        def presriptionReport(self, records):
            submitted.append(records)
            return {"success": True}

    summary = report_prescription_file(str(csv_path), service_client=FakeService())

    assert summary["total"] == 1
    assert submitted == [
        [
            {
                "prescriptionNumber": "RX001",
                "thirdOrderCode": "ORDER001",
                "prescriptionFile": ["https://example.com/a.jpg"],
            }
        ]
    ]


def test_find_downloaded_prescription_files_finds_new_csv_gz(tmp_path) -> None:
    from src.pdd_prescription.main import PddPrescription

    old_file = tmp_path / "处方单_old.csv.gz"
    old_file.write_bytes(b"old")
    new_file = tmp_path / "处方单_new.csv.gz"
    new_file.write_bytes(b"new")

    pdd = object.__new__(PddPrescription)
    pdd.watch_folder = str(tmp_path)

    found = pdd.findDownloadedPrescriptionFiles({"处方单_old.csv.gz"}, old_file.stat().st_mtime + 1)

    assert found == [str(new_file)]
