"""显式运行的本地 DOM 联调：类目树、空字段、虚拟列表、Excel；不访问真实店铺。"""
from pathlib import Path
import json
import sys
import tempfile

from DrissionPage import ChromiumOptions, ChromiumPage
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from collect_fields import FieldCollector, collect
import collect_fields as collector_module


def run():
    reference_requests = []
    def reference_product(pid):
        reference_requests.append(pid)
        return {"productCode": pid, "brandName": "食品品牌" if pid == "906086" else "器械品牌", "approvalNumber": "国食健注G20260001" if pid == "906086" else "械注准20260001"}
    collector_module.fetch_validation_product = reference_product
    options = ChromiumOptions().auto_port().headless()
    executable = Path('C:/Users/taohe/AppData/Local/Chromium/Application/chrome.exe')
    if executable.exists():
        options.set_browser_path(str(executable))
    page = ChromiumPage(options)
    try:
        with tempfile.TemporaryDirectory(prefix="pdd-fields-smoke-") as temp:
            work = Path(temp)
            form = work / "form.html"
            form.write_text((ROOT / "tests/fixtures/fields.html").read_text(encoding="utf-8"), encoding="utf-8")
            category = work / "category.html"
            category.write_text('''<!doctype html><meta charset="utf-8"><div class="move-cate-container"></div>
            <div id="preconditions"></div>
            <button data-e2e-id="e2e-publish-button" disabled onclick="sessionStorage.setItem('validation',JSON.stringify({selected,brandOK,certificateOK,approvalOK}));location.href='form.html'">确认发布该类商品</button>
            <script>
            const tree={'医疗器械':{'医用敷料':{'纱布':{},'创可贴':{}}},'保健食品/膳食营养补充食品':{'维生素':{}},'服装':{'上衣':{}}};
            let selected=[],brandOK=false,certificateOK=false,approvalOK=false;
            function update(){document.querySelector('button').disabled=!brandOK||(selected[0]==='医疗器械'?!certificateOK:!approvalOK)}
            function prerequisites(){
              brandOK=false;certificateOK=false;approvalOK=false;
              const box=document.querySelector('#preconditions');box.innerHTML='';update();
              if(selected[0]==='医疗器械'){
                const input=document.createElement('input');input.placeholder='请输入注册证号搜索标品';box.append(input);
                input.onclick=()=>{
                  box.querySelector('[data-testid="beast-core-input-autoComplete-dropdown"]')?.remove();
                  const ul=document.createElement('ul');ul.dataset.testid='beast-core-input-autoComplete-dropdown';
                  const li=document.createElement('li');li.textContent='械注准20260001';ul.append(li);box.append(ul);
                  li.onclick=()=>{input.value=li.textContent;certificateOK=true;ul.remove();update()};
                };
              }
              const brand=document.createElement('input');brand.placeholder='请输入品牌名称搜索';box.append(brand);
              brand.onclick=()=>{
                box.querySelector('#brand-options')?.remove();
                const ul=document.createElement('ul');ul.id='brand-options';ul.role='listbox';
                const li=document.createElement('li');li.role='option';li.textContent=selected[0]==='医疗器械'?'器械品牌':'食品品牌';ul.append(li);box.append(ul);
                li.onclick=()=>{
                  brand.value=li.textContent;brandOK=true;ul.remove();update();
                  if(selected[0]!=='医疗器械'&&!box.querySelector('#nutrition')){
                    const nutrition=document.createElement('div');nutrition.className='property-item';nutrition.id='nutrition';
                    nutrition.innerHTML='<label class="property-item-label"><span>* </span>营养食品类型</label><input readonly placeholder="请选择" value="营养食品">';box.append(nutrition);
                    // Required approval mounts after brand and default nutrition,
                    // beyond PddPage's one-second click pause.
                    setTimeout(()=>{
                      box.insertAdjacentHTML('beforeend', APPROVAL_ROW_PLACEHOLDER);
                      const approval=box.querySelector('.property-item:last-child input');
                      approval.oninput=()=>{approvalOK=approval.value==='国食健注G20260001';update()};
                    },1800);
                  }
                };
              };
            }
            function render(){let node=tree;const panel=document.querySelector('.move-cate-container');panel.innerHTML='';
              for(let d=0;Object.keys(node).length;d++){
                const ul=document.createElement('ul');ul.className='cate-list';
                for(const name of Object.keys(node)){const li=document.createElement('li');li.className='cate-item';li.textContent=name;
                  const depth=d;li.onclick=()=>{selected=selected.slice(0,depth);selected[depth]=name;render()};ul.append(li)}
                panel.append(ul);if(!selected[d])break;node=node[selected[d]];
              }
              prerequisites();
            }render();</script>'''.replace('APPROVAL_ROW_PLACEHOLDER', json.dumps(
                (ROOT / 'tests/fixtures/health-approval.html').read_text(encoding='utf-8'), ensure_ascii=False)), encoding="utf-8")

            class LocalPage:
                def __init__(self):
                    self.navigations = []

                def get(self, url):
                    assert url == "https://mms.pinduoduo.com/goods/category"
                    self.navigations.append(url)
                    return page.get(category.as_uri())

                def __getattr__(self, name):
                    return getattr(page, name)

            local = LocalPage()
            config = {"settleSeconds": .02, "timeoutSeconds": 5, "selectors": {"basicRoot": "#basic-info"}}
            collector = FieldCollector(local, config)
            collector.flow.action_delay_min = collector.flow.action_delay_max = 0
            leaves = list(collector.categories())
            assert leaves == [["医疗器械", "医用敷料", "纱布"], ["医疗器械", "医用敷料", "创可贴"], ["保健食品/膳食营养补充食品", "维生素"]]
            assert len(local.navigations) == 1, local.navigations
            collector.open_path(leaves[0])
            collector.enter_form(leaves[0])
            assert len(local.navigations) == 1, '进入详情前不应刷新并重新选择类目'
            validation = json.loads(page.run_js("return sessionStorage.getItem('validation')"))
            assert validation['certificateOK'] and validation['brandOK']
            assert reference_requests == ['896138']
            fields = collector.fields()
            by_name = {f["name"]: f for f in fields}
            assert len(fields) == 8, list(by_name)
            assert by_name["商品标题"]["required"]
            assert by_name["产地"]["options"][0] == {"text": "中国大陆", "value": "001", "disabled": False}
            assert by_name["生产日期"]["kind"] == "date"
            assert len(by_name["是否无菌"]["options"]) == 2
            population = by_name["适用人群"]
            assert len(population["options"]) == 100, len(population["options"])
            assert population["optionsStatus"] == "COMPLETE", population
            assert by_name["搜索品牌"]["optionsStatus"] == "PARTIAL"
            assert by_name["禁用下拉"]["optionsStatus"] == "PARTIAL"
            assert not page.run_js('return window.submitted || window.saved')
            # Also verify automatic basic-info heading detection.
            auto = FieldCollector(local, {"settleSeconds": .02})
            auto.flow.action_delay_min = auto.flow.action_delay_max = 0
            assert len(auto.fields()) == 8
            collector.enter_form(leaves[-1])
            validation = json.loads(page.run_js("return sessionStorage.getItem('validation')"))
            assert validation['brandOK'] and validation['approvalOK'] and not validation['certificateOK']
            assert reference_requests == ['896138', '906086']
            # Run the real coordinator, checkpoint and workbook export on one leaf.
            output = work / "fields.xlsx"
            assert collect(local, {**config, "limit": 1}, output) == 1
            saved = json.loads(output.with_suffix('.json').read_text(encoding='utf-8'))
            assert saved['message'] == 'LIMIT_REACHED'
            book = load_workbook(output)
            assert book['空白基础字段'].max_row == 9
            assert book['下拉选项'].max_row == 106
            assert book['采集状态']['B2'].value == 'PARTIAL'
            book.close()
            assert not page.run_js('return window.submitted || window.saved')
            print('FIELDS_BROWSER_SMOKE: device 896138 certificate -> brand; food 906086 brand -> default nutrition -> delayed required approval (reported HTML) -> form; 8 blank fields; 100 options; no submit/save; Excel reopened; PASS')
    finally:
        page.quit()


if __name__ == '__main__':
    run()
