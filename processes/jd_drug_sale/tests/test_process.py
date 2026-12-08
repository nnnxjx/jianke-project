import base64
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import main
from modules import precheck
from modules.catalog import FlowError
from modules.normalize import NormalizedProduct
from workflows import category
from workflows.medical_listing import MedicalListing, alternate_spec, spec_key


PATH = ("医药", "消化系统用药Rx", "抑制胃酸用药Rx")
ROW = {
    "商品ID": "100001", "品牌": "样例品牌", "通用名": "样例通用名", "批准文号": "国药准字样例",
    "商品规格": "20mg*6粒", "规格": "1", "价格": "12", "库存": "30", "商家sku": "SKU-1",
}


@pytest.fixture
def packaged_precheck_defaults(monkeypatch, tmp_path):
    defaults = {
        "BANNED_CHANNEL_USERNAME": "sample-banned",
        "BANNED_CHANNEL_PASSWORD": "sample-banned-password",
        "PRICE_PRECHECK_AUTH": "sample-price:sample-price-password",
    }
    for key in defaults:
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "precheck-defaults.json"
    path.write_text(json.dumps(defaults), encoding="utf-8")
    monkeypatch.setattr(precheck, "PRECHECK_DEFAULTS_PATH", path)
    precheck._packaged_credentials.cache_clear()
    yield defaults
    precheck._packaged_credentials.cache_clear()


def test_precheck_uses_packaged_defaults_when_agent_has_no_config(packaged_precheck_defaults):
    defaults = packaged_precheck_defaults
    auth = precheck.build_preflight("样例店").client.auth
    assert (auth.username, auth.password) == (
        defaults["BANNED_CHANNEL_USERNAME"], defaults["BANNED_CHANNEL_PASSWORD"],
    )
    header = precheck._price_headers()["Authorization"]
    assert base64.b64decode(header.removeprefix("Basic ")).decode() == defaults["PRICE_PRECHECK_AUTH"]


def test_agent_credentials_override_packaged_defaults(monkeypatch, packaged_precheck_defaults):
    monkeypatch.setenv("BANNED_CHANNEL_USERNAME", "override-user")
    monkeypatch.setenv("BANNED_CHANNEL_PASSWORD", "override-password")
    monkeypatch.setenv("PRICE_PRECHECK_AUTH", "override-price:override-password")
    auth = precheck.build_preflight("样例店").client.auth
    assert (auth.username, auth.password) == ("override-user", "override-password")
    header = precheck._price_headers()["Authorization"]
    assert base64.b64decode(header.removeprefix("Basic ")).decode() == "override-price:override-password"


def test_incomplete_user_override_cannot_skip_precheck(monkeypatch, packaged_precheck_defaults):
    monkeypatch.setenv("PRICE_PRECHECK_AUTH", "invalid-format")
    with pytest.raises(FlowError) as exc:
        precheck.build_preflight("样例店")
    assert exc.value.code == "PRECHECK_CONFIG_MISSING"


def test_reads_disabled_build_category():
    field = Mock()
    field.property.return_value = "医药 > 消化系统用药Rx ＞ 抑制胃酸用药Rx"
    page = Mock()
    page.ele.return_value = field
    assert category.read_build_category(page, 1) == PATH
    page.ele.assert_called_with("css:input#category", timeout=0)
    field.property.assert_called_once_with("value")


@pytest.mark.parametrize("value", ["", "医药>叶子", "医药>>叶子", "医药>一级>"])
def test_invalid_category_tree(value):
    with pytest.raises(FlowError, match="路径不完整"):
        category.category_path(value)


