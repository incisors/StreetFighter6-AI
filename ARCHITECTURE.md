# Street Fighter 6 Option-based RL 系统架构

## 🏗️ 整体架构

```
┌─────────────────────────────────────────────────────────────┐
│                    Street Fighter 6 游戏                     │
└────────────────┬────────────────────────────┬────────────────┘
                 │ 屏幕输出                    │ 虚拟输入
                 ↓                            ↑
┌────────────────────────────────┐  ┌─────────────────────────┐
│   yolo_state.py (视觉识别)      │  │  gamepad_agent.py       │
│  ┌──────────────────────────┐  │  │  (游戏控制)              │
│  │ SF6Vision                │  │  │  ┌────────────────────┐ │
│  │ - YOLO检测               │  │  │  │ SF6Controller      │ │
│  │ - 跳跃/倒地检测           │  │  │  │ - 虚拟手柄         │ │
│  └──────────────────────────┘  │  │  │ - 指令系统         │ │
│  ┌──────────────────────────┐  │  │  │ - 连招封装         │ │
│  │ HUDReader                │  │  │  └────────────────────┘ │
│  │ - HP识别                 │  │  └─────────────────────────┘
│  │ - Drive槽识别            │  │                ↑
│  │ - Super等级识别          │  │                │ 执行Option
│  └──────────────────────────┘  │                │
│  ┌──────────────────────────┐  │  ┌─────────────────────────┐
│  │ RLStatePacker ⭐         │  │  │ rl_options.py           │
│  │ - 生成26维向量           │──┼─→│ (Option系统)             │
│  │ - 命中检测 [23-25]       │  │  │  ┌────────────────────┐ │
│  └──────────────────────────┘  │  │  │ OptionManager      │ │
└────────────────────────────────┘  │  │ - 16个Options       │ │
                                    │  │ - 命中确认连招      │ │
                 ┌──────────────────┤  └────────────────────┘ │
                 │ 状态向量[26]     │                          │
                 ↓                  └─────────────────────────┘
┌────────────────────────────────────────────────────────────┐
│   rl_environment.py (训练环境) ⭐                            │
│  ┌────────────────────────────────────────────────────────┐│
│  │ SF6Environment                                         ││
│  │ - 整合视觉、控制、Option                                ││
│  │ - 状态获取 get_state()                                 ││
│  │ - 动作执行 step(option_idx)                            ││
│  │ - 奖励计算 RewardFunction                              ││
│  └────────────────────────────────────────────────────────┘│
│  ┌────────────────────────────────────────────────────────┐│
│  │ RewardFunction ⭐                                       ││
│  │ - 命中确认奖励: +50                                     ││
│  │ - 伤害奖励: +100 * damage                              ││
│  │ - 连击倍数: +2 * (combo-1) * damage                   ││
│  │ - 回合胜利: +1000                                       ││
│  └────────────────────────────────────────────────────────┘│
└──────────────────┬─────────────────────────────────────────┘
                   │ (state, reward, done)
                   ↓
┌────────────────────────────────────────────────────────────┐
│   rl_agent.py (PPO智能体) ⭐                                 │
│  ┌────────────────────────────────────────────────────────┐│
│  │ PPOAgent                                               ││
│  │ ┌────────────────┐  ┌────────────────┐                ││
│  │ │ PolicyNetwork  │  │ ValueNetwork   │                ││
│  │ │ 26 → 256 → 128 │  │ 26 → 256 → 1   │                ││
│  │ │ → 16 (Options) │  │ (状态价值)      │                ││
│  │ └────────────────┘  └────────────────┘                ││
│  │                                                        ││
│  │ - PPO裁剪目标                                           ││
│  │ - GAE优势估计                                           ││
│  │ - 熵正则化                                              ││
│  └────────────────────────────────────────────────────────┘│
└────────────────────────────────────────────────────────────┘
                   ↑
                   │ 控制训练流程
                   │
┌────────────────────────────────────────────────────────────┐
│   train.py (训练脚本)                                       │
│  - Episode循环                                             │
│  - 网络更新                                                 │
│  - 模型保存                                                 │
│  - 日志记录                                                 │
└────────────────────────────────────────────────────────────┘
```

---

## 📦 模块详解

### 1. **rl_options.py** - Option系统（连招抽象层）

**核心类**:
- `Option` (抽象基类)
  - `can_initiate()`: 判断是否可启动
  - `execute_step()`: 执行一步
  - `should_terminate()`: 判断是否提前终止
  
