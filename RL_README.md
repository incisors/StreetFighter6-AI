# Street Fighter 6 Option-based Reinforcement Learning

## 🎮 项目概述

这是一个基于**Option-based强化学习**的Street Fighter 6 AI训练系统，专注于学习**"出招确认击中再跟上连招"**的核心战斗技巧。

### 核心特性

- ✅ **Option-based RL**: 将连招封装为高层次动作，简化动作空间
- ✅ **命中确认奖励**: 专门设计的奖励函数，强化"确认击中后追加连招"的行为
- ✅ **26维状态向量**: 包含位置、速度、资源、命中检测等完整游戏信息
- ✅ **PPO算法**: 使用稳定高效的Proximal Policy Optimization
- ✅ **本田专属连招**: 预置轻/中/重连招，可扩展到其他角色

---

## 📁 项目结构

```
StreetFighter6-AI/
├── yolo_state.py          # YOLO视觉识别 + 26维状态提取
├── gamepad_agent.py       # 游戏控制 + 连招封装
├── rl_options.py          # Option系统（连招封装为高层动作）
├── rl_agent.py            # PPO智能体（策略网络 + 价值网络）
├── rl_environment.py      # 训练环境（整合状态、控制、奖励）
├── train.py               # 主训练脚本
├── config.yaml            # 配置文件
├── RL_README.md           # 本文档
├── quick_start.bat        # Windows快速启动脚本
├── yolov8n.pt             # YOLO模型
├── models/                # 模型保存目录
└── logs/                  # 训练日志目录
```

---

## 🚀 快速开始

### 1. 安装依赖

```bash
pip install torch torchvision ultralytics opencv-python mss numpy vgamepad pyyaml
```

**依赖说明:**
- `torch`: PyTorch深度学习框架
- `ultralytics`: YOLOv8模型
- `opencv-python`: 图像处理
- `mss`: 屏幕捕获
- `vgamepad`: 虚拟手柄
- `pyyaml`: 配置文件解析

### 2. 准备游戏环境

1. 启动 Street Fighter 6
2. 进入训练模式（Training Mode）
3. 选择本田（E. Honda）作为P1角色
4. 确保游戏运行在第2个显示器（或修改 `config.yaml` 中的 `monitor_index`）
5. 设置游戏为窗口化/无边框模式，分辨率建议1920x1080

### 3. 开始训练

**方法一：使用快速启动脚本（Windows）**
```bash
quick_start.bat
```

**方法二：使用Python命令**
```bash
# 基础训练（1000 episodes）
python train.py --mode train --episodes 1000

# 自定义训练参数
python train.py \
  --mode train \
  --episodes 2000 \
  --max-steps 1800 \
  --update-freq 10 \
  --save-freq 100 \
  --monitor 2
```

**方法三：从checkpoint恢复训练**
```bash
python train.py --mode train --resume models/model_episode_500.pth
```

### 4. 评估模型

```bash
# 评估最终模型
python train.py --mode eval --eval-model models/model_final.pth

# 评估特定checkpoint
python train.py --mode eval --eval-model models/model_episode_1000.pth --eval-episodes 20
```

---

## 🎯 Option系统详解

### 什么是Option？

Option是**一组原子动作的序列**，封装了完整的战术意图。例如：
- `LightPunchOption`: 快速试探性轻拳
- `HondaLightComboOption`: 后下LP x3 → 上HK（完整连招）
- `HitConfirmComboOption`: 轻拳试探 → 确认命中 → 重连招（核心战术！）

### 可用Options列表

| ID | Option名称 | 描述 | 用途 |
|----|-----------|------|------|
| 0  | WalkForward | 前进20帧 | 接近对手 |
| 1  | WalkBackward | 后退15帧 | 拉开距离 |
| 2  | JumpForward | 前跳 | 跨越弹道 |
| 3  | CrouchBlock | 蹲防30帧 | 防御 |
| 4  | DoNothing | 等待10帧 | 观察 |
| 5  | LightPunch | 轻拳 | 快速试探 |
| 6  | MediumPunch | 中拳 | 中距离攻击 |
| 7  | HeavyPunch | 重拳 | 高伤害 |
| 8  | DriveImpact | Drive Impact | 破防 |
| 9  | Throw | 投技 | 近距离投 |
| 10 | HondaLightCombo | 轻连招 | 下段确认 |
| 11 | HondaMediumCombo | 中连招 | 中距离确认 |
| 12 | HondaHeavyCombo | 重连招 | 高伤害组合 |
| 13 | Honda236L | 轻掌击 | 弹道技 |
| 14 | Honda236M | 中掌击 | 强化弹道 |
| 15 | Honda46M | 中头槌 | 突进 |

