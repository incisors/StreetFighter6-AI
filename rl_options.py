"""
Option-based RL System for Street Fighter 6
将连招和战术封装为高层次的Options供强化学习使用
"""
from abc import ABC, abstractmethod
from typing import Tuple, Optional
import numpy as np


class Option(ABC):
    """
    Option基类：表示一个高层次的动作序列
    每个Option有三个核心组件：
    1. 初始化条件 (Initiation Set)
    2. 终止条件 (Termination Condition)
    3. 策略 (Policy)
    """
    
    def __init__(self, name: str):
        self.name = name
        self._is_executing = False
        self._execution_step = 0
        
    @abstractmethod
    def can_initiate(self, state: np.ndarray) -> bool:
        """
        判断是否可以启动该Option
        Args:
            state: 26维状态向量
        Returns:
            bool: 是否可以启动
        """
        pass
    
    @abstractmethod
    def execute_step(self, controller, state: np.ndarray) -> bool:
        """
        执行Option的一步
        Args:
            controller: SF6Controller实例
            state: 当前26维状态向量
        Returns:
            bool: 是否已完成 (True=完成, False=继续)
        """
        pass
    
    @abstractmethod
    def should_terminate(self, state: np.ndarray) -> bool:
        """
        判断是否应该提前终止Option
        Args:
            state: 当前26维状态向量
        Returns:
            bool: 是否终止
        """
        pass
    
    def reset(self):
        """重置Option状态"""
        self._is_executing = False
        self._execution_step = 0
    
    def get_expected_duration(self) -> int:
        """返回预期执行帧数"""
        return 60  # 默认1秒


# ============ 基础移动Options ============

class WalkForwardOption(Option):
    """前进Option"""
    
    def __init__(self, frames: int = 20):
        super().__init__("WalkForward")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        # 距离较远且在地面时可以前进
        distance = state[22]  # 水平距离
        is_grounded = state[7] < 0.5  # 未跳跃
        return distance > 0.2 and is_grounded
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.walk_forward(self.frames)
        self._execution_step += self.frames
        return True  # 一次性完成
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 对手突然接近时终止
        return state[22] < 0.1
    
    def get_expected_duration(self) -> int:
        return self.frames


class WalkBackwardOption(Option):
    """后退Option"""
    
    def __init__(self, frames: int = 15):
        super().__init__("WalkBackward")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        return state[7] < 0.5  # 在地面
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.walk_backward(self.frames)
        self._execution_step += self.frames
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 距离足够远时终止
        return state[22] > 0.4
    
    def get_expected_duration(self) -> int:
        return self.frames


class JumpForwardOption(Option):
    """前跳Option"""
    
    def __init__(self):
        super().__init__("JumpForward")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        is_grounded = state[7] < 0.5
        distance = state[22]
        # 中距离且在地面
        return is_grounded and 0.2 < distance < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.jump_forward()
        self._execution_step += 43  # 跳跃固定43帧
        return self._execution_step >= 43
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 落地后终止
        return state[7] < 0.5 and self._execution_step > 20
    
    def get_expected_duration(self) -> int:
        return 43


class CrouchBlockOption(Option):
    """蹲防Option"""
    
    def __init__(self, frames: int = 30):
        super().__init__("CrouchBlock")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        # 对手接近时防御
        distance = state[22]
        opponent_vx = state[13]  # 对手x速度
        return distance < 0.25 and opponent_vx < 0  # 对手向我冲来
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.crouch_block(self.frames)
        self._execution_step += self.frames
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 对手远离时停止防御
        return state[22] > 0.3
    
    def get_expected_duration(self) -> int:
        return self.frames


# ============ 单招Options ============

class LightPunchOption(Option):
    """轻拳Option（快速试探）"""
    
    def __init__(self):
        super().__init__("LightPunch")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        # 近距离可以使用轻拳
        return state[22] < 0.2 and state[7] < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.step(['LP'], frames=3)
        self._execution_step += 10  # 轻拳恢复快
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 10


class MediumPunchOption(Option):
    """中拳Option"""
    
    def __init__(self):
        super().__init__("MediumPunch")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        return 0.1 < state[22] < 0.3 and state[7] < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.step(['MP'], frames=5)
        self._execution_step += 15
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 15


class HeavyPunchOption(Option):
    """重拳Option（高伤害但慢）"""
    
    def __init__(self):
        super().__init__("HeavyPunch")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        # 对手硬直或倒地时使用
        opponent_dw = state[15]  # 对手宽度变化
        return state[22] < 0.25 and abs(opponent_dw) < 0.01  # 对手静止
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.step(['HP'], frames=8)
        self._execution_step += 25
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 25


# ============ Drive系统Options ============

