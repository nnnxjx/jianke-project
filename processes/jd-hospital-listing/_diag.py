import sys, traceback, json, pathlib
sys.path.insert(0, "src")
inputs = json.load(open("input.example.json", encoding="utf-8"))
cfg = dict(inputs["browser"]); cfg["keepOpen"] = False
from rpa_sdk import browser
from modules.runtime import Runtime
from workflows.jd import JdPage
rt = Runtime(pathlib.Path("jd-hospital-work"))
with browser.open(cfg) as s:
    print("BROWSER_OPEN_OK")
    wf = JdPage(s.page, rt, timeout=40, selectors=inputs.get("selectors"))
    print("WORKFLOW_OK keys=", list(wf.selectors.keys())[:6])
    try:
        wf.login(wait_seconds=5)
        print("LOGIN_OK")
    except Exception:
        traceback.print_exc()
