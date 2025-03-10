import time
import os
import sys
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from common.service import service
from chardet.universaldetector import UniversalDetector
import pandas as pd
import gzip
import json
import msvcrt

# 配置文件路径：假设配置文件与执行脚本在同一目录
if getattr(sys, 'frozen', False):  # 如果是打包后的 exe
    base_path = sys._MEIPASS  # PyInstaller 的临时解压目录
    config_file_path = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    base_path = os.path.dirname(__file__)
    config_file_path = os.path.join(base_path, "config.json")

print(config_file_path)
# 读取配置文件函数
def read_config():
    try:
        with open(config_file_path, 'r', encoding='utf-8') as file:
            config = json.load(file)
            print("读取配置文件:", config)
            return config
    except Exception as e:
        print(f"读取配置文件失败: {e}")
        return None

# 定义事件处理类
class FileEventHandler(FileSystemEventHandler):
    def detect_file_encoding(self, file_path):
      detector = UniversalDetector()
      with gzip.open(file_path, 'rb') as f:
          for line in f:
              detector.feed(line)
              if detector.done:
                  break
      detector.close()
      return detector.result['encoding']

    def getPresription(self, src_path):
        try:
            file_encoding = self.detect_file_encoding(src_path)
            df = pd.read_csv(src_path, compression='gzip', encoding=file_encoding, encoding_errors='ignore')
            filter_df = df[df["订单编号"].apply(lambda x: isinstance(x, str))]
            fields = ["处方单编号", "订单编号", "处方单原图"]
            custom_titles = {
                    "处方单编号": "prescriptionNumber",
                    "订单编号": "thirdOrderCode",
                    "处方单原图": "prescriptionFile"
                }
            result = filter_df[fields].rename(columns=custom_titles).to_dict(orient="records")
            #修改prescriptionFile字段为数组
            for item in result:
                if isinstance(item.get("prescriptionFile"), str):  # 检查是否为字符串
                    item["prescriptionFile"] = [item["prescriptionFile"]]

                        # 新增分块逻辑
            chunk_size = 1000
            total = len(result)
            for i in range(0, total, chunk_size):
                chunk = result[i:i + chunk_size]
                try:
                    service.presriptionReport(chunk)
                    print(f'处方签信息上报成功（批次 {i//chunk_size + 1}/{total//chunk_size + 1}）')
                except Exception as e:
                    print(f'批次 {i//chunk_size + 1} 上报失败，原因：{str(e)}')
            # service.presriptionReport(result)
            print('处方签信息上报成功')
        except Exception as e:
            print(f'处方签信息上报失败,失败原因{e}')

    def on_created(self, event):
        if event.is_directory:
            return  # 如果是文件夹创建事件，忽略
        print(f"新文件创建: {event.src_path}")


    def on_moved(self, event):
        if not event.is_directory:
            if '.tmp'not in event.dest_path  and '.crdownload' not in event.dest_path:
                print(f"文件重命名: {event.src_path} -> {event.dest_path}")
                self.getPresription(event.dest_path)

# 提示错误并等待按任意键退出
def handle_exit(error_message):
    print(f"发生错误: {error_message}")
    print("按任意键退出...")
    msvcrt.getch()  # 等待用户按下任意键
    sys.exit()


# 初始读取配置
config = read_config()
if not config:
    print("无法加载配置，程序退出")
    handle_exit("无法加载配置，程序退出")

# 获取要监听的文件夹路径
folder_to_watch = config.get("watch_folder")
if not folder_to_watch:
    handle_exit("配置文件中未指定监听文件夹路径，程序退出")

# 创建观察者对象
observer = Observer()
event_handler = FileEventHandler()

# 将事件处理器绑定到文件夹
observer.schedule(event_handler, folder_to_watch, recursive=False)

# 启动观察者
observer.start()

try:
    while True:
        time.sleep(1)  # 保持程序运行
except KeyboardInterrupt:
    observer.stop()
    print("监听停止")
except Exception as e:
    print(f"发生错误: {e}")
    observer.stop()

observer.join()
