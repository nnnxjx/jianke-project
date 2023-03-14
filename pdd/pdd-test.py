
import re
import rpa as r
import pandas as pd
import requests
import json
import xlrd
r.init(visual_automation = True)
r.error(True)
r.timeout(20)
while True:
  try:
    r.url('https://mms.pinduoduo.com/goods/goods_add/index?type=add&from=category&id=107500750826&goods_id=458140934254')
    useFn = "口服"
    r.mouse('down')
    r.mouse('up')
    a =  r.dom('window.onbeforeunload = function() {};')
    b =r.dom('window.scroll(0,300);')
    print(a)
    print(b)
    # r.exist('//ul[@role="listbox"]')
    
    r.type('//label[contains(.,"用法")]/./following-sibling::div//input', useFn)
    r.wait(2)
    r.click('//label[contains(.,"用法")]/./following-sibling::div//input')
    # r.exist('//ul[@role="listbox"]')
    r.wait(2)
    r.click('//ul[@role="listbox"]//li[@role="option" and .="'+ useFn +'"]')
    print(True)
  except Exception as e:
    print(e)