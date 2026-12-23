"""实时读记录器正在写的那份 CSV，给 bot 当"眼睛"。

记录器每个逻辑帧写一行并立刻落盘（sf6ai_recorder.lua 的 FLUSH_EVERY = 1），
这里盯着文件末尾，把新行解析成 {列名: 数值}。

用法：
    live = Live()
    row = live.wait()      # 等到下一个逻辑帧；超时返回 None
    row["p1_pos_x"]

直接运行是测量模式：打印每秒收到多少行、行与行之间的到达间隔。
    python tools/live.py
"""
import glob
import os
import time

DATA_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6\reframework\data\sf6ai"


def parse(cell):
    if cell == "":
        return None
    try:
        return int(cell)
    except ValueError:
        return float(cell)


class Live:
    def __init__(self):
        self.path = None
        self.file = None
        self.header = None
        self.buf = b""
        self.row = None        # 最新一行
        self.fresh = []        # 最近一次 poll 读到的所有行（多于 1 行说明 Python 这边落后了）
        self.new_rows = 0
        self.last_data = 0.0   # 最近一次读到数据的时刻
        self._open_newest()
        # 文件里已有的行是过去的事：跳过，只解析最后一行当"当前状态"，之后 poll 只给新行
        lines = self.file.read().split(b"\n")
        self.buf = lines.pop()
        if lines:
            self.header = self._cells(lines[0])
        if len(lines) > 1:
            self.row = dict(zip(self.header, map(parse, self._cells(lines[-1]))))

    def _open_newest(self):
        # 文件名是 rec_<加载时间>_<序号>.csv，按名字排序最后一个就是最新的
        files = sorted(glob.glob(os.path.join(DATA_DIR, "rec_*_*.csv")))
        if not files or files[-1] == self.path:
            return
        if self.file:
            self.file.close()
        self.path = files[-1]
        self.file = open(self.path, "rb")
        self.header, self.buf = None, b""

    @staticmethod
    def _cells(line):
        return line.rstrip(b"\r").decode("ascii").split(",")   # Lua 按文本模式写，行尾是 \r\n

    def poll(self):
        """读入新写入的行；返回最新一行，没有新行返回 None。"""
        data = self.file.read()
        now = time.perf_counter()
        if not data:
            if now - self.last_data > 0.3:   # 这份文件停了：可能已经换了新文件
                self.last_data = now
                self._open_newest()
            return None
        self.last_data = now
        lines = (self.buf + data).split(b"\n")
        self.buf = lines.pop()               # 最后一段可能是没写完的半行
        self.fresh = []
        for line in lines:
            cells = self._cells(line)
            if self.header is None:
                self.header = cells
            else:
                self.row = dict(zip(self.header, map(parse, cells)))
                self.fresh.append(self.row)
        self.new_rows = len(self.fresh)
        return self.row if self.fresh else None

    def wait(self, timeout=1.0):
        """等到下一个逻辑帧。"""
        deadline = time.perf_counter() + timeout
        while True:
            row = self.poll()
            if row is not None:
                return row
            if time.perf_counter() > deadline:
                return None
            time.sleep(0.0005)


if __name__ == "__main__":
    live = Live()
    print("读", live.path)
    arrivals, batches, start = [], [], time.perf_counter()
    while time.perf_counter() - start < 5:
        if live.wait(0.5) is not None:
            arrivals.append(time.perf_counter())
            batches.append(live.new_rows)
    if len(arrivals) < 2:
        print("5 秒内没有新行：对局逻辑没在跑，或游戏暂停了")
    else:
        gaps = sorted((b - a) * 1000 for a, b in zip(arrivals, arrivals[1:]))
        print(f"5 秒内到达 {len(arrivals)} 批，共 {sum(batches)} 行，每批最多 {max(batches)} 行")
        print(f"到达间隔 ms：中位 {gaps[len(gaps) // 2]:.1f}，最大 {gaps[-1]:.1f}")
        print("最新一行：stage_timer", live.row["stage_timer"], "p1_pos_x", live.row["p1_pos_x"])
