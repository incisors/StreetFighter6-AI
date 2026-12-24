# StreetFighter6-AI

让脚本在《街头霸王 6》（Steam 版）里操控本田：自己走位、牵制、打连招、压起身，也会对空、精防和拆投。对面可以是电脑，也可以是你自己。

脚本直接读游戏内存里的帧数据，按概率决策树出招，没有用到神经网络。每一步怎么选，见 [出招策略与决策树](docs/STRATEGY.md)。

> **适用于对战。**

## 需要什么

- Windows、Steam 版《街头霸王 6》
- [REFramework](https://github.com/praydog/REFramework)：让游戏能运行 Lua 脚本
- Python 3（在 3.12 上测试过）和 `vgamepad`：脚本用虚拟 Xbox 手柄按键，不改游戏内存。安装 `vgamepad` 时会一起装 ViGEmBus 驱动
- 脚本操控的一方必须选**本田**，操作类型选**经典**。脚本不会检查角色，选错了会乱按。对手可以是任何角色

## 安装（只做一次）

1. 从 [REFramework-nightly](https://github.com/praydog/REFramework-nightly/releases) 下载压缩包，只把其中的 `dinput8.dll` 放进游戏目录（`StreetFighter6.exe` 所在的文件夹）。启动一次游戏，会生成 `reframework` 文件夹。

2. 下载本项目，把加载器复制进游戏（PowerShell）：

   ```powershell
   git clone https://github.com/incisors/StreetFighter6-AI.git
   cd StreetFighter6-AI
   python -m pip install vgamepad
   $game = "C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6"
   New-Item -ItemType Directory -Force "$game\reframework\autorun" | Out-Null
   Copy-Item lua\sf6ai_dev.lua "$game\reframework\autorun\"
   ```

3. 游戏不在上面这个默认位置的话，把 `tools/dev_run.py` 和 `tools/assist.py` 开头的 `DEV_DIR` 改成你的路径。

4. 重启游戏，进到主菜单后检查加载器有没有响应：

   ```powershell
   python -X utf8 tools\dev_run.py none
   ```

   输出里有 `"ok": true` 就是装好了。

5. 可选：用仓库里已经学好的对手招式表开局，不用从头学。**会覆盖你自己学到的表**，只在第一次安装时做：

   ```powershell
   Copy-Item data\parry_table.json "$game\reframework\data\sf6ai\dev\"
   ```

## 使用

### 让脚本打电脑（推荐）

1. 进入**训练模式**，1P 选本田（经典操作），2P 选任意角色。
2. 打开训练菜单，在木桩（2P）的设置里把它改成由**电脑（CPU）**控制，再选电脑等级。菜单文字可能随游戏版本变化。
3. 在项目目录里启动脚本：

   ```powershell
   python -X utf8 tools\parry.py
   ```

4. 看到"开始工作（Ctrl+C 退出）"后回到游戏，1P 就会自己打。终端会逐条打印它做了什么、结果如何。**游戏窗口要一直在前台**：切到别的窗口时游戏不读手柄，脚本也会松开所有键。
5. 打完在终端按 **Ctrl+C** 停止。

### 自己和脚本打

步骤一样，只是 2P 由你用手柄或键盘控制。在训练模式里把木桩改成由玩家控制，或者直接用本地对战。虚拟手柄要分到 1P：如果你的手柄占着 1P，终端会提示虚拟手柄被分给了 2P，这时在游戏里把两个手柄换一下。

### 常用命令

| 命令 | 作用 |
|---|---|
| `python -X utf8 tools\parry.py` | 启动，控制 1P |
| `python -X utf8 tools\parry.py --player 2` | 启动，控制 2P（2P 要选本田） |
| `python -X utf8 tools\parry.py --no-neutral` | 只防守和反击，不主动走位、牵制 |
| `python -X utf8 tools\parry.py --no-combo` | 只防守，精防后不接连招，也不主动出招 |
| `python -X utf8 tools\parry.py --help` | 列出全部选项 |
| `python -X utf8 tools\dev_run.py status` | 查看游戏内模块的状态和运行时错误数 |
| `python -X utf8 tools\dev_run.py none` | 手动卸载游戏内的模块 |

## 入口和出口

```text
data/*.json（概率、连招）
      │
tools/parry.py  ← 入口：读配置、加载模块、发心跳、打印日志
      │
lua/sf6ai_dev.lua（游戏里的加载器）
      │
lua/dev/parry.lua ── 每个逻辑帧：读状态 → frame_end() 决策 → pad_out.txt
      │
tools/pad_send.py ── 读到新的一帧就用虚拟手柄按键 → 游戏（固定晚 2 帧）
```

**入口**
- 命令行入口是 `tools/parry.py` 的 `main()`。
- 游戏内的决策入口是 `lua/dev/parry.lua` 的 `frame_end()`，挂在 `app.BattleFlow::UpdateFrameEnd` 上，每个逻辑帧运行一次。

**出口**
- 按键只从虚拟手柄发出（`tools/pad_send.py`），主程序不写游戏内存。
- 从决定到游戏读到比"下一帧"固定晚 2 帧，`parry.lua` 里所有卡点都按 `LAG` 提前决定。
- 正常停止：Ctrl+C，会自动卸载游戏内的模块。
- 意外停止：关掉终端或 Python 崩溃后，虚拟手柄随进程断开，不会有键一直按着。

**运行时产生的文件**在 `<游戏目录>\reframework\data\sf6ai\dev\`：

| 文件 | 内容 |
|---|---|
| `parry_log.csv` | 对手每一招：第几帧打到、怎么防的、结果 |
| `parry_combo_log.csv` | 我方每次出招：起手、距离、结果、段数 |
| `parry_table.json` | 边打边学的对手招式表。删掉就从头学 |
| `result.json` | 加载结果和运行时错误数 |

## 调整打法

所有概率都在 [`data/tuning.json`](data/tuning.json)，每一项都带说明，格式是 `"名字": [数值, "说明"]`。改完重新启动脚本就生效。

| 想要的效果 | 改哪几项 |
|---|---|
| 更凶 | 调高 `attack_near`、`attack_far`、`steal`、`fight_back` |
| 更稳 | 调低上面几项 |
| 多投 | 调高 `neu_throw`、`neu_grab`、`oki_throw`、`oki_grab` |
| 多精防 | 调高 `parry_*`，同时调高对应的 `parry_*_max` |
| 多对空 | 调高 `anti_air` |

其他配置：[`neutral.json`](data/neutral.json) 是牵制招和绿冲，[`assist_clips.json`](data/assist_clips.json) 是起手后的连招按键，[`enders.json`](data/enders.json) 是抛起后的收尾。

## 附带的数据

| 文件 | 内容 | 主程序用吗 |
|---|---|---|
| [`parry_table.json`](data/parry_table.json) | 学到的对手招式表覆盖 15 个角色、449 招，按“角色 ID → 动作 ID”存。是某一时刻的快照，不会自动更新 | 复制进游戏目录后才用（安装第 5 步） |
| [`moves_candidates.json`](data/moves_candidates.json) | 从 4 份回放录像里整理的本田出招片段：逐帧按键、距离、伤害 | 不用，供参考 |
| [`moves_verified.json`](data/moves_verified.json) | 上面的片段在训练模式里重放验证的结果 | 不用，供参考 |

这些文件只有帧数、距离、动作编号和按键，不含玩家名、账号或回放编号。原始录像没有放进仓库。

## 出问题时

| 现象 | 处理 |
|---|---|
| "加载器 5 秒内没有响应" | 确认游戏已启动并进入离线训练或本地对战，再检查 `reframework\autorun` 下是否有 `sf6ai_dev.lua`。在线对局期间加载器无法处理请求 |
| 脚本在运行，角色不动 | 确认选的是哪一方（`--player`），再用 `dev_run.py status` 看 `runtime_errors` 是不是 0 |
| 角色乱按、指令出不来 | 确认选的是本田、经典操作 |
| 游戏更新后失效 | 先更新 REFramework，再看 `dev_run.py status` 里的 `last_runtime_error`。帧数据是在 Steam build 25071972 前后实测的，更新后可能要重测 |

联网对战前请先停掉脚本，并把 `dinput8.dll` 移出游戏目录，完全关闭 REFramework。

## 测试

```powershell
python -X utf8 -m unittest discover -s tests
```

不需要开游戏。其中 5 个 Lua 测试需要先 `pip install lupa`，没装会自动跳过。

## 目录

| 路径 | 内容 |
|---|---|
| `tools/parry.py`、`lua/dev/parry.lua` | 主程序：命令行部分和游戏内部分 |
| `tools/pad_send.py` | 主程序的按键输出：虚拟手柄 |
| `lua/sf6ai_dev.lua` | 游戏内的热加载器 |
| `lua/sf6ai_recorder.lua` | 可选的逐帧记录器，把对局存成 CSV。主程序不依赖它 |
| `data/` | 概率和连招配置 |
| `docs/STRATEGY.md` | 出招策略与决策树 |
| `tools/`、`lua/` 里的其他文件 | 开发时用的探测、测量和录制工具（其中几个会直接写游戏输入），用法写在各文件开头 |
| `RL_README.md`、`ARCHITECTURE.md`、`WORKFLOW.md`、`rl_*.py`、`train.py`、`yolo_state.py` 等 | 早期的"看屏幕 + 强化学习"原型，和现在的主程序无关 |

许可证见 [LICENSE](LICENSE)。
