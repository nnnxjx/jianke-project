import json
import time

import requests


DEFAULT_API_BASE_URL = "http://price-pulse.dev.jianke.com/api/rpa"


def report_raw_quote_results(data, api_base_url=DEFAULT_API_BASE_URL, timeout=30, retries=3):
    url = api_base_url.rstrip("/") + "/raw-quote-results"
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.post(
                url,
                headers={"Content-Type": "application/json"},
                data=json.dumps(data, ensure_ascii=False),
                timeout=timeout,
            )
            response.raise_for_status()
            return response.json()
        except Exception as error:
            last_error = error
            if attempt >= retries:
                break
            time.sleep(attempt)
    raise RuntimeError(f"提交原始报价结果失败: {last_error}")
