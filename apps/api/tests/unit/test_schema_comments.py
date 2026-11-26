from app.otp.schema import metadata


def test_all_otp_tables_and_columns_have_chinese_comments() -> None:
    assert len(metadata.tables) == 8
    assert all(table.comment for table in metadata.tables.values())

    columns = [column for table in metadata.tables.values() for column in table.columns]
    assert len(columns) == 62
    assert all(column.comment for column in columns)


def test_otp_channel_has_soft_delete_column() -> None:
    column = metadata.tables["otp_channel"].c.deleted_at
    assert column.nullable is True
    assert "软删除" in column.comment


def test_phone_session_table_structure() -> None:
    table = metadata.tables["otp_active_phone_session"]
    assert str(table.c.id.type) == "VARCHAR(26)"
    assert str(table.c.phone_hash.type) == "VARCHAR(64)"
    assert table.c.phone_hash.unique is True
    assert table.c.session_id.index is True
    assert table.c.expires_at.nullable is False
    assert "SHA-256" in table.c.phone_hash.comment
    assert "手机号" in table.comment and "占用" in table.comment


def test_otp_session_has_expires_at() -> None:
    assert "expires_at" in metadata.tables["otp_session"].columns
    assert metadata.tables["otp_session"].c.expires_at.nullable is True


def test_otp_session_request_id_is_unique_per_channel() -> None:
    table = metadata.tables["otp_session"]
    assert table.c.request_id.nullable is True
    uniques = {
        (constraint.name, tuple(sorted(column.name for column in constraint.columns)))
        for constraint in table.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("ux_otp_session_channel_request", ("channel_id", "request_id")) in uniques
