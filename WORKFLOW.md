# 训练工作流程详解

## 运行 `python train.py --mode train --episodes 1000` 时会发生什么？

### 🎯 前置条件（必须满足）

在运行训练之前，你需要：

1. ✅ **Street Fighter 6 游戏已启动**
2. ✅ **进入训练模式（Training Mode）**
3. ✅ **选择角色**：P1选本田（E. Honda），P2随意
4. ✅ **游戏运行在第2个显示器**（或修改 `--monitor 2` 参数）
5. ✅ **虚拟手柄驱动已安装**（ViGEmBus）
6. ✅ **游戏识别到虚拟手柄**

---

## 📋 完整执行流程

### Phase 1: 初始化阶段 (约10-15秒)

```
[启动] python train.py --mode train --episodes 1000
   ↓
[日志系统初始化]
   创建 logs/run_YYYYMMDD_HHMMSS/ 目录
   创建 training.log 和 metrics.json 文件
   ↓
[视觉系统初始化] - "Initializing SF6 Vision System..."
   1. 加载 yolov8n.pt 模型（需要约2-3秒）
   2. 初始化 mss 屏幕捕获
   3. 定位第2个显示器
   4. 配置 HUD 坐标（HP条、Drive槽、Super等级）
   5. 初始化 RLStatePacker（26维向量生成器）
   ↓
[控制系统初始化] - "Initializing SF6 Controller..."
   1. 创建 vgamepad 虚拟 Xbox 360 手柄
   2. 初始化按键映射（LP/MP/HP/LK/MK/HK）
   3. 设置帧率控制（60 FPS）
   ↓
[Option系统初始化] - "Initializing Option Manager..."
   加载 16 个 Options（移动、攻击、连招）
   ↓
[PPO Agent初始化] - "Initializing PPO agent..."
   1. 创建 PolicyNetwork (26 → 256 → 128 → 16)
   2. 创建 ValueNetwork (26 → 256 → 1)
   3. 初始化优化器（Adam）
   4. 检测 GPU（如果可用）
   ↓
[打印配置信息]
   - Episodes: 1000
   - Action space: 16 options
   - State space: 26 dimensions
   - Device: cuda / cpu
```

---

### Phase 2: 训练循环（主要阶段）

对于每个 Episode (共1000个)：

#### Step 1: Episode 重置

```python
[Episode 开始] episode 1/1000
   ↓
env.reset()
   1. 重置虚拟手柄（所有按键释放）
   2. 重置 Option Manager
   3. 重置奖励函数（清空连击计数器）
   4. 等待 0.5 秒（游戏稳定）
   ↓
[捕获初始状态]
   Vision.step()
      ↓ mss截图第2显示器
      ↓ resize到640x360
      ↓ YOLO检测 → 识别P1和P2的bbox
      ↓ 跳跃检测（根据y坐标）
   HUDReader.read()
      ↓ 透视变换提取HP条
      ↓ HSV颜色检测Drive槽
      ↓ 模板匹配识别Super等级
   RLStatePacker.pack()
      ↓ 计算位置、速度、形变
      ↓ 计算墙角距离
      ↓ 生成26维向量
   ↓
state[26] = [位置, 速度, 资源, 距离, 命中检测...]
```

#### Step 2: 单步循环（每个Episode最多1800步）