**16个具体Options**:
```
移动类 (5个):
  0. WalkForward      - 前进
  1. WalkBackward     - 后退
  2. JumpForward      - 前跳
  3. CrouchBlock      - 蹲防
  4. DoNothing        - 等待

基础攻击 (3个):
  5. LightPunch       - 轻拳（试探）
  6. MediumPunch      - 中拳
  7. HeavyPunch       - 重拳

特殊技 (2个):
  8. DriveImpact      - Drive Impact
  9. Throw            - 投技

本田连招 (6个):
  10. HondaLightCombo  - 轻连招
  11. HondaMediumCombo - 中连招（含命中确认）
  12. HondaHeavyCombo  - 重连招
  13. Honda236L        - 轻掌击
  14. Honda236M        - 中掌击
  15. Honda46M         - 中头槌
```

**关键Option: HitConfirmComboOption**
```python
Phase 0: 轻拳试探 (3帧)
Phase 1: 检查血量[23]-[25] > 0.005
  ├─ 命中 → Phase 2: 跟进重连招
  └─ 未命中 → 立即终止
```

---

### 2. **rl_agent.py** - PPO强化学习智能体

**网络架构**:

```
PolicyNetwork:
  Input(26) → Linear(256) → LayerNorm → ReLU → Dropout(0.1)
           → Linear(256) → LayerNorm → ReLU → Dropout(0.1)
           → Linear(128) → LayerNorm → ReLU
           → Linear(16)  → Softmax
  
  输出: 16个Option的概率分布

ValueNetwork:
  Input(26) → Linear(256) → LayerNorm → ReLU
           → Linear(256) → LayerNorm → ReLU
           → Linear(128) → ReLU
           → Linear(1)
  
  输出: 状态价值V(s)
```

**PPO算法关键组件**:
1. **裁剪目标**:
   ```python
   ratio = exp(new_log_prob - old_log_prob)
   loss = -min(ratio * advantage, 
               clip(ratio, 1-ε, 1+ε) * advantage)
   ```

2. **GAE优势估计**:
   ```python
   δ_t = r_t + γ*V(s_{t+1}) - V(s_t)
   A_t = Σ (γλ)^l * δ_{t+l}
   ```

3. **熵正则化**:
   ```python
   H = -Σ π(a|s) * log π(a|s)
   loss_total = loss_policy - β * H
   ```

---

### 3. **rl_environment.py** - 训练环境

**核心功能**:

```python
class SF6Environment:
    def reset() -> state[26]:
        """重置环境，返回初始状态"""
    
    def step(option_idx) -> (next_state, reward, done, info):
        """
        1. 执行Option（可能多帧）
        2. 计算奖励
        3. 判断是否结束
        """
    
    def get_valid_actions() -> List[int]:
        """返回当前可用的Option索引"""
```

**RewardFunction奖励设计**:

| 事件 | 奖励 | 权重 | 说明 |
|------|------|------|------|
| 造成伤害 | +100 * damage | 100.0 | 基础伤害奖励 |
| **轻拳命中** | **+50** | **hit_confirm** | **命中确认奖励⭐** |
| 连击 | +2 * (n-1) * damage | combo_multiplier | n=连击数 |
| 受到伤害 | -50 * damage | -50.0 | 受伤惩罚 |
| 回合胜利 | +1000 | 1000.0 | 胜利奖励 |
| 回合失败 | -500 | -500.0 | 失败惩罚 |
| Drive消耗 | -5 * usage | -5.0 | 资源管理 |
| 墙压 | -2 | -2.0 | 位置惩罚 |
| 时间 | -0.1 | -0.1 | 鼓励主动 |

**奖励计算示例**:
```python
# 轻拳命中（5%伤害）
reward = 100 * 0.05 + 50 = 55

# 3连击（每次5%伤害）
第1击: 100 * 0.05 + 50 = 55
第2击: 100 * 0.05 + 50 + 2*1*5 = 65  (+连击奖励)
第3击: 100 * 0.05 + 50 + 2*2*5 = 75
总计: 195
```

---

### 4. **train.py** - 训练主循环

**训练流程**:

```python
for episode in range(num_episodes):
    state = env.reset()
    
    while not done:
        # 1. 获取有效动作
        valid_actions = env.get_valid_actions()
        
        # 2. 选择动作（探索）
        action, log_prob = agent.select_action(state, valid_actions)
        
        # 3. 执行动作
        next_state, reward, done, info = env.step(action)
        
        # 4. 存储经验
        agent.store_transition(state, action, reward, next_state, done, log_prob)
        
        state = next_state
    
    # 5. 定期更新网络
    if episode % update_frequency == 0:
        agent.update(batch_size=64, epochs=4)
    
    # 6. 定期保存模型
    if episode % save_frequency == 0:
        agent.save(f'models/model_episode_{episode}.pth')
```

**日志系统**:
- `logs/run_YYYYMMDD_HHMMSS/training.log` - 详细日志
- `logs/run_YYYYMMDD_HHMMSS/metrics.json` - 训练指标

---

## 🔑 核心创新点

### 1. **Option-based动作空间**
传统RL: 原子动作（↑↓←→ABXY）→ 动作空间巨大，难训练

