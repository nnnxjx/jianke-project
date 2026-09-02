import pytest

from app.otp.domain import (
    ChannelConfig,
    OtpChannel,
    OtpMessage,
    parse_message,
)


def test_channel_requires_phone_and_uses_serial_mode() -> None:
    channel = OtpChannel(
        channel_id="ch-1",
        phone_number="+8613800138000",
        queue_id="queue-1",
        config=ChannelConfig(
            sender_pattern="拼多多",
            keyword_patterns=("验证码", "拼多多管理后台"),
            code_regex=r"(?<!\d)\d{6}(?!\d)",
            ttl_seconds=600,
        ),
    )

    assert channel.phone_number == "+8613800138000"
    assert channel.config.match_mode == "CHANNEL_SERIAL"


def test_channel_rejects_invalid_phone() -> None:
    with pytest.raises(ValueError, match="phone_number"):
        OtpChannel(
            channel_id="ch-1",
            phone_number="13800138000",
            queue_id="queue-1",
            config=ChannelConfig(
                sender_pattern="拼多多",
                keyword_patterns=("验证码",),
                code_regex=r"\d{6}",
                ttl_seconds=600,
            ),
        )


def test_parse_message_matches_sender_and_keywords_without_extracting_code() -> None:
    config = ChannelConfig(
        sender_pattern="拼多多",
        keyword_patterns=("验证码", "拼多多管理后台"),
        code_regex=r"(?<!\d)\d{6}(?!\d)",
        ttl_seconds=600,
    )

    parsed = parse_message(
        OtpMessage(
            sender="拼多多",
            body="【拼多多】验证码：609992，您正在验证拼多多管理后台手机号。",
        ),
        config,
    )

    assert parsed.code is None


def test_parse_message_rejects_wrong_business_message() -> None:
    config = ChannelConfig(
        sender_pattern="拼多多",
        keyword_patterns=("验证码", "拼多多管理后台"),
        code_regex=r"\d{6}",
        ttl_seconds=600,
    )

    with pytest.raises(ValueError, match="keyword"):
        parse_message(
            OtpMessage(sender="拼多多", body="物流通知：包裹已发出，单号 609992"),
            config,
        )
