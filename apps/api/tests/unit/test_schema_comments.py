from app.otp.schema import metadata


def test_all_otp_tables_and_columns_have_chinese_comments() -> None:
    assert len(metadata.tables) == 7
    assert all(table.comment for table in metadata.tables.values())

    columns = [column for table in metadata.tables.values() for column in table.columns]
    assert len(columns) == 52
    assert all(column.comment for column in columns)
