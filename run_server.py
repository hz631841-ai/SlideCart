import os
import time
import socket
import webbrowser
import threading
import subprocess

def get_local_ip():
    """获取本机局域网 IP 地址"""
    try:
        # 通过连接外部地址来确定本机使用的网卡 IP
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "未知"

def open_browser():
    time.sleep(2)
    webbrowser.open("http://localhost:8000")

if __name__ == "__main__":
    local_ip = get_local_ip()
    
    print("=" * 50)
    print("         欢迎使用 SlideCart PPT 商城")
    print("=" * 50)
    print()
    print("  本机访问地址:  http://localhost:8000")
    print(f"  局域网访问地址: http://{local_ip}:8000")
    print()
    print("  ↑ 把局域网地址发给同事，他们在浏览器打开即可使用")
    print()
    print("=" * 50)
    print("  ⚠️  请勿关闭此窗口，关闭后服务将停止")
    print("=" * 50)
    print()
    print("正在启动后台服务，浏览器即将自动打开...")
    
    # 后台线程打开浏览器
    threading.Thread(target=open_browser, daemon=True).start()
    
    # 前台运行服务
    subprocess.call(["python", "api.py"])
