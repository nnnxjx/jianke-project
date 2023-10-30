import pandas as pd
import xlrd
from datetime import datetime

def getMaxTime(df):
  maxTime = ''
  if str(df[9]) != 'nan':
    maxTime = df[9]
  elif str(df[8])!= 'nan':
    maxTime = df[8]
  elif str(df[7])!= 'nan':
    maxTime = df[7]
  elif str(df[6])!= 'nan':
    maxTime= df[6]
  elif str(df[5])!= 'nan':
    maxTime = df[5]
  else:
    maxTime = '18:30:00'
  return maxTime

def getTimeDiff(date, endTime, startTime):
  return (datetime.strptime(date + ' '+ endTime,'%Y/%m/%d %H:%M:%S') - datetime.strptime(date + ' '+ startTime,'%Y/%m/%d %H:%M:%S')).seconds /60;

wb = xlrd.open_workbook('time.xls', encoding_override='utf-8')
dfs = pd.read_excel(wb, dtype=str, header=0)
data = []
for df in dfs.values:
  starttime = '09:00:00' if str(df[4]) == 'nan' else df[4]
  endtime = '18:30:00' if str(df[5]) == 'nan' else getMaxTime(df)
  dict = [df[1], getTimeDiff(df[3], endTime=endtime, startTime=starttime)]
  row = list(filter(lambda x: x[0] == df[1], data))
  if  len(row)>0:
    row[0][1] = row[0][1] + dict[1]
  else:
    data.append(dict)
print(data)
df = pd.DataFrame(data, columns=['姓名', '工时'])
df.to_excel('工时.xlsx', index=False)