Option-based RL: 高层次动作（连招、战术）→ 动作空间缩小到16个，易训练

### 2. **命中确认奖励机制**
利用26维向量的[23-25]血量历史通道：
```python
hit_detected = state[23] - state[25] > 0.005
if hit_detected and '轻/中拳':
    reward += 50  # 额外奖励
```

这强化了"试探性攻击命中后追击"的行为模式。

### 3. **动态Option可用性**
每个Option有`can_initiate(state)`方法，根据：
- 距离
- 资源（血量、Drive、Super）
- 物理状态（跳跃、倒地）

动态决定是否可用，避免无效动作。

### 4. **提前终止机制**
每个Option有`should_terminate(state)`方法：
```python
# 例如：对手跳跃时取消地面连招
def should_terminate(self, state):
    return state[18] > 0.5  # 对手在空中
```

提高AI适应性。

---

## 📊 26维状态向量映射

| 索引 | 维度 | 来源 | 用途 |
|------|------|------|------|
| 0-1  | Self位置 | YOLO bbox | 自身定位 |
| 2-3  | Self速度 | 帧差分 | 移动检测 |
| 4-5  | Self形变 | bbox变化率 | 出招检测 |
| 6    | Self墙距 | bbox.x / screen_width | 墙压判断 |
| 7    | Self跳跃 | bbox.y阈值 | 空中/地面 |
| 8    | Self HP | HUD透视变换 | 生命管理 |
| 9    | Self Drive | HSV颜色检测 | 资源管理 |
| 10   | Self Super | 模板匹配 | 必杀技可用性 |
| 11-18| Opponent物理 | 同上 | 对手状态 |
| 19-21| Opponent资源 | 同上 | 对手资源 |
| 22   | 距离 | bbox_opp.x - bbox_self.x | 距离控制 |
| **23** | **对手HP[t-2]** | **历史队列** | **命中检测⭐** |
| **24** | **对手HP[t-1]** | **历史队列** | **命中检测⭐** |
| **25** | **对手HP[t]** | **当前帧** | **命中检测⭐** |

---

## 🚀 使用流程

### 快速开始

1. **安装依赖**:
   ```bash
   pip install -r requirements.txt
   ```

2. **运行演示**（不需要游戏）:
   ```bash
   python demo.py
   ```

3. **开始训练**:
   ```bash
   python train.py --mode train --episodes 1000
   ```
   或使用快速启动脚本:
   ```bash
   quick_start.bat
   ```

4. **评估模型**:
   ```bash
   python train.py --mode eval --eval-model models/model_final.pth
   ```

---

## 🔧 扩展指南

### 添加新角色

1. 在`gamepad_agent.py`添加连招函数:
   ```python
   def ryu_hadoken_combo(self):
       self.do_236('LP')  # 波动拳
       time.sleep(0.5)
       self.do_623('MP')  # 升龙拳
   ```

2. 在`rl_options.py`创建Option:
   ```python
   class RyuHadokenComboOption(Option):
       def execute_step(self, controller, state):
           if self._execution_step == 0:
               controller.ryu_hadoken_combo()
           ...
   ```

3. 添加到`OptionManager.options`列表

### 自定义奖励函数

修改`rl_environment.py`中的`RewardFunction.weights`:
```python
self.weights = {
    'hit_damage': 200.0,      # 增加伤害奖励
    'hit_confirm': 100.0,     # 强化命中确认
    'combo_multiplier': 3.0,  # 鼓励更长连招
    ...
}
```

### 调整网络结构

修改`rl_agent.py`:
```python
PolicyNetwork(
    state_dim=26,
    action_dim=16,
    hidden_dim=512  # 增大网络容量
)
```

---

## 📈 预期训练效果

| Episode | 平均奖励 | 胜率 | 最大连击 | 说明 |
|---------|---------|------|---------|------|
| 0-100   | -50~0   | 0%   | 0-1     | 随机探索 |
| 100-300 | 0~50    | 10%  | 1-2     | 学习基础攻击 |
| 300-600 | 50~150  | 30%  | 2-4     | 开始命中确认 |
| 600-1000| 150~300 | 50%+ | 4-6     | 掌握连招 |

---

## 🐛 常见问题

1. **GPU内存不足**: 减小`batch_size`或`hidden_dim`
2. **训练不收敛**: 降低学习率，增加`entropy_coef`
3. **Option无法执行**: 检查`can_initiate()`条件是否过严
4. **奖励不增长**: 简化场景（对手设为dummy），验证基础功能

---

## 📚 参考论文

- [PPO: Proximal Policy Optimization](https://arxiv.org/abs/1707.06347)
- [Options Framework](https://www.sciencedirect.com/science/article/pii/S0004370299000521)
- [Hierarchical RL](https://arxiv.org/abs/1604.06057)

---

**架构版本**: v1.0  
**最后更新**: 2024-01-14
