from __future__ import annotations

from datetime import date

from .reporting import list_prescription_files, report_prescription_file


def main() -> int:
    folder = r"C:\Users\taohe\Downloads"
    files = list_prescription_files(folder, on_date=date.today())
    print(f"开始补报今日处方单文件: {len(files)} 个", flush=True)

    failed: list[tuple[str, str]] = []
    for index, path in enumerate(files, start=1):
        print(f"[{index}/{len(files)}] 开始上报: {path}", flush=True)
        try:
            summary = report_prescription_file(path)
            print(f"[{index}/{len(files)}] 上报完成: {summary}", flush=True)
        except Exception as error:
            failed.append((path, str(error)))
            print(f"[{index}/{len(files)}] 上报失败: {path}, {error}", flush=True)

    print(f"补报结束: 文件数={len(files)}, 失败数={len(failed)}", flush=True)
    for path, error in failed:
        print(f"FAILED\t{path}\t{error}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
