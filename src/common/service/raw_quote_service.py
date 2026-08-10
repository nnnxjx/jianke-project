import json
import time

import requests


DEFAULT_API_BASE_URL = "http://price-pulse.dev.jianke.com/api/rpa"


def report_raw_quote_results(data, api_base_url=DEFAULT_API_BASE_URL, timeout=30, retries=3):
    url = api_base_url.rstrip("/") + "/raw-quote-results"
    payload_json = json.dumps(data, ensure_ascii=False)
    last_error = None
    last_response = None
    for attempt in range(1, retries + 1):
        response = None
        try:
            response = requests.post(
                url,
                headers={"Content-Type": "application/json"},
                data=payload_json,
                timeout=timeout,
            )
            response.raise_for_status()
            return response.json()
        except Exception as error:
            last_error = error
            error_response = getattr(error, "response", None)
            last_response = error_response if error_response is not None else response
            if attempt >= retries:
                break
            time.sleep(attempt)

    status = getattr(last_response, "status_code", "unknown")
    response_body = getattr(last_response, "text", "") or ""
    response_body = response_body.strip()
    print(
        f"[raw_quote_results] url={url}, status={status}, "
        f"responseBody={response_body}, requestPayload={payload_json}"
    )
    response_detail = f"; responseBody={response_body}" if response_body else ""
    raise RuntimeError(
        f"提交原始报价结果失败: {last_error}{response_detail}"
    ) from last_error