### 核心Option: HitConfirmCombo

这是最重要的Option，实现"出招确认击中再跟上连招"：

```python
Phase 0: 出轻拳试探
Phase 1: 检测血量变化 → 判断是否命中
Phase 2: 
  - 如果命中 → 跟进重连招
  - 如果未命中 → 立即停止，避免硬直被反击
```

---

## 📊 26维状态向量详解

| 索引 | 维度 | 描述 | 用途 |
|------|------|------|------|
| 0-1  | Self位置 | 宽度、高度（归一化） | 自身定位 |
| 2-3  | Self速度 | vx, vy | 移动状态 |
| 4-5  | Self形变 | dw, dh | 出招/下蹲检测 |
| 6    | Self墙距 | 离墙距离 | 墙压判断 |
| 7    | Self跳跃 | 0/1 | 空中/地面 |
| 8-10 | Self资源 | HP, Drive, Super | 资源管理 |
| 11-18| Opponent物理 | 位置/速度/形变/跳跃 | 对手状态 |
| 19-21| Opponent资源 | HP, Drive, Super | 对手资源 |
| 22   | 相对距离 | 水平距离 | 距离控制 |
| **23-25** | **命中检测** | **[t-2, t-1, t]血量** | **核心！确认命中** |

### 命中检测机制

```python
hit_detected = state[23] - state[25] > 0.005
# state[23]: 对手上一帧血量
# state[25]: 对手当前血量
# 差值 > 0.5% → 确认命中！
```

---

## 🏆 奖励函数设计

### 奖励权重配置

```yaml
hit_damage: 100.0        # 造成伤害 → +100 * 伤害量
take_damage: -50.0       # 受到伤害 → -50 * 伤害量
hit_confirm: 50.0        # 命中确认 → +50（额外奖励）
combo_multiplier: 2.0    # 连击倍数 → +2 * (连击数-1) * 伤害
round_win: 1000.0        # 回合胜利 → +1000
round_lose: -500.0       # 回合失败 → -500
```

### 核心设计：命中确认奖励

当使用轻/中拳或HitConfirmCombo并命中时，除了基础伤害奖励外，额外给予**+50分**奖励，强化"试探性攻击命中"的行为模式。

### 连击倍数奖励

```
连击数 | 额外奖励
------|--------
1击   | 0
2击   | +2 * 伤害
3击   | +4 * 伤害
4击   | +6 * 伤害
```

这鼓励AI学习长连招。

---

## 🔧 超参数调优

### 学习率

```yaml
lr_policy: 0.0003   # 策略网络学习率（推荐范围: 1e-4 ~ 5e-4）
lr_value: 0.001     # 价值网络学习率（推荐范围: 5e-4 ~ 2e-3）
```

**调优建议:**
- 如果训练不稳定（奖励波动大）→ 降低学习率
- 如果训练太慢 → 适当提高学习率

### PPO参数

```yaml
clip_epsilon: 0.2    # 裁剪参数（推荐范围: 0.1 ~ 0.3）
entropy_coef: 0.01   # 熵系数（推荐范围: 0.001 ~ 0.05）
gamma: 0.99          # 折扣因子（推荐范围: 0.95 ~ 0.99）
```

**调优建议:**
- `clip_epsilon`: 越大越激进，越小越保守
- `entropy_coef`: 越大探索越多，越小越倾向已知策略
- `gamma`: 越大越重视长期奖励

### 训练频率

```yaml
update_frequency: 10   # 每10个episode更新一次网络
batch_size: 64        # 批次大小
update_epochs: 4      # 每次更新训练4轮
```

**调优建议:**
- GPU显存充足 → 增大 `batch_size` (128, 256)
- 训练不稳定 → 增加 `update_epochs` (6, 8)

---

## 📈 训练监控

### 日志文件

训练时会在 `logs/run_YYYYMMDD_HHMMSS/` 目录下生成：

1. **training.log**: 详细训练日志
   ```
   [2024-01-14 10:30:15] Episode 100/1000
   [2024-01-14 10:30:15]   Total reward: 234.56
   [2024-01-14 10:30:15]   Damage dealt: 45.3%
   [2024-01-14 10:30:15]   Max combo: 5 hits
   ```

2. **metrics.json**: 可视化指标
   ```json
   {
     "episode_rewards": [12.3, 45.6, ...],
     "win_rate": [0.0, 0.1, 0.2, ...],
     "policy_loss": [0.45, 0.32, ...]
   }
   ```

### 关键指标

- **Episode Reward**: 单局总奖励（目标: >200）
- **Damage Dealt**: 平均伤害输出（目标: >40%）
- **Max Combo**: 最大连击数（目标: >5）
- **Policy Loss**: 策略损失（应逐渐下降）
- **Entropy**: 熵值（应缓慢下降，不要太快到0）

