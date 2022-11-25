import rpa as r
import pandas as pd

def readFiles(excel):
  dfs = pd.read_excel(excel, dtype=str, header=0)
  return dfs
def writeFiles(excel, dfs):
    with pd.ExcelWriter(excel) as writer:
      dfs.to_excel(writer,index = False, header= True)
def init():
  r.init(visual_automation=True)
  pcsearch("金戈")


def pcsearch(kw):
  r.url('http://www.baidu.com')
  r.type("kw", kw)
  r.click('su')
  if "西地那非" in kw:
    print(kw)
  else:
    r.present("content_left")
    print(r.read("result-op"))
init()