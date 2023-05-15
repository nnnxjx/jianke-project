import rpa as r

r.init()
r.url('https://www.baidu.com')
r.type('//input[@id="kw"]', '抖音')
print(r.hover('//*[@id="su"]'))
r.mouse('down')
r.mouse('up')