---

## 🛠️ 故障排除

### 常见问题

#### 1. 无法捕获游戏画面
**症状**: `ValueError: No frame captured`

**解决方案**:
- 检查 `monitor_index` 是否正确
- 确保游戏运行在指定显示器
- 尝试将游戏设为窗口化模式

#### 2. YOLO检测失败
**症状**: 状态向量全为0或NaN

**解决方案**:
- 确保游戏在Training Mode，不在菜单界面
- 调整 `yolo_period` 参数（减少到1帧）
- 降低 `conf_th` 置信度阈值（从0.3降到0.2）

#### 3. 虚拟手柄不工作
**症状**: AI没有输入到游戏

**解决方案**:
- 确保已安装 ViGEmBus 驱动
- 重启电脑后重试
- 检查游戏输入设置，确认识别到虚拟手柄

#### 4. 训练奖励不增长
**症状**: 训练100+ episodes后奖励仍为负数

**解决方案**:
- 增加 `entropy_coef` 鼓励探索（0.01 → 0.05）
- 降低 `update_frequency` 更频繁更新（10 → 5）
- 检查奖励函数权重是否合理
- 尝试从简单场景开始（对手设为站桩dummy）

#### 5. GPU内存不足
**症状**: `RuntimeError: CUDA out of memory`

**解决方案**:
- 减小 `batch_size` (64 → 32)
- 减小 `hidden_dim` (256 → 128)
- 使用CPU训练（修改 `device: 'cpu'`）

---

## 🔬 高级功能

### 自定义Option

在 `rl_options.py` 中添加新Option:

```python
class CustomComboOption(Option):
    def __init__(self):
        super().__init__("CustomCombo")
    
    def can_initiate(self, state: np.ndarray) -> bool:
        # 定义启动条件
        distance = state[22]
        return 0.2 < distance < 0.4
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            # 执行你的连招
            controller.step(['MP'], frames=5)
            controller.do_236('LK')
            self._execution_step = 50
            return True
        return False
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 定义提前终止条件
        return state[18] > 0.5  # 对手跳跃时取消
    
    def get_expected_duration(self) -> int:
        return 50
```

然后在 `OptionManager.__init__()` 中添加到 `self.options` 列表。

### 多角色支持

1. 在 `gamepad_agent.py` 中添加新角色的连招函数
2. 在 `rl_options.py` 中创建对应的Option类
3. 训练时选择对应角色

### 对抗训练

修改 `rl_environment.py`，加载两个智能体进行自对弈：

```python
class SelfPlayEnvironment(SF6Environment):
    def __init__(self, agent_p1, agent_p2):
        super().__init__()
        self.agent_p1 = agent_p1
        self.agent_p2 = agent_p2
    
    # 实现P1/P2交替决策逻辑...
```

---

## 📚 参考资料

### 论文
- **PPO**: [Proximal Policy Optimization Algorithms](https://arxiv.org/abs/1707.06347)
- **Options Framework**: [Between MDPs and semi-MDPs](https://people.cs.umass.edu/~barto/courses/cs687/Sutton-Precup-Singh-AIJ99.pdf)

### 代码参考
- YOLOv8: https://github.com/ultralytics/ultralytics
- vgamepad: https://github.com/yannbouteiller/vgamepad

---

## 📝 开发路线图

- [x] Option系统基础框架
- [x] PPO智能体实现
- [x] 命中确认奖励函数
- [x] 训练/评估脚本
- [ ] 多角色支持
- [ ] 自对弈训练
- [ ] Web可视化界面
- [ ] 预训练模型发布

---

## 🙋 常见问题 (FAQ)

**Q: 训练需要多久？**
A: 在RTX 3080上，1000 episodes约需要8-12小时（取决于每局长度）。

**Q: 需要什么硬件配置？**
A: 最低：GTX 1060 6GB + 16GB RAM。推荐：RTX 3070+ + 32GB RAM。

**Q: 可以用CPU训练吗？**
A: 可以，但速度会慢5-10倍。修改 `config.yaml` 中的 `device: 'cpu'`。

**Q: 如何加速训练？**
A: 
1. 增大 `frame_skip` (4 → 8)
2. 减少 `max_episode_steps` (1800 → 900)
3. 使用多GPU并行训练（需修改代码）

**Q: 模型能迁移到其他角色吗？**
A: 部分可以。移动/防御类Option通用，但连招Option需要重新设计。

---

## 📄 许可证

MIT License - 详见 LICENSE 文件

---

## 🤝 贡献

欢迎提交Issue和Pull Request！

**联系方式**: [在此添加你的联系方式]

---

**Happy Training! 🥊**
