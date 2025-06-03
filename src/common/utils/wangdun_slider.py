import numpy as np
print(np.__version__)
import cv2
import os
print(cv2.__version__)
cv2_path = os.path.dirname(cv2.__file__)  # 或通过 import cv2 获取路径
print("cv2 模块路径:", cv2_path)
print("DLL 文件列表:", os.listdir(cv2_path))
import numpy as np
from PIL import Image
import requests
from io import BytesIO
import random
import time

# def compute_gap(bgImageUrl, slideImageUrl):
#     bgImage = Image.open(BytesIO(requests.get(bgImageUrl).content))
#     slideImage = Image.open(BytesIO(requests.get(slideImageUrl).content))
#     cv2.imshow("b1",np.array(bgImage))
#     cv2.imshow("s1",np.array(slideImage))
#     # bgCV = cv.cvtColor(np.array(bgImage), cv.COLOR_BGR2GRAY)  # 灰度图
#     # slideCV = cv.cvtColor(np.array(slideImage), cv.COLOR_BGR2GRAY)  # 灰度图
#     # result = cv.matchTemplate(bgCV, slideCV, cv.TM_CCOEFF_NORMED)  # 匹配
#     # y, x = np.unravel_index(result.argmax(), result.shape)
#     # print(y, x)  # 打印出最大值和最大值的坐标min
#     # return x  # 返回横坐标
#     # 转换为OpenCV格式（带通道校验）
#     def pil_to_cv(pil_img):
#         arr = np.array(pil_img)
#         if arr.ndim == 2:  # 灰度图
#             return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
#         elif arr.shape[2] == 4:  # RGBA
#             return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
#         else:  # RGB
#             return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    
#     bg_cv = pil_to_cv(bgImage)
#     slide_cv = pil_to_cv(slideImage)
#     cv2.imshow("b2",bg_cv)
#     cv2.imshow("s2",slide_cv)
#     # # 预处理
#     # bg_cv = cv2.cvtColor(np.array(bgImage), cv2.COLOR_BGR2GRAY)
#     # slide_cv = cv2.cvtColor(np.array(slideImage), cv2.COLOR_BGR2GRAY)

#     bg_h, bg_w = bg_cv.shape[:2]
#     slide_h, slide_w = slide_cv.shape[:2]

#     gray_bg = cv2.cvtColor(bg_cv, cv2.COLOR_BGR2GRAY)
#     gray_slide = cv2.cvtColor(slide_cv, cv2.COLOR_BGR2GRAY)
#     denoised_bg = cv2.medianBlur(gray_bg, 3)
#     cv2.imshow("b3",gray_bg)
#     cv2.imshow("s3",gray_slide)
#     cv2.imshow("b4",denoised_bg)
#     # 边缘检测
#     edge_bg = cv2.Canny(denoised_bg, 100, 200)
#     edge_slide = cv2.Canny(gray_slide, 100, 200)
#     cv2.imshow("b5",edge_bg)
#     cv2.imshow("s5",edge_slide)
#     max_val, max_loc = -1, (0,0)
#     scales = [0.7, 0.85, 1.0, 1.15, 1.3]  # 扩展缩放范围（网页7建议）

#     for scale in scales:
#         resized_w = int(slide_w * scale)
#         resized_h = int(slide_h * scale)
#         if resized_w <= 0 or resized_h <=0: continue
#         if resized_w > bg_w or resized_h > bg_h: continue  # 尺寸校验

#         resized = cv2.resize(edge_slide, (resized_w, resized_h))
#         try:
#             res = cv2.matchTemplate(edge_bg, resized, cv2.TM_CCOEFF_NORMED)
#             _, val, _, loc = cv2.minMaxLoc(res)
#             if val > max_val:
#                 max_val = val
#                 max_loc = loc
#         except:
#             continue
#     # 后处理验证（网页3建议）
#     if max_val < 0.8:  # 置信度阈值
#         raise ValueError("匹配置信度过低，建议启用特征匹配方案")
#     return max_loc[0]

