# 命中确认训练流程统一设计文档

## 🎯 设计目标

实现"出招确认击中再跟上连招"的核心机制，与 `gamepad_agent.py` 中的combo设计完全统一。

---

## 📋 你的Combo设计分析

### 你在 `gamepad_agent.py` 中的实现：

#### 1. **honda_medium_combo()** (行389-413)
```python
def honda_medium_combo(self):
    # ❗ 注意：起手中拳被注释掉了
    # self.medium_punch(frames=3)  ← 这行被注释
    
    # 从这里开始：
    self.drive_defense(frames=3)  # 斗气防御取消
    self.wait(25)
    self.medium_punch(frames=3)   # 中拳
    self.wait(35)
    self.heavy_punch(frames=3)    # 重拳
    self.honda_heavy_combo()      # 接重连招
```

**设计意图**: 这个combo**假设起手中拳已经命中**，从Drive Defense开始执行后续连招。

#### 2. **honda_heavy_combo()** (行415-436)
```python
def honda_heavy_combo(self):
    # ❗ 没有起手重拳
    self.move_236(atype='K', strength='L')  # 236轻腿
    self.wait(20)
    self.step(['DOWN', 'HP'], 3)            # 下蹲重拳
    self.step(['DOWN'], 80)                 # 蓄力
    self.step(['UP', 'HK'], 3)              # 跳跃重腿
    self.wait(80)
```

**设计意图**: 这个combo也**假设起手重拳已经命中**，从236LK开始执行。

---

## ✅ 统一后的确认流程设计

### 核心思路

**你的设计 = 起手攻击(MP/HP) + 命中检测 + 后续combo**

因此，RL的Options应该分为两类：

1. **命中确认Options**（核心！）
   - `MediumPunchConfirmOption`: MP试探 → 检测 → honda_medium_combo()
   - `HeavyPunchConfirmOption`: HP试探 → 检测 → honda_heavy_combo()

2. **直接执行Options**（无确认）
   - `HondaLightComboOption`: 直接执行honda_light_combo()
   - `HondaMediumComboNoDriveOption`: 直接执行honda_medium_combo_no_drive()
   - `HondaHeavyComboDirectOption`: 直接执行honda_heavy_combo()（无起手）

---

## 📐 命中确认Options详细设计

### **Option 10: MediumPunchConfirmOption** ⭐

```
┌──────────────────────────────────────────────┐
│ Phase 0: 出中拳                               │
└──────────────────────────────────────────────┘
controller.medium_punch(frames=5)
等待 5 帧
   ↓
┌──────────────────────────────────────────────┐
│ Phase 1: 命中检测                             │
└──────────────────────────────────────────────┘
等待 3 帧（让攻击生效）
检测：hit_detected = state[23] - state[25] > 0.005
   ├─ ✅ 命中
   │   ↓
   │  ┌─────────────────────────────────────────┐
   │  │ Phase 2: 跟进honda_medium_combo()       │
   │  └─────────────────────────────────────────┘
   │  controller.honda_medium_combo()
   │  # 从Drive Defense开始的完整连招
   │  奖励：+100 * damage + 50 (命中确认奖励)
   │
   └─ ❌ 未命中
      立即停止，避免硬直被反击
      奖励：-5（空挥惩罚）
```

**启动条件**:
- 距离：0.15 < distance < 0.35（中距离）
- 在地面：state[7] < 0.5
- 有Drive：state[9] > 0.25

**执行时长**:
- 命中：~160帧（MP + medium_combo）
- 未命中：~10帧（仅MP）

---

### **Option 11: HeavyPunchConfirmOption** ⭐

```
┌──────────────────────────────────────────────┐
│ Phase 0: 出重拳                               │
└──────────────────────────────────────────────┘
controller.heavy_punch(frames=8)
等待 8 帧
   ↓
┌──────────────────────────────────────────────┐
│ Phase 1: 命中检测                             │
└──────────────────────────────────────────────┘
等待 5 帧（重拳较慢）
检测：hit_detected = state[23] - state[25] > 0.005
   ├─ ✅ 命中
   │   ↓
   │  ┌─────────────────────────────────────────┐
   │  │ Phase 2: 跟进honda_heavy_combo()        │
   │  └─────────────────────────────────────────┘
   │  controller.honda_heavy_combo()
   │  # 从236LK开始的完整连招
   │  奖励：+100 * damage + 50 (命中确认奖励)
   │
   └─ ❌ 未命中
      立即停止
      奖励：-5
```

**启动条件**:
- 距离：0.2 < distance < 0.4
- 在地面：state[7] < 0.5
- 对手相对静止：abs(state[15]) < 0.02

**执行时长**:
- 命中：~190帧（HP + heavy_combo）
- 未命中：~15帧（仅HP）

---

## 📊 完整Option列表（18个）