class DriveImpactOption(Option):
    """Drive Impact - 破防神技"""
    
    def __init__(self):
        super().__init__("DriveImpact")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        drive = state[9]  # 自己的Drive槽
        distance = state[22]
        # 有足够Drive且中距离
        return drive > 0.3 and 0.2 < distance < 0.4
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.drive_impact()
        self._execution_step += 40
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 40


class ThrowOption(Option):
    """投技Option"""
    
    def __init__(self):
        super().__init__("Throw")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        # 极近距离且对手防御时
        distance = abs(state[22])
        opponent_dw = abs(state[15])
        return distance < 0.08 and opponent_dw < 0.01
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.throw()
        self._execution_step += 30
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 30


# ============ 本田专属Combo Options ============

class HondaLightComboOption(Option):
    """
    本田轻连招：后下LP x3 -> 上HK
    用于下段确认 -> 防空
    """
    
    def __init__(self):
        super().__init__("HondaLightCombo")
        self.total_frames = 100
        
    def can_initiate(self, state: np.ndarray) -> bool:
        # 近距离且对手在地面
        distance = state[22]
        opponent_jumping = state[18] > 0.5
        return distance < 0.25 and not opponent_jumping
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.honda_light_combo()
            self._execution_step = self.total_frames
            return True
        return False
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 第一击未命中时取消
        if self._execution_step > 10:
            hit_detected = state[23] - state[25] > 0.005
            return not hit_detected
        return False
    
    def get_expected_duration(self) -> int:
        return self.total_frames


class HondaMediumComboOption(Option):
    """
    本田中连招：214MP -> Drive Defense -> MP -> HP -> 重连招
    用于中距离确认连招
    """
    
    def __init__(self):
        super().__init__("HondaMediumCombo")
        self.total_frames = 150
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        drive = state[9]
        # 中距离且有足够Drive
        return 0.15 < distance < 0.35 and drive > 0.25
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.honda_medium_combo()
            self._execution_step = self.total_frames
            return True
        return False
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 起手技未命中时取消
        if 15 < self._execution_step < 30:
            hit_detected = state[23] - state[25] > 0.005
            return not hit_detected
        return False
    
    def get_expected_duration(self) -> int:
        return self.total_frames


class HondaHeavyComboOption(Option):
    """
    本田重连招：236LK -> 下HP -> 蓄力 -> 上HK
    高伤害全屏压制
    """
    
    def __init__(self):
        super().__init__("HondaHeavyCombo")
        self.total_frames = 180
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        my_hp = state[8]
        # 中远距离且血量优势时使用
        return 0.25 < distance < 0.5 and my_hp > 0.4
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.honda_heavy_combo()
            self._execution_step = self.total_frames
            return True
        return False
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 对手跳跃躲避时取消
        opponent_jumping = state[18] > 0.5
        return opponent_jumping and self._execution_step < 50
    
    def get_expected_duration(self) -> int:
        return self.total_frames


class Honda236Option(Option):
    """本田236指令技（掌击）- 可选强度"""
    
    def __init__(self, strength: str = 'L'):
        super().__init__(f"Honda236{strength}")
        self.strength = strength
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        # 中远距离使用弹道技
        return 0.2 < distance < 0.6
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.move_236('K', self.strength)
        self._execution_step += 45
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 45


class Honda46Option(Option):
    """本田46蓄力技（头槌）"""
    
    def __init__(self, strength: str = 'M'):
        super().__init__(f"Honda46{strength}")
        self.strength = strength
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        # 中距离突进
        return 0.25 < distance < 0.45
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.honda_46(self.strength)
        self._execution_step += 60
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 对手跳跃时取消
        return state[18] > 0.5
    
    def get_expected_duration(self) -> int:
        return 60


# ============ 特殊战术Options ============

class HitConfirmComboOption(Option):
    """
    命中确认连招：试探性轻攻击 -> 确认命中 -> 跟重连招
    这是最核心的Option，实现"出招确认击中再跟上连招"的需求
    """
    
    def __init__(self, controller):
        super().__init__("HitConfirmCombo")
        self.controller = controller
        self.phase = 0  # 0=试探, 1=确认, 2=连招
        self.hit_confirmed = False
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        return 0.1 < distance < 0.3 and state[7] < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self.phase == 0:
            # Phase 0: 出试探性轻拳
            controller.step(['LP'], frames=3)
            self.phase = 1
            self._execution_step = 3
            return False
            
        elif self.phase == 1:
            # Phase 1: 检查是否命中（检查血量历史）
            hit_detected = state[23] - state[25] > 0.005
            self.hit_confirmed = hit_detected
            
            if hit_detected:
                # 命中！跟进中拳
                controller.step(['MP'], frames=5)
                self.phase = 2
                self._execution_step += 5
                return False
            else:
                # 未命中，提前结束
                return True
                
        elif self.phase == 2:
            # Phase 2: 跟进重连招
            controller.honda_heavy_combo()
            self._execution_step += 180
            return True
            
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 第一击未命中时立即终止
        return self.phase == 1 and not self.hit_confirmed
    
    def get_expected_duration(self) -> int:
        if self.hit_confirmed:
            return 200  # 完整连招
        else:
            return 10   # 仅试探