@pytest.mark.parametrize(("count", "code"), [
    (0, "CATEGORY_SEARCH_NO_MATCH"), (2, "CATEGORY_SEARCH_AMBIGUOUS"), (1, None),
])
def test_search_uses_leaf_and_clicks_only_unique_match(monkeypatch, count, code):
    now = 0.0

    def advance(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr(category.time, "monotonic", lambda: now)
    monkeypatch.setattr(category.time, "sleep", advance)
    normal_tab, search, option, form = (Mock() for _ in range(4))
    page = Mock()
    page.run_js.return_value = count
    elements = {category.NORMAL_TAB: [normal_tab], category.SEARCH: [search],
                category.MATCH: [option], category.EDIT_FORM: [form]}
    page.eles.side_effect = lambda locator, timeout: elements.get(locator, [])
    if code:
        with pytest.raises(FlowError) as exc:
            category.select_publish_category(page, PATH, 4)
        assert exc.value.code == code
        option.click.assert_not_called()
    else:
        category.select_publish_category(page, PATH, 4)
        option.click.assert_called_once_with(by_js=True)
    search.input.assert_called_once_with(PATH[-1], clear=True)
    page.run_js.assert_called_with(category.MATCH_CATEGORY_JS, json.dumps(PATH, ensure_ascii=False))


def test_workflow_handoff_uses_same_page_and_current_row(monkeypatch):
    trace = []
    health = Mock()
    health.timeout = 10
    health.search_results = [{"text": "样例品牌 样例通用名 20mg*6粒"}]
    health.collect_std_candidates.side_effect = lambda row: trace.append(("collect", row["商品ID"]))
    approved = ROW["批准文号"] + "(处方)"
    health.create_by_approval.side_effect = lambda row: trace.append(("build", row["商品规格"])) or approved
    listing = Mock()
    listing.run.side_effect = lambda row, **kwargs: trace.append(("publish", row["商品规格"], kwargs))
    monkeypatch.setattr(main, "normalize_with_warmup", lambda *args, **kwargs:
                        NormalizedProduct(text="样例", brand="样例品牌", common_name="样例通用名",
                                          spec="0.02g*6粒", cache_hit=False))
    monkeypatch.setattr(main, "read_build_category", lambda page, timeout:
                        trace.append(("read", page)) or PATH)
    monkeypatch.setattr(main, "select_publish_category", lambda page, path, timeout:
                        trace.append(("select", page, path)))
    item = {"productId": ROW["商品ID"]}

    main.run_row(health, pd.Series(ROW), item, listing)

    assert trace == [("collect", ROW["商品ID"]), ("build", "0.02g*6粒"), ("read", health.page),
                     ("select", health.page, PATH), ("publish", "0.02g*6粒", {
                         "query_approval": approved, "original_spec": ROW["商品规格"],
                     })]
    assert listing.page is health.page
    assert item["categoryPath"] == list(PATH)


def test_bad_category_keeps_result_and_continues_next_excel_row(monkeypatch, tmp_path):
    df = pd.DataFrame([ROW, {**ROW, "商品ID": "100002"}, {**ROW, "结果": "已有结果"}])
    listing = Mock()

    def run_row(health, row, item, listing, normalize_base_url):
        item["categoryPath"] = list(PATH)
        if row["商品ID"] == "100001":
            raise FlowError("CATEGORY_SEARCH_NO_MATCH", "完整类目路径不一致")
        listing.run(row)
        return row

    monkeypatch.setattr(main, "run_row", run_row)
    monkeypatch.setattr(main, "check_one_product", lambda *args, **kwargs: (True, ""))
    preflight = Mock()
    preflight.check.return_value = SimpleNamespace(allowed=True)
    out = tmp_path / "input.xlsx"
    items = main.run_rows(df, out, Mock(), {}, Mock(), listing, "样例店", preflight)

    assert [item["status"] for item in items] == ["FAILED", "SUCCEEDED"]
    assert items[0]["categoryPath"] == list(PATH)
    assert pd.read_excel(out)["结果"].tolist() == [
        "失败(CATEGORY_SEARCH_NO_MATCH)：完整类目路径不一致", "上传成功", "已有结果",
    ]
    assert listing.run.call_count == 1


def test_local_entrypoint_reads_excel_without_browser(monkeypatch, tmp_path):
    path = tmp_path / "input.json"
    path.write_text(json.dumps({"excelPath": "input.xlsx", "mode": "validate"}), encoding="utf-8")
    excel = tmp_path / "input.xlsx"
    pd.DataFrame([ROW]).to_excel(excel, index=False)
    original = excel.read_bytes()
    output = tmp_path / "result.json"
    start_browser = Mock(side_effect=AssertionError("本地校验不能打开浏览器"))
    monkeypatch.delenv("RPA_EXECUTION_SOURCE", raising=False)
    monkeypatch.setattr(main.browser, "open", start_browser)
    assert main.main(["--input", str(path), "--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["items"][0]["status"] == "VALIDATED"
    start_browser.assert_not_called()
    assert excel.read_bytes() == original


def test_single_file_startup_creates_default_operator_input(monkeypatch, tmp_path):
    project = Path(__file__).resolve().parents[1]
    run = runpy.run_path(str(project / "operator/start.py"))["run"]
    flow = Mock(return_value=0)
    monkeypatch.setitem(run.__globals__, "run_flow", flow)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(project), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "jd-drug-sale.exe"))
    monkeypatch.setattr(sys, "argv", [sys.executable])
    monkeypatch.setattr(sys, "stdin", StringIO())
    monkeypatch.delenv("RPA_INPUT_FILE", raising=False)
    monkeypatch.setenv("RPA_EXECUTION_SOURCE", "platform")
    monkeypatch.setenv("JD_LOGIN_ACCOUNT", "agent-test-account")

    assert run() == 0
    config = tmp_path / "input.json"
    settings = json.loads(config.read_text(encoding="utf-8"))
    assert (settings["excelPath"], settings["mode"]) == ("jd.xlsx", "publish")
    assert "loginAccount" not in settings and "JD_LOGIN_ACCOUNT" not in os.environ
    assert "RPA_EXECUTION_SOURCE" not in os.environ
    flow.assert_called_once_with(["--input", str(config)])


def test_single_file_startup_preserves_explicit_cli_input(monkeypatch, tmp_path):
    project = Path(__file__).resolve().parents[1]
    run = runpy.run_path(str(project / "operator/start.py"))["run"]
    flow = Mock(return_value=3)
    monkeypatch.setitem(run.__globals__, "run_flow", flow)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["jd-drug-sale.exe", "--input", "custom.json", "--output", "report.json"])

    assert run() == 3
    flow.assert_called_once_with(["--input", "custom.json", "--output", "report.json"])
    assert not (tmp_path / "input.json").exists()


