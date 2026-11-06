import io
from pathlib import PurePosixPath
from zipfile import ZipFile, is_zipfile

from openpyxl import load_workbook

MAX_INPUT_FILE_BYTES = 20 * 1024 * 1024
REFERENCE_PREFIX = 'rpa-file://'


def excel_fields(schema):
    return {name for name, field in schema.get('properties', {}).items()
            if field.get('type') == 'string' and (field.get('format') == 'excel' or name == 'excelPath')}


def validate_excel(filename, content):
    name = PurePosixPath((filename or '').replace('\\', '/')).name
    extension = PurePosixPath(name).suffix.lower()
    if extension not in {'.xlsx', '.xls'}:
        raise ValueError('INPUT_FILE_TYPE_INVALID')
    if not content or len(content) > MAX_INPUT_FILE_BYTES:
        raise ValueError('INPUT_FILE_SIZE_INVALID')
    try:
        if extension == '.xlsx':
            if not is_zipfile(io.BytesIO(content)):
                raise ValueError()
            with ZipFile(io.BytesIO(content)) as archive:
                if sum(info.file_size for info in archive.infolist()) > 100 * 1024 * 1024:
                    raise ValueError()
            book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                if not book.sheetnames:
                    raise ValueError()
            finally:
                book.close()
        else:
            import xlrd
            book = xlrd.open_workbook(file_contents=content, on_demand=True)
            try:
                if not book.nsheets:
                    raise ValueError()
            finally:
                book.release_resources()
    except Exception as exc:
        raise ValueError('INPUT_FILE_CONTENT_INVALID') from exc
    mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if extension == '.xlsx' else 'application/vnd.ms-excel'
    return name, extension, mime
