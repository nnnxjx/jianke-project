import rpa as r
import pandas as pd
import requests
import json
import xlrd

def readFiles(excel):
  wb = xlrd.open_workbook(excel, encoding_override='utf-8')
  dfs = pd.read_excel(wb, dtype=str, header=0)
  return dfs

# r.url('http://a.jianke.com')
# r.wait(100)
r.init(headless_mode=True)
dfs = readFiles('data.xlsx')
row= -1
for df in dfs.values:
  orderCode = df[0]
  print(orderCode)
  r.url('http://crm.jianke.com/MallSystem/Order/OrderInfo.aspx?OrdersCode='+str(orderCode)+'&tab=0')
  r.exist('form1')
  r.snap('page', 'result/'+orderCode+'.png')
r.close()