def test_standard_product_spec_preserves_dose_and_package_size():
    assert spec_key("200mg × 6粒") == spec_key("0.2g*6粒")
    assert spec_key("0.4g*3粒") != spec_key("0.2g*6粒")
    assert spec_key("200.1mg*6粒") != spec_key("0.2g*6粒")
    assert spec_key("200mg*6片") != spec_key("0.2g*6粒")


def test_already_normalized_excel_uses_equivalent_milligram_query():
    assert alternate_spec("0.2g*6粒", "0.2g*6粒") == "200mg*6粒"
    assert alternate_spec("0.2g*6粒", "0.4g*3粒") == "200mg*6粒"
    assert alternate_spec("200mg*6粒", "200mg*6粒") is None


@pytest.mark.parametrize(("candidates", "expected_index", "error"), [
    ([("H123(处方)", "200mg×6粒", "甲厂")], 0, None),
    ([("H123(处方)", "0.4g*3粒", "甲厂")], None, None),
    ([("H123(非处方)", "200mg*6粒", "甲厂")], None, None),
    ([("H123(处方)", "0.4g*3粒", "甲厂"), ("H123(处方)", "200mg*6粒", "甲厂")], 1, None),
    ([("H123(处方)", "200mg*6粒", "乙厂"), ("H123(处方)", "200mg*6粒", "甲厂")], 1, None),
    ([("H123(处方)", "200mg*6粒", "甲厂"), ("H123(处方)", "0.2g*6粒", "甲厂")], None, "STD_ROW_AMBIGUOUS"),
])
def test_standard_product_matches_unique_fields(candidates, expected_index, error):
    rows = []
    for approval, spec, manufacturer in candidates:
        row = Mock()
        row.eles.return_value = [SimpleNamespace(text=value) for value in ("", spec, manufacturer, approval)]
        rows.append(row)
    drawer = Mock()
    drawer.eles.side_effect = lambda locator, timeout: rows if "tbody" in locator else [
        SimpleNamespace(text=text) for text in ("", "产品规格", "生产厂家", "批准文号")
    ]
    listing = MedicalListing(Mock(), Mock(), 0)
    if error:
        with pytest.raises(FlowError) as exc:
            listing._match_standard_product(drawer, "H123(处方)", "0.2g*6粒", "甲厂")
        assert exc.value.code == error
        return
    assert listing._match_standard_product(drawer, "H123（处方）", "0.2g*6粒", "甲厂") is (
        rows[expected_index] if expected_index is not None else None
    )


