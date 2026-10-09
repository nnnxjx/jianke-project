"""显式执行的本地浏览器联调，不访问或提交任何真实商家页面。"""
from pathlib import Path
import sys
import tempfile

from DrissionPage import ChromiumOptions, ChromiumPage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from modules.runtime import Runtime
from workflows.pdd import PddPage


def run():
    options = ChromiumOptions().auto_port().headless()
    page = ChromiumPage(options)
    try:
        with tempfile.TemporaryDirectory(prefix="pdd-browser-smoke-") as temp:
            work = Path(temp)
            form = (ROOT / "tests/fixtures/form.html").read_text(encoding="utf-8")
            form += '''<script>
            const upload=document.querySelector('input[type=file]');
            document.querySelector('.uploadImgEnter:not(.uploadImgEnterNew)').onclick=()=>{
              document.querySelector('.uploadImgEnterNew').style.display='flex';
            };
            upload.addEventListener('change',()=>{
              let el=upload.closest('div').parentElement;
              el.insertAdjacentHTML('afterbegin','<span id="count">已上传 '+upload.files.length+' /10张</span>');
              // Replace the original counter, preserving the native file input.
              const walk=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
              let n; while(n=walk.nextNode()){if(n.parentElement.id!=='count' && /已上传/.test(n.textContent))n.textContent='';}
            });
            const brand=document.querySelector('input[placeholder="请输入品牌名称搜索"]');
            brand.addEventListener('click',()=>{
              if(document.querySelector('[role=option]'))return;
              const option=document.createElement('li');option.setAttribute('role','option');option.textContent='交悦';
              option.onclick=()=>{brand.value='交悦';option.remove()};document.body.append(option);
            });
            document.querySelector('.goods-footer button').onclick=()=>{
              const el=document.createElement('h1');el.textContent='商品发布成功';document.body.append(el);
            };
            </script>'''
            (work / "form.html").write_text(form, encoding="utf-8")
            category = '''<!doctype html><meta charset="utf-8">
            <input placeholder="请输入关键词搜索分类">
            <div class="move-cate-container">加载中</div>
            <div class="new-category-show"><span class="cate-text"></span></div>
            <button data-e2e-id="e2e-publish-button" disabled>确认发布该类商品</button>
            <script>
            document.querySelector('input').oninput=()=>setTimeout(()=>{
              if(document.querySelector('[role=option]'))return;
              const option=document.createElement('li');option.setAttribute('role','option');
              option.textContent='成人用品 > 情趣润滑/调情香水 > 情趣护理用品';
              option.onclick=()=>{
                document.querySelector('.cate-text').textContent=option.textContent;option.remove();
                setTimeout(()=>{
                  document.querySelector('.move-cate-container').textContent='成人用品 情趣润滑/调情香水 情趣护理用品';
                  const brand=document.createElement('input');brand.placeholder='请输入品牌名称搜索';
                  brand.onclick=()=>{
                    if(document.querySelector('[role=option]'))return;
                    const choice=document.createElement('li');choice.setAttribute('role','option');choice.textContent='交悦';
                    choice.onclick=()=>{brand.value='交悦';choice.remove();document.querySelector('button').disabled=false};
                    document.body.append(choice);
                  };document.body.append(brand);
                },300);
              };document.body.append(option);
            },400);
            document.querySelector('input').onclick=()=>{
              const existing=document.querySelector('[role=option]');
              if(existing) existing.style.display='block';
            };
            document.querySelector('button').onclick=()=>location.href='form.html';
            </script>'''
            (work / "category.html").write_text(category, encoding="utf-8")

            class LocalPage:
                def get(self, url):
                    assert url == "https://mms.pinduoduo.com/goods/category"
                    return page.get((work / "category.html").as_uri())
                @property
                def url(self):
                    # The tested success detector also requires the production host.
                    return "https://mms.pinduoduo.com/goods/add"
                def __getattr__(self, key):
                    return getattr(page, key)

            runtime = Runtime(work / "run")
            flow = PddPage(LocalPage(), runtime, timeout=8)
            product = {"productId": "888120", "searchName": "芳香护理液", "brand": "交悦",
                       "title": "芳香护理液(交悦) 25毫升", "stock": "99", "groupPrice": "10.00",
                       "singlePrice": "11.00", "referencePrice": "12.00", "skuCode": "000123"}
            from PIL import Image
            img = work / "one.jpg"
            Image.new("RGB", (800, 800)).save(img)
            flow.category(product)
            flow.form(product, [str(img)], "9.5")
            flow.publish(product)
            assert runtime.checkpoint(product)["status"] == "SUCCEEDED"
            assert page.ele('css:[data-tracking-click-viewid="title_input_area"]').value == product["title"]
            print("BROWSER_SMOKE: category -> brand -> upload -> prices -> submit -> confirmed; PASS")
    finally:
        page.quit()


if __name__ == "__main__":
    run()
