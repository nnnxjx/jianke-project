from datetime import datetime, timedelta, timezone

from test_rpa_api import make_client


def test_bind_code_expiry_is_timezone_aware_utc_and_ten_minutes_in_future():
    client = make_client()
    before = datetime.now(timezone.utc)
    response = client.post('/api/v1/agents/bind-codes', params={'username': 'time-test'})
    after = datetime.now(timezone.utc)
    assert response.status_code == 201
    timestamp = response.json()['expiresAt']
    assert timestamp.endswith('Z'), f'UTC timestamp must carry Z: {timestamp}'
    expires = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
    assert before + timedelta(minutes=10) <= expires <= after + timedelta(minutes=10)