@pytest.mark.skipif(not os.getenv("JD_CATEGORY_BROWSER_EXE"), reason="未指定本地 Chrome 测试路径")
def test_standard_product_drawer_queries_original_equivalent_spec_and_selects_exact_result(tmp_path, monkeypatch):
    fixture = tmp_path / "standard-product.html"
    fixture.write_text("""<!doctype html><meta charset="utf-8">
    <div aria-label="选择标品" aria-modal="true" class="attr-list-drawer jd-drawer open">
      <div><label for="approval">批准文号</label><div><input id="approval"></div></div>
      <div><label for="spec">规格</label><div><input id="spec"></div></div>
      <div><label for="manufacturer">生产厂家</label><div><input id="manufacturer"></div></div>
      <button type="button" onclick="query()"><span>查询</span></button>
      <div class="jd-table">
        <table class="jd-table__header"><thead><tr>
          <th></th><th>商品信息</th><th>品牌</th><th>批准文号</th><th>产品规格</th><th>生产厂家</th>
        </tr></thead></table>
        <table class="jd-table__body"><tbody id="results"></tbody></table>
      </div>
    </div>
    <script>
    const queries = [];
    function query() {
      queries.push([approval.value, spec.value, manufacturer.value]);
      if (spec.value !== '200mg*6粒') {
        results.innerHTML = '';
        return;
      }
      results.innerHTML = `
        <tr><td><input type="radio" name="standard" value="wrong"></td>
          <td>例药</td><td>样例</td><td>H123(处方)</td><td>0.4g*3粒</td><td>甲厂</td></tr>
        <tr><td><input type="radio" name="standard" value="other-factory"></td>
          <td>例药</td><td>样例</td><td>H123(处方)</td><td>200mg*6粒</td><td>乙厂</td></tr>
        <tr><td><input type="radio" name="standard" value="correct"></td>
          <td>例药</td><td>样例</td><td>H123(处方)</td><td>200mg*6粒</td><td>甲厂</td></tr>`;
    }
    </script>
    """, encoding="utf-8")
    config = {"executablePath": os.environ["JD_CATEGORY_BROWSER_EXE"], "headless": True, "keepOpen": False,
              "profileDir": str(tmp_path / "profile")}
    with main.browser.open(config) as session:
        session.page.get(fixture.as_uri())
        listing = MedicalListing(session.page, Mock(), 0)
        monkeypatch.setattr(listing, "wait_random_time", lambda *args: None)
        listing._select_standard_product("H123(处方)", "0.2g*6粒", "甲厂", "200mg*6粒")

        assert session.page.run_js("return queries;") == [
            ["H123(处方)", "0.2g*6粒", "甲厂"], ["H123(处方)", "200mg*6粒", "甲厂"],
        ]
        assert session.page.ele("css:input[name=standard]:checked").property("value") == "correct"