| ID | Option名称 | 类型 | 描述 |
|----|-----------|------|------|
| 0  | WalkForward | 移动 | 前进20帧 |
| 1  | WalkBackward | 移动 | 后退15帧 |
| 2  | JumpForward | 移动 | 前跳43帧 |
| 3  | CrouchBlock | 防御 | 蹲防30帧 |
| 4  | DoNothing | 等待 | 等待10帧 |
| 5  | LightPunch | 攻击 | 轻拳（无确认） |
| 6  | MediumPunch | 攻击 | 中拳（无确认） |
| 7  | HeavyPunch | 攻击 | 重拳（无确认） |
| 8  | DriveImpact | 特殊 | Drive Impact |
| 9  | Throw | 特殊 | 投技 |
| **10** | **MPConfirm** | **⭐确认⭐** | **中拳确认→medium_combo** |
| **11** | **HPConfirm** | **⭐确认⭐** | **重拳确认→heavy_combo** |
| 12 | HondaLightCombo | 连招 | 轻连招（无确认） |
| 13 | HondaMediumComboNoDrive | 连招 | 中连招无Drive版 |
| 14 | HondaHeavyCombo | 连招 | 重连招（无确认） |
| 15 | Honda236L | 特殊 | 轻掌击 |
| 16 | Honda236M | 特殊 | 中掌击 |
| 17 | Honda46M | 特殊 | 中头槌 |

---

## 🔑 命中检测机制

### 使用26维状态向量的索引[23-25]

```python
state[23] = 对手上一帧血量 (t-1)
state[24] = 对手上上帧血量 (t-2)  # 备用
state[25] = 对手当前血量 (t)

# 命中判定
hit_detected = state[23] - state[25] > 0.005
# 如果血量下降超过0.5%，判定为命中
```

### 检测时机

- **中拳**：等待3帧后检测（中拳较快）
- **重拳**：等待5帧后检测（重拳较慢）

---

## 💰 奖励函数设计

### 命中确认专属奖励

```python
# 基础伤害奖励
damage_reward = 100 * damage_dealt

# ⭐ 命中确认额外奖励
if option_name in ['MPConfirm', 'HPConfirm']:
    damage_reward += 50  # 命中确认奖励

# 连击倍数奖励
if combo_count > 1:
    combo_bonus = 2 * (combo_count - 1) * damage_dealt
    damage_reward += combo_bonus
```

### 示例计算

**场景1：中拳确认成功，跟进medium_combo（总伤害15%）**
```
中拳伤害：5%
medium_combo伤害：10%

奖励计算：
  基础伤害：100 * 0.15 = 15
  命中确认：+50
  连击奖励：2 * (3-1) * 0.15 = 0.6
  总奖励：15 + 50 + 0.6 = 65.6
```

**场景2：重拳确认失败，空挥**
```
奖励计算：
  空挥惩罚：-5
  总奖励：-5
```

---

## 🎓 训练预期

### 学习曲线

| Episode | 行为特征 |
|---------|---------|
| 0-100   | 随机出招，不会确认，经常空挥 |
| 100-300 | 开始出现确认意识，但成功率低 |
| 300-600 | ✅ 学会命中确认，成功率50%+ |
| 600-1000| ⭐ 精通确认连招，成功率70%+ |

### 关键指标

- **命中确认成功率**: (MPConfirm命中次数 + HPConfirm命中次数) / (总使用次数)
- **平均连击数**: 应该从1-2击增长到4-6击
- **空挥率**: 应该从60%降低到20%以下

---

## 🔄 与旧版本的对比

### 旧版 `rl_options.py`（不统一）❌

```python
class HitConfirmComboOption:
    # 使用轻拳（LP）试探
    # 你的gamepad_agent.py中没有轻拳确认combo
    Phase 0: 轻拳 (LP)  ← 不匹配！
    Phase 1: 检测
    Phase 2: honda_heavy_combo()
```

### 新版 `rl_options_v2.py`（统一）✅

```python
class MediumPunchConfirmOption:
    Phase 0: 中拳 (MP)  ← 匹配你的设计
    Phase 1: 检测
    Phase 2: honda_medium_combo()  ← 正确调用

class HeavyPunchConfirmOption:
    Phase 0: 重拳 (HP)  ← 匹配你的设计
    Phase 1: 检测
    Phase 2: honda_heavy_combo()  ← 正确调用
```

---

## 🚀 使用新版本

### 1. 备份旧文件
```bash
mv rl_options.py rl_options_old.py
```

### 2. 使用新文件
```bash
mv rl_options_v2.py rl_options.py
```

### 3. 运行训练
```bash
python train.py --mode train --episodes 1000
```

### 4. 观察命中确认学习
训练过程中，关注日志中Option 10和11的使用情况：
```
Step 20: Action=MPConfirm  Reward=+65.60  # 命中确认成功
Step 30: Action=MPConfirm  Reward= -5.00  # 命中确认失败
```

---

## 📝 总结

### 核心设计原则

1. ✅ **完全匹配你的gamepad_agent.py设计**
   - honda_medium_combo() 从Drive Defense开始
   - honda_heavy_combo() 从236LK开始

2. ✅ **明确的确认流程**
   - MPConfirm: MP → 检测 → medium_combo
   - HPConfirm: HP → 检测 → heavy_combo

3. ✅ **合理的奖励设计**
   - 命中确认额外+50奖励
   - 连击倍数递增
   - 空挥惩罚

4. ✅ **灵活的动作空间**
   - 既有确认Options（10, 11）
   - 也有直接执行Options（12-14）
   - AI可以根据情况选择

---

**现在确认流程完全统一了！** 🎉

你有两个核心确认Option：
- **Option 10: MPConfirm** - 中拳确认
- **Option 11: HPConfirm** - 重拳确认

它们会自动学习何时使用，并在命中后跟进你设计的combo！
