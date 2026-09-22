from spool import NdjsonSpool


def test_ndjson_spool_round_trip(tmp_path):
    spool = NdjsonSpool(tmp_path)
    spool.append("execution-e1", {"seq": 1, "event": "log"})
    spool.append("execution-e1", {"seq": 2, "event": "complete"})
    assert spool.read("execution-e1")[1]["seq"] == 2
    spool.clear("execution-e1")
    assert spool.read("execution-e1") == []
