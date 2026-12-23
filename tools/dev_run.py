"""把一个开发模块热加载进游戏（配合 lua/sf6ai_dev.lua），不需要点 Reset Scripts。

用法：
    python tools/dev_run.py lua/dev/pad_watch.lua   # 加载（替换当前模块）
    python tools/dev_run.py none                    # 只卸载当前模块
    python tools/dev_run.py status                  # 看加载器最近一次的结果（含运行时错误）
"""
import json
import os
import shutil
import sys
import time

DEV_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6\reframework\data\sf6ai\dev"
RESULT = os.path.join(DEV_DIR, "result.json")


def read_result():
    try:
        with open(RESULT, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main():
    arg = sys.argv[1]
    os.makedirs(DEV_DIR, exist_ok=True)
    if arg == "status":
        print(json.dumps(read_result(), ensure_ascii=False, indent=2))
        return 0

    name = ""
    if arg != "none":
        name = os.path.basename(arg)
        shutil.copyfile(arg, os.path.join(DEV_DIR, name))
    version = time.time_ns() // 1_000_000
    with open(os.path.join(DEV_DIR, "control.json"), "w") as f:
        json.dump({"version": version, "file": name}, f)

    deadline = time.time() + 5
    while time.time() < deadline:
        result = read_result()
        if result and result.get("version") == version:
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        time.sleep(0.1)
    print("加载器 5 秒内没有响应：sf6ai_dev.lua 加载了吗？游戏在运行吗？")
    return 2


if __name__ == "__main__":
    sys.exit(main())
