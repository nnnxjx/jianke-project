import rpa as r

r.init()
r.url('https://login.kwaixiaodian.com/?biz=zone&redirect_url=https%3A%2F%2Fs.kwaixiaodian.com%2Fzone%2Fgoods%2Fconfig%2Frelease%2Fadd%3FcategoryIdFromSpu%3D11801%26standardCodeFromSpu%3Da2efeca908f412abc561e8417dd4ac78')
js ='var coverDiv = document.createElement("div");coverDiv.style.position = "absolute";coverDiv.style.top = 0;coverDiv.style.left = 0;coverDiv.style.width = "100%";coverDiv.style.height = "100%";coverDiv.style.backgroundColor = "{}";coverDiv.style.zIndex = 1000;var ele = document.evaluate(\'{}\',document).iterateNext();ele.style.position="relative";ele.appendChild(coverDiv);'.format('#fff', '//span[@class="kwaishop-login-pc-input-suffix"]')
# r.dom('var coverDiv = document.createElement("div");')
# r.dom('var coverDiv = document.createElement("div");document.evaluate(\'{}\',document).iterateNext().appendChild(coverDiv)'.format('//span[@class="kwaishop-login-pc-input-suffix"]'))
# r.dom('document.evaluate(\'//button[@type="submit"]\',document).iterateNext().style.color="red";')
r.dom(js)
r.wait(100)