class DoNothingOption(Option):
    """等待/观察Option"""
    
    def __init__(self, frames: int = 10):
        super().__init__("DoNothing")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        return True  # 任何时候都可以等待
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        # 重置所有按键，纯等待
        if self._execution_step == 0:
            controller.reset()
        self._execution_step += 1
        return self._execution_step >= self.frames
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 对手突然攻击时终止
        opponent_dw = abs(state[15])
        return opponent_dw > 0.05  # 对手宽度突变=出招
    
    def get_expected_duration(self) -> int:
        return self.frames


# ============ Option管理器 ============

class OptionManager:
    """
    管理所有Options，为RL提供统一接口
    """
    
    def __init__(self):
        # 定义所有可用的Options
        self.options = [
            # 移动类 (0-4)
            WalkForwardOption(frames=20),
            WalkBackwardOption(frames=15),
            JumpForwardOption(),
            CrouchBlockOption(frames=30),
            DoNothingOption(frames=10),
            
            # 基础攻击 (5-7)
            LightPunchOption(),
            MediumPunchOption(),
            HeavyPunchOption(),
            
            # Drive系统 (8-9)
            DriveImpactOption(),
            ThrowOption(),
            
            # 本田连招 (10-12)
            HondaLightComboOption(),
            HondaMediumComboOption(),
            HondaHeavyComboOption(),
            
            # 本田特殊技 (13-15)
            Honda236Option('L'),
            Honda236Option('M'),
            Honda46Option('M'),
            
            # 核心战术 (16)
            # HitConfirmComboOption 需要controller实例，稍后添加
        ]
        
        self.current_option: Optional[Option] = None
        self.current_option_idx: Optional[int] = None
        
    def get_action_space_size(self) -> int:
        """返回动作空间大小"""
        return len(self.options)
    
    def get_option_name(self, idx: int) -> str:
        """获取Option名称"""
        if 0 <= idx < len(self.options):
            return self.options[idx].name
        return "Invalid"
    
    def select_option(self, idx: int, state: np.ndarray) -> Tuple[bool, str]:
        """
        选择一个Option执行
        Returns:
            (success, message): 是否成功选择及消息
        """
        if not (0 <= idx < len(self.options)):
            return False, f"Invalid option index: {idx}"
        
        option = self.options[idx]
        
        if not option.can_initiate(state):
            return False, f"Option {option.name} cannot initiate in current state"
        
        option.reset()
        self.current_option = option
        self.current_option_idx = idx
        return True, f"Selected option: {option.name}"
    
    def execute_current_option(self, controller, state: np.ndarray) -> Tuple[bool, bool]:
        """
        执行当前Option的一步
        Returns:
            (is_done, should_terminate): (是否完成, 是否应提前终止)
        """
        if self.current_option is None:
            return True, False
        
        # 检查是否应该提前终止
        if self.current_option.should_terminate(state):
            self.current_option = None
            return True, True
        
        # 执行一步
        is_done = self.current_option.execute_step(controller, state)
        
        if is_done:
            self.current_option = None
            return True, False
        
        return False, False
    
    def get_valid_options(self, state: np.ndarray) -> list:
        """返回当前状态下所有可执行的Option索引"""
        valid = []
        for idx, option in enumerate(self.options):
            if option.can_initiate(state):
                valid.append(idx)
        return valid
    
    def reset(self):
        """重置Option Manager"""
        self.current_option = None
        self.current_option_idx = None


if __name__ == "__main__":
    # 测试代码
    manager = OptionManager()
    print(f"总共有 {manager.get_action_space_size()} 个Options:")
    for idx in range(manager.get_action_space_size()):
        print(f"  {idx}: {manager.get_option_name(idx)}")
    
    # 模拟状态测试
    test_state = np.zeros(26)
    test_state[22] = 0.3  # 中距离
    test_state[7] = 0.0   # 在地面
    test_state[9] = 0.5   # 50% Drive
    
    valid = manager.get_valid_options(test_state)
    print(f"\n在测试状态下可用的Options ({len(valid)}个):")
    for idx in valid:
        print(f"  {idx}: {manager.get_option_name(idx)}")
