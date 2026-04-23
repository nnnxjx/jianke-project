import time
class Tagui:

    def __init__(self, r):
        self.r = r
        r.init(visual_automation = True)
        r.error(True)
        r.timeout(20)

    def checkDevTools(self):
        self.r.dom('document.oncontextmenu = function () {return false;};')
        self.r.dom('document.onkeydown = function (e) {if (e.keyCode === 123) {return false;}};')

    def deleteEle(self,xpath):
        self.r.dom('var ele = document.evaluate(\''+ xpath +'\',document).iterateNext();ele.parentNode.removeChild(ele);')

    def waitThirdplatform(self,keywordinurl, timeout = 120):
        while(True):
            if  keywordinurl in  self.r.url():
                return True
            timeout = timeout - 1
            time.sleep(1)
            if timeout < 0:
                return False

    def coverEle(self, xpath, color):
        js ='var coverDiv = document.createElement("div");coverDiv.style.position = "absolute";coverDiv.style.top = 0;coverDiv.style.left = 0;coverDiv.style.width = "100%";coverDiv.style.height = "100%";coverDiv.style.backgroundColor = "{}";coverDiv.style.zIndex = 1000;var ele = document.evaluate(\'{}\',document).iterateNext();ele.style.position="relative";ele.appendChild(coverDiv);'.format(color, xpath)
        self.r.dom(js)


    def not_remember_password(self, xpath):
        self.r.dom('document.evaluate(\'{}\',document).iterateNext().setAttribute("autocomplete", "new-password");'.format(xpath))