@pytest.mark.skipif(not os.getenv("JD_CATEGORY_BROWSER_EXE"), reason="未指定本地 Chrome 测试路径")
@pytest.mark.parametrize("next_label", ["下一步", "下一步，完善其他商品信息"])
def test_search_result_path_matching_on_local_page(tmp_path, next_label):
    fixture = tmp_path / "category.html"
    fixture.write_text(f"""<!doctype html><meta charset="utf-8">
    <button>普通发品</button><input placeholder="请输入类目名称" oninput="results.hidden=false">
    <div class="category-select-drop" id="results" hidden>
      <div role="tabpanel" aria-hidden="false">
        <div class="category-dropdown-menu"><ul class="jd-dropdown-menu">
          <li class="jd-dropdown-menu__item" onclick="document.title='wrong'">医药[1] &gt; 其他用药Rx[2] &gt; 抑制胃酸用药Rx[3]</li>
          <li class="jd-dropdown-menu__item" onclick="document.title='wrong'">医药[1] &gt; 消化系统用药Rx[2] &gt; 抑制胃酸用药Rx[3] &gt; 子类[4]</li>
          <li class="jd-dropdown-menu__item" onclick="document.title='wrong'">医药[1] &gt; 消化系统用药Rx[2] &gt; 抑制胃酸用药[3]</li>
          <li class="jd-dropdown-menu__item" id="matching-row" onclick="selected.hidden=false"><span>医药[1] &gt; 消化系统用药Rx[2] &gt; 抑制胃酸用药Rx[3]</span></li>
        </ul></div>
      </div>
      <div role="tabpanel" aria-hidden="true" hidden>
        <div class="category-dropdown-menu"><ul class="jd-dropdown-menu">
          <li class="jd-dropdown-menu__item">医药[1] &gt; 消化系统用药Rx[2] &gt; 抑制胃酸用药Rx[3]</li>
        </ul></div>
      </div>
    </div>
    <div class="category-recently">近期使用类目：<span class="cat-recently-info" onclick="document.title='wrong'">医药 &gt; 消化系统用药Rx &gt; 抑制胃酸用药Rx</span></div>
    <div class="lauch-process-next-step"><button id="selected" class="jd-button jd-button--primary"
      aria-disabled="false" hidden onclick="edit.hidden=false"><span>{next_label}</span></button></div>
    <form id="edit" title="健康通用名" hidden><input></form>
    """, encoding="utf-8")
    config = {"executablePath": os.environ["JD_CATEGORY_BROWSER_EXE"], "headless": True, "keepOpen": False,
              "profileDir": str(tmp_path / "profile")}
    with main.browser.open(config) as session:
        page = session.page

        class LocalCategoryPage:
            def get(self, url):
                assert url == category.CATEGORY_URL
                page.get(fixture.as_uri())

            def __getattr__(self, name):
                return getattr(page, name)

        category.select_publish_category(LocalCategoryPage(), PATH, 12)
        assert page.ele("css:input").property("value") == PATH[-1]
        assert page.title != "wrong"
        assert page.ele(category.EDIT_FORM).states.is_displayed

        # 同一可见列表有两条同路径结果时，保留真实歧义，包括不同末级类目 ID。
        page.run_js("""
            const row = document.getElementById('matching-row');
            const duplicate = row.cloneNode(true);
            duplicate.removeAttribute('id');
            duplicate.firstElementChild.textContent = duplicate.textContent.replace('[3]', '[9]');
            row.after(duplicate);
        """)
        assert page.run_js(category.MATCH_CATEGORY_JS, json.dumps(PATH, ensure_ascii=False)) == 2
        assert not page.ele(category.MATCH, timeout=0)