```python
while not done:
    ┌─────────────────────────────────────────────┐
    │ 1. 获取有效动作                              │
    └─────────────────────────────────────────────┘
    valid_actions = env.get_valid_actions()
    # 调用每个Option的can_initiate(state)方法
    # 例如：
    #   - WalkForward: 距离>0.2时可用
    #   - DriveImpact: Drive>0.3且距离0.2-0.4时可用
    #   - HondaHeavyCombo: 距离0.25-0.5且HP>0.4时可用
    
    ┌─────────────────────────────────────────────┐
    │ 2. Agent 选择动作（探索模式）                │
    └─────────────────────────────────────────────┘
    action, log_prob = agent.select_action(state, valid_actions, explore=True)
    # PolicyNetwork 前向传播
    #   state[26] → Linear(256) → ReLU → Linear(128) → Linear(16)
    #   → Softmax → 概率分布
    # 从概率分布中采样（训练时）或选最大（评估时）
    # 例如：选择 action=11 (HondaMediumCombo)
    
    ┌─────────────────────────────────────────────┐
    │ 3. 执行 Option                               │
    └─────────────────────────────────────────────┘
    next_state, reward, done, info = env.step(action)
    
    # env.step() 内部流程：
    OptionManager.select_option(11)  # HondaMediumCombo
       ↓
    option.can_initiate(state)  # 检查是否可启动
       ↓ 如果可以
    while not option_done:
        option.execute_step(controller, state)
           ↓
        controller.honda_medium_combo()  # 调用底层连招函数
           ↓ do_214('MP')  # ↓←↙ + MP
           ↓ drive_defense()  # MP+MK
           ↓ step(['MP'], frames=3)
           ↓ step(['HP'], frames=3)
           ↓ honda_heavy_combo()  # 跟进重连招
           ↓
        [等待 frame_skip=4 帧]
           ↓
        [更新状态] vision.step() + hud_reader.read() + state_packer.pack()
           ↓
        [检查是否提前终止] option.should_terminate(state)
           # 例如：对手跳跃时取消地面连招
    
    ┌─────────────────────────────────────────────┐
    │ 4. 计算奖励                                  │
    └─────────────────────────────────────────────┘
    reward_function.compute_reward(prev_state, action, next_state, "HondaMediumCombo")
    
    # 检查命中：
    hit_detected = next_state[23] - next_state[25] > 0.005
    # next_state[23] = 对手上一帧HP
    # next_state[25] = 对手当前HP
    
    if hit_detected:
        damage = prev_state[19] - next_state[19]
        reward += 100 * damage  # 基础伤害奖励
        
        if "Medium" in option_name:
            reward += 50  # ⭐ 命中确认额外奖励
        
        combo_count += 1
        reward += 2 * (combo_count - 1) * damage  # 连击倍数奖励
    
    # 例如：中拳命中（5%伤害）且触发3连击
    # reward = 100*0.05 + 50 + 2*2*0.05 = 5 + 50 + 0.2 = 55.2
    
    ┌─────────────────────────────────────────────┐
    │ 5. 存储经验                                  │
    └─────────────────────────────────────────────┘
    agent.store_transition(state, action, reward, next_state, done, log_prob)
    # 存入 ReplayBuffer (最多10000条)
    
    ┌─────────────────────────────────────────────┐
    │ 6. 判断是否结束                              │
    └─────────────────────────────────────────────┘
    if next_state[8] <= 0.01 or next_state[19] <= 0.01:
        done = True  # 任一方血量耗尽
        if next_state[19] <= 0.01:
            reward += 1000  # 胜利奖励
        else:
            reward -= 500   # 失败惩罚
    
    elif step_count >= 1800:
        done = True  # 超时（30秒）
    
    state = next_state
    step_count += 1
```

#### Step 3: Episode 结束后

```python
[Episode 统计]
   Total reward: 234.56
   Steps taken: 125
   Damage dealt: 45.3%
   Damage taken: 12.1%
   Max combo: 5 hits
   Termination: round_end / timeout
   
[每10个Episode更新网络]
if episode % 10 == 0:
    agent.update(batch_size=64, epochs=4)
    
    # 采样64条经验
    states, actions, rewards, next_states, dones, old_log_probs = buffer.sample(64)
    
    # 计算GAE优势
    for epoch in range(4):
        # 前向传播
        new_probs, new_log_probs = policy_net(states)
        values = value_net(states)
        
        # PPO裁剪损失
        ratio = exp(new_log_probs - old_log_probs)
        surr1 = ratio * advantages
        surr2 = clip(ratio, 1-0.2, 1+0.2) * advantages
        policy_loss = -min(surr1, surr2)
        
        # 价值损失
        value_loss = MSE(values, returns)
        
        # 反向传播
        optimizer.zero_grad()
        (policy_loss + value_loss).backward()
        optimizer.step()
    
    打印: Policy loss, Value loss, Entropy
   
[每100个Episode保存模型]
if episode % 100 == 0:
    agent.save('models/model_episode_100.pth')
    打印: ✓ Model saved
   
[每100个Episode打印摘要]
if episode % 100 == 0:
    最近100局统计:
      平均奖励: 156.34 (±45.23)
      平均伤害输出: 38.5%
      平均受伤: 22.3%
      最大连击: 7 击
      连击平均: 3.2 击
```

---

### Phase 3: 训练结束

```
[保存最终模型]
agent.save('models/model_final.pth')
   ↓
[保存训练指标]
保存 metrics.json（包含所有episode的奖励、损失曲线）
   ↓
[关闭环境]
controller.reset()  # 释放虚拟手柄
   ↓
[打印统计]
Training completed!
Total time: 8h 23m 15s
Total episodes: 1000
Final avg reward: 287.45
```

---

## 🖥️ 实时发生的事情

### 在游戏中你会看到：

1. **虚拟手柄自动操作游戏**
   - 角色会自动移动、攻击、防御
   - 执行连招（本田的掌击、头槌等）
   - 根据距离调整策略

2. **AI行为演化**
   - **前100 episodes**: 随机乱按，经常空挥
   - **100-300 episodes**: 开始学会基础移动和攻击
   - **300-600 episodes**: 学会命中确认（试探→确认→追击）
   - **600-1000 episodes**: 掌握连招，开始赢对手

