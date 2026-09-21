from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

import requests
import yaml


def read_package(path: Path) -> tuple[dict, str, int]:
    raw = path.read_bytes()
    if not raw:
        raise ValueError("流程包为空")
    try:
        archive_context = ZipFile(path)
    except (BadZipFile, OSError) as exc:
        raise ValueError("流程包不是有效 ZIP 文件") from exc
    with archive_context as archive:
        infos = archive.infolist()
        names = set()
        for info in infos:
            normalized = info.filename.replace("\\", "/")
            safe_path = PurePosixPath(normalized)
            if safe_path.is_absolute() or ".." in safe_path.parts:
                raise ValueError("流程包包含不安全路径")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError("流程包不允许包含符号链接")
            names.add(normalized)
        if "rpa.yaml" not in names:
            raise ValueError("流程包缺少 rpa.yaml")
        manifest = yaml.safe_load(archive.read("rpa.yaml"))
        if not isinstance(manifest, dict):
            raise ValueError("rpa.yaml 必须是对象")
        code = str(manifest.get("code", "")).strip()
        version = str(manifest.get("version", "")).strip()
        runtime = manifest.get("runtime") or {}
        entrypoint = str(runtime.get("entrypoint", ""))
        lockfile = str(runtime.get("lockfile", ""))
        result_path = str((manifest.get("outputs") or {}).get("resultSchema", "schemas/result.json"))
        required = {entrypoint, lockfile, result_path}
        if not code or not version:
            raise ValueError("rpa.yaml 必须包含 code 和 version")
        if not entrypoint or not lockfile or not required.issubset(names):
            raise ValueError("流程包缺少入口、lock 文件或结果 Schema")
        try:
            result_schema = json.loads(archive.read(result_path).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("schemas/result.json 必须是有效 JSON") from exc
        if not isinstance(result_schema, dict):
            raise ValueError("schemas/result.json 必须是 JSON 对象")
    return manifest, hashlib.sha256(raw).hexdigest(), len(raw)


def cmd_validate(args: argparse.Namespace) -> int:
    manifest, digest, size = read_package(Path(args.package))
    print(json.dumps({"code": manifest["code"], "version": manifest["version"], "name": manifest.get("name", manifest["code"]), "sha256": digest, "size": size}, ensure_ascii=False, indent=2))
    return 0


def cmd_create(args: argparse.Namespace) -> int:
    package = Path(args.package)
    manifest, digest, size = read_package(package)
    # Send manifest values as the only onboarding metadata.  This keeps CLI,
    # Web and API creation deterministic when the same ZIP is used twice.
    data = {
        "code": manifest["code"],
        "version": manifest["version"],
        "name": manifest.get("name", manifest["code"]),
        "description": manifest.get("description", ""),
        "owner": manifest.get("owner", ""),
    }
    with package.open("rb") as stream:
        response = requests.post(f"{args.api.rstrip('/')}/api/v1/processes/with-version", data=data, files={"package": (package.name, stream, "application/zip")}, headers={"X-Username": args.username}, timeout=args.timeout)
    if not response.ok:
        try:
            detail = response.json()
        except ValueError:
            detail = response.text
        raise SystemExit(f"流程创建失败（HTTP {response.status_code}）：{detail}")
    result = response.json()
    result["localArtifactSha256"] = digest
    result["localArtifactSize"] = size
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="rpa-process", description="校验并创建 RPA 流程")
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", help="校验流程 ZIP 并输出包内元数据")
    validate.add_argument("package", type=Path)
    validate.set_defaults(func=cmd_validate)
    create = sub.add_parser("create", aliases=["publish"], help="使用流程包创建流程并发布首个版本")
    create.add_argument("--api", required=True, help="RPA API 地址")
    create.add_argument("--package", required=True, type=Path)
    create.add_argument("--username", required=True)
    create.add_argument("--timeout", type=float, default=60)
    create.set_defaults(func=cmd_create)
    try:
        return args_func(parser.parse_args())
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


def args_func(args: argparse.Namespace) -> int:
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
