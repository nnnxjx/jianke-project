import re
from functools import reduce
class Price_Util:
  # 检查是否需要爬取数据
    def durg_check(self, title, brand, name, packing ):
        if brand not in title or name not in title:
            return False
        # 查找name在title中的位置
        name_index = title.find(name)
        titlepacking = title
        if name_index != -1:
            # 取title匹配到name的后半段字符串
            titlepacking = title[name_index + len(name):]
        title_nums = list(map(float, re.findall(r'\d+(?:\.\d+)?', titlepacking)))
        title_reduce = reduce(lambda x,y: x*y, title_nums) if title_nums else 0
        packing_nums = list(map(float, re.findall(r'\d+(?:\.\d+)?', packing)))
        packing_reduce = reduce(lambda x,y: x*y, packing_nums) if packing_nums else 0
        if  title_reduce != packing_reduce:
            return False
        return True