3. **控制台输出**
   ```
   [2026-01-14 22:50:15] Episode 125/1000
   [2026-01-14 22:50:15]   Step  10: Action=WalkForward           Reward=  -0.10 HP: Self=100% Opp=98%
   [2026-01-14 22:50:16]   Step  20: Action=LightPunch            Reward= +55.00 HP: Self=100% Opp=93%
   [2026-01-14 22:50:17]   Step  30: Action=HondaMediumCombo      Reward=+165.00 HP: Self=100% Opp=78%
   ...
   [2026-01-14 22:50:45] Episode 125 finished:
   [2026-01-14 22:50:45]   Total reward: 287.50
   [2026-01-14 22:50:45]   Damage dealt: 52.3%
   [2026-01-14 22:50:45]   Max combo: 6 hits
   [2026-01-14 22:50:45]   Time: 28.4s
   ```

---

## 🔍 关键数据流

```
游戏画面（1920x1080）
   ↓ mss截图
640x360 RGB图像
   ↓ YOLO v8
BBox[P1, P2] + 跳跃状态
   ↓ HUD识别
HP, Drive, Super
   ↓ RLStatePacker
26维向量 [位置, 速度, 资源, 命中检测]
   ↓ PolicyNetwork
16维概率分布 [Option概率]
   ↓ 采样
选择一个Option (例如: HondaMediumCombo)
   ↓ 执行连招
虚拟手柄输入 → 游戏响应
   ↓ 奖励函数
命中？伤害？连击？→ 计算reward
   ↓ 存储
(state, action, reward, next_state) → Buffer
   ↓ 定期训练
PPO更新 → 策略改进
```

---

## ⚡ 性能指标

| 配置 | 每Episode时长 | 每秒步数 | 1000 Episodes总时长 |
|------|--------------|---------|---------------------|
| RTX 3080 + i9 | 15-30秒 | 30-60步/秒 | 6-10小时 |
| RTX 2060 + i7 | 20-40秒 | 20-40步/秒 | 8-14小时 |
| CPU训练（无GPU）| 60-90秒 | 8-15步/秒 | 25-40小时 |

---

## 📂 生成的文件

训练过程中会生成：

```
logs/run_YYYYMMDD_HHMMSS/
├── training.log          # 详细日志（每步都记录）
└── metrics.json          # 训练指标（可视化用）

models/
├── model_episode_100.pth  # Checkpoint
├── model_episode_200.pth
├── ...
├── model_episode_1000.pth
└── model_final.pth        # 最终模型
```

---

## 🐛 常见问题

### 1. "No frame captured"
**原因**: 游戏不在第2显示器  
**解决**: 修改 `--monitor 2` 为正确的显示器索引（0, 1, 2...）

### 2. "YOLO检测失败，状态全0"
**原因**: 游戏在菜单界面，不在战斗中  
**解决**: 确保在Training Mode，角色已就位

### 3. "虚拟手柄没反应"
**原因**: ViGEmBus驱动未安装  
**解决**: 安装 [ViGEmBus](https://github.com/ViGEm/ViGEmBus/releases)

### 4. "训练太慢"
**解决**: 
- 减少 `--max-steps 1800` → 900
- 增加 `frame_skip` (config.yaml中修改)
- 使用GPU训练

### 5. "奖励不增长"
**解决**:
- 增加探索系数 `entropy_coef: 0.01` → `0.05`
- 降低更新频率 `update_frequency: 10` → `5`
- 简化对手（设为站桩dummy）

---

## 🎮 测试运行建议

### 第一次测试

```bash
# 快速测试（50 episodes，每局10秒）
python train.py --mode train --episodes 50 --max-steps 600
```

观察：
1. 是否能正常捕获游戏画面
2. 虚拟手柄是否控制角色
3. 奖励是否变化
4. 日志是否正常输出

### 完整训练

```bash
# 完整训练（1000 episodes）
python train.py --mode train --episodes 1000
```

---

## 📈 预期学习曲线

```
Episode    平均奖励    胜率    典型行为
0-100      -50~0      0%     随机乱按，空挥多
100-300    0~50       10%    开始有效攻击
300-600    50~150     30%    学会命中确认
600-1000   150~300    50%+   掌握连招组合
```

---

**现在你明白整个训练流程了吗？** 🚀

关键点总结：
1. ✅ 游戏必须运行在Training Mode
2. ✅ 虚拟手柄会自动控制P1角色
3. ✅ AI通过26维向量"看到"游戏状态
4. ✅ PPO算法学习"命中确认→跟连招"
5. ✅ 训练1000 episodes约需8-12小时