# def compute_gap2(bgImageUrl, slideImageUrl):
#     bgImage = Image.open(BytesIO(requests.get(bgImageUrl).content))
#     slideImage = Image.open(BytesIO(requests.get(slideImageUrl).content))
#     bgCV = cv2.cvtColor(np.array(bgImage), cv2.COLOR_BGR2GRAY)  # 灰度图
#     _, threshold = cv2.threshold(bgCV, 240, 255, cv2.THRESH_BINARY)  # 二值化
#     cv2.imshow("b1",bgCV)
#     coutours, hierarchy = cv2.findContours(threshold, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)  # 轮廓检测
#     area_threshold = 40  # 面积阈值
    
#     for coutour in coutours:
#         area= cv2.contourArea(coutour)  # 计算轮廓面积
#         if area < area_threshold:  # 过滤
#             continue
#         peri = cv2.arcLength(coutour, True)  # 计算轮廓周长
#         approx = cv2.approxPolyDP(coutour, 0.02 * peri, True)  # 多边形逼近
#         if len(approx) > 4:  # 四边形
#             cv2.drawContours(bgCV, [approx], -1, (0, 255, 0), 2)  # 绘制轮廓
#     cv2.imshow("b2",bgCV)
#     cv2.imshow("b3",bgCV)


def compute_gap(bgImageUrl, slideImageUrl):
    bgImage = Image.open(BytesIO(requests.get(bgImageUrl).content))
    slideImage = Image.open(BytesIO(requests.get(slideImageUrl).content))
    bgCV = cv2.cvtColor(np.array(bgImage), cv2.COLOR_BGR2GRAY)  # 灰度图
    slideCV = cv2.cvtColor(np.array(slideImage), cv2.COLOR_BGR2GRAY)  # 灰度图
    # cv2.imshow("b1",bgCV)
    # cv2.imshow("s1",slideCV)
    cv2.GaussianBlur(bgCV, (3, 3), 0)
    cv2.GaussianBlur(slideCV, (3, 3), 0)
    # cv2.imshow("b2",bgCV)
    # cv2.imshow("s2",slideCV)
    bgCV = cv2.Canny(bgCV, 50, 150)  # Canny算法进行边缘检测
    slideCV = cv2.Canny(slideCV, 50, 150)  # Canny算法进行边缘检测
    # cv2.imshow("b3",bgCV)
    # cv2.imshow("s3",slideCV)
    res = cv2.matchTemplate(bgCV, slideCV, cv2.TM_CCOEFF_NORMED)
    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(res)
     # 新增可视化代码
    # h, w = slideCV.shape[:2]  # 获取滑块模板尺寸
    # top_left = max_loc
    # bottom_right = (top_left[0] + w, top_left[1] + h)
    
    # # 在原图上绘制红色矩形框
    # marked_img = cv2.cvtColor(bgCV, cv2.COLOR_GRAY2BGR)  # 转换为彩色图像
    # cv2.rectangle(marked_img, top_left, bottom_right, (0, 0, 255), 2)  # 红色边框
    
    # 显示匹配结果
    # cv2.imshow('Match Result', marked_img)
    # cv2.waitKey(3000)  # 显示3秒
    # cv2.destroyAllWindows()
    top_left = max_loc[0]
    return top_left  # 返回横坐标

def get_tracks(distance):
    v = random.randint(0, 2)
    t = 1
    tracks = []
    cur = 0
    mid = distance * 0.8
    while cur < distance:
        if cur < mid:
            a = random.randint(2, 4)
        else:
            a = -random.randint(3, 5)
        s = v * t + 0.5 * a * t ** 2
        cur += s
        v = v + a * t
        tracks.append(round(s))
    tracks.append(distance - sum(tracks))
    return tracks

    
if __name__ == '__main__':
    # 大图的url
    bgImageUrl = 'https://necaptcha.nosdn.127.net/d137219144144f539172b726fb0ac24c.jpg'
    # 小图的url
    slideImageUrl = 'https://necaptcha.nosdn.127.net/c5cca5758aef4fc1bfc002b3a13cf595.png'
    compute_gap(bgImageUrl, slideImageUrl)