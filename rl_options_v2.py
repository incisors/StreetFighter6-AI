"""
Option-based RL System for Street Fighter 6 - v2
根据用户的gamepad_agent.py设计统一的确认训练流程

用户设计的两个确认combo：
1. 中拳确认 → honda_medium_combo()
2. 重拳确认 → honda_heavy_combo()
"""
from abc import ABC, abstractmethod
from typing import Tuple, Optional
import numpy as np


class Option(ABC):
    """Option基类"""
    
    def __init__(self, name: str):
        self.name = name
        self._is_executing = False
        self._execution_step = 0
        
    @abstractmethod
    def can_initiate(self, state: np.ndarray) -> bool:
        pass
    
    @abstractmethod
    def execute_step(self, controller, state: np.ndarray) -> bool:
        pass
    
    @abstractmethod
    def should_terminate(self, state: np.ndarray) -> bool:
        pass
    
    def reset(self):
        self._is_executing = False
        self._execution_step = 0
    
    def get_expected_duration(self) -> int:
        return 60


# ============ 移动Options ============

class WalkForwardOption(Option):
    def __init__(self, frames: int = 20):
        super().__init__("WalkForward")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        is_grounded = state[7] < 0.5
        return distance > 0.2 and is_grounded
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.walk_forward(self.frames)
        self._execution_step += self.frames
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return state[22] < 0.1
    
    def get_expected_duration(self) -> int:
        return self.frames


class WalkBackwardOption(Option):
    def __init__(self, frames: int = 15):
        super().__init__("WalkBackward")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        return state[7] < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.walk_backward(self.frames)
        self._execution_step += self.frames
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return state[22] > 0.4
    
    def get_expected_duration(self) -> int:
        return self.frames


class JumpForwardOption(Option):
    def __init__(self):
        super().__init__("JumpForward")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        is_grounded = state[7] < 0.5
        distance = state[22]
        return is_grounded and 0.2 < distance < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.jump_forward()
        self._execution_step += 43
        return self._execution_step >= 43
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return state[7] < 0.5 and self._execution_step > 20
    
    def get_expected_duration(self) -> int:
        return 43


class CrouchBlockOption(Option):
    def __init__(self, frames: int = 30):
        super().__init__("CrouchBlock")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        opponent_vx = state[13]
        return distance < 0.25 and opponent_vx < 0
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.crouch_block(self.frames)
        self._execution_step += self.frames
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return state[22] > 0.3
    
    def get_expected_duration(self) -> int:
        return self.frames


class DoNothingOption(Option):
    def __init__(self, frames: int = 10):
        super().__init__("DoNothing")
        self.frames = frames
        
    def can_initiate(self, state: np.ndarray) -> bool:
        return True
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.reset()
        self._execution_step += 1
        return self._execution_step >= self.frames
    
    def should_terminate(self, state: np.ndarray) -> bool:
        opponent_dw = abs(state[15])
        return opponent_dw > 0.05
    
    def get_expected_duration(self) -> int:
        return self.frames


# ============ 基础攻击Options（无确认）============

class LightPunchOption(Option):
    def __init__(self):
        super().__init__("LightPunch")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        return state[22] < 0.2 and state[7] < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.light_punch(frames=3)
        self._execution_step += 10
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 10


class MediumPunchOption(Option):
    """中拳（单发，无确认）"""
    def __init__(self):
        super().__init__("MediumPunch")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        return 0.1 < state[22] < 0.3 and state[7] < 0.5
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.medium_punch(frames=5)
        self._execution_step += 15
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 15


class HeavyPunchOption(Option):
    """重拳（单发，无确认）"""
    def __init__(self):
        super().__init__("HeavyPunch")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        opponent_dw = state[15]
        return state[22] < 0.25 and abs(opponent_dw) < 0.01
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.heavy_punch(frames=8)
        self._execution_step += 25
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return 25


# ============ Drive系统Options ============

class DriveImpactOption(Option):
    def __init__(self):
        super().__init__("DriveImpact")
        
    def can_initiate(self, state: np.ndarray) -> bool:
        drive = state[9]
        distance = state[22]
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
    def __init__(self):
        super().__init__("Throw")
        
    def can_initiate(self, state: np.ndarray) -> bool:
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


# ============ 本田Combo Options（无确认，直接执行）============

class HondaLightComboOption(Option):
    """本田轻连招（完整执行，无确认）"""
    
    def __init__(self):
        super().__init__("HondaLightCombo")
        self.total_frames = 100
        
    def can_initiate(self, state: np.ndarray) -> bool:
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
        return False
    
    def get_expected_duration(self) -> int:
        return self.total_frames


class HondaMediumComboNoDriveOption(Option):
    """本田中连招无Drive版本（完整执行，无确认）"""
    
    def __init__(self):
        super().__init__("HondaMediumComboNoDrive")
        self.total_frames = 50
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        drive = state[9]
        return 0.15 < distance < 0.35 and drive < 0.3
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.honda_medium_combo_no_drive()
            self._execution_step = self.total_frames
            return True
        return False
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return False
    
    def get_expected_duration(self) -> int:
        return self.total_frames


class HondaHeavyComboDirectOption(Option):
    """本田重连招（完整执行，无确认）"""
    
    def __init__(self):
        super().__init__("HondaHeavyCombo")
        self.total_frames = 180
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        my_hp = state[8]
        return 0.2 < distance < 0.5 and my_hp > 0.4
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.honda_heavy_combo()
            self._execution_step = self.total_frames
            return True
        return False
    
    def should_terminate(self, state: np.ndarray) -> bool:
        opponent_jumping = state[18] > 0.5
        return opponent_jumping and self._execution_step < 50
    
    def get_expected_duration(self) -> int:
        return self.total_frames


# ============ 核心！命中确认Combo Options ============

class MediumPunchConfirmOption(Option):
    """
    ⭐ 中拳命中确认连招 ⭐
    Phase 0: 出中拳 (MP)
    Phase 1: 检测命中 state[23] - state[25] > 0.005
    Phase 2: 如果命中 → honda_medium_combo()（从Drive Defense开始）
    """
    
    def __init__(self):
        super().__init__("MPConfirm")
        self.phase = 0
        self.hit_confirmed = False
        self.hit_check_frame = 0
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        drive = state[9]
        is_grounded = state[7] < 0.5
        # 中距离、在地面、有Drive
        return 0.15 < distance < 0.35 and is_grounded and drive > 0.25
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self.phase == 0:
            # Phase 0: 出中拳
            controller.medium_punch(frames=5)
            self.phase = 1
            self._execution_step = 5
            self.hit_check_frame = 0
            return False
            
        elif self.phase == 1:
            # Phase 1: 等待几帧后检测命中
            self.hit_check_frame += 1
            
            if self.hit_check_frame >= 3:  # 等待3帧后检测
                # 检测命中：对手血量下降
                hit_detected = state[23] - state[25] > 0.005
                self.hit_confirmed = hit_detected
                
                if hit_detected:
                    # ✅ 命中！跟进honda_medium_combo
                    self.phase = 2
                    controller.honda_medium_combo()
                    self._execution_step += 150  # medium_combo总时长
                    return True  # 完成
                else:
                    # ❌ 未命中，立即停止
                    return True  # 结束
            else:
                # 继续等待检测
                return False
                
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        # 如果Phase 1未命中，提前终止
        return self.phase == 1 and not self.hit_confirmed and self.hit_check_frame >= 3
    
    def reset(self):
        super().reset()
        self.phase = 0
        self.hit_confirmed = False
        self.hit_check_frame = 0
    
    def get_expected_duration(self) -> int:
        if self.hit_confirmed:
            return 160  # MP + medium_combo
        else:
            return 10   # 仅MP试探


class HeavyPunchConfirmOption(Option):
    """
    ⭐ 重拳命中确认连招 ⭐
    Phase 0: 出重拳 (HP)
    Phase 1: 检测命中 state[23] - state[25] > 0.005
    Phase 2: 如果命中 → honda_heavy_combo()（从236LK开始）
    """
    
    def __init__(self):
        super().__init__("HPConfirm")
        self.phase = 0
        self.hit_confirmed = False
        self.hit_check_frame = 0
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        is_grounded = state[7] < 0.5
        opponent_dw = abs(state[15])
        # 近中距离、在地面、对手相对静止
        return 0.2 < distance < 0.4 and is_grounded and opponent_dw < 0.02
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self.phase == 0:
            # Phase 0: 出重拳
            controller.heavy_punch(frames=8)
            self.phase = 1
            self._execution_step = 8
            self.hit_check_frame = 0
            return False
            
        elif self.phase == 1:
            # Phase 1: 等待几帧后检测命中
            self.hit_check_frame += 1
            
            if self.hit_check_frame >= 5:  # 重拳较慢，等待5帧
                # 检测命中
                hit_detected = state[23] - state[25] > 0.005
                self.hit_confirmed = hit_detected
                
                if hit_detected:
                    # ✅ 命中！跟进honda_heavy_combo
                    self.phase = 2
                    controller.honda_heavy_combo()
                    self._execution_step += 180  # heavy_combo总时长
                    return True
                else:
                    # ❌ 未命中
                    return True
            else:
                return False
                
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return self.phase == 1 and not self.hit_confirmed and self.hit_check_frame >= 5
    
    def reset(self):
        super().reset()
        self.phase = 0
        self.hit_confirmed = False
        self.hit_check_frame = 0
    
    def get_expected_duration(self) -> int:
        if self.hit_confirmed:
            return 190  # HP + heavy_combo
        else:
            return 15   # 仅HP试探


# ============ 本田特殊技Options ============

class Honda236Option(Option):
    def __init__(self, strength: str = 'L'):
        super().__init__(f"Honda236{strength}")
        self.strength = strength
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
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
    def __init__(self, strength: str = 'M'):
        super().__init__(f"Honda46{strength}")
        self.strength = strength
        
    def can_initiate(self, state: np.ndarray) -> bool:
        distance = state[22]
        return 0.25 < distance < 0.45
    
    def execute_step(self, controller, state: np.ndarray) -> bool:
        if self._execution_step == 0:
            controller.honda_46(self.strength)
        self._execution_step += 60
        return True
    
    def should_terminate(self, state: np.ndarray) -> bool:
        return state[18] > 0.5
    
    def get_expected_duration(self) -> int:
        return 60


# ============ Option管理器 ============

class OptionManager:
    """管理所有Options"""
    
    def __init__(self):
        self.options = [
            # 移动类 (0-4)
            WalkForwardOption(frames=20),
            WalkBackwardOption(frames=15),
            JumpForwardOption(),
            CrouchBlockOption(frames=30),
            DoNothingOption(frames=10),
            
            # 基础攻击（无确认）(5-7)
            LightPunchOption(),
            MediumPunchOption(),
            HeavyPunchOption(),
            
            # Drive系统 (8-9)
            DriveImpactOption(),
            ThrowOption(),
            
            # ⭐⭐⭐ 核心：命中确认Combo (10-11) ⭐⭐⭐
            MediumPunchConfirmOption(),
            HeavyPunchConfirmOption(),
            
            # 本田直接Combo（无确认）(12-14)
            HondaLightComboOption(),
            HondaMediumComboNoDriveOption(),
            HondaHeavyComboDirectOption(),
            
            # 本田特殊技 (15-17)
            Honda236Option('L'),
            Honda236Option('M'),
            Honda46Option('M'),
        ]
        
        self.current_option: Optional[Option] = None
        self.current_option_idx: Optional[int] = None
        
    def get_action_space_size(self) -> int:
        return len(self.options)
    
    def get_option_name(self, idx: int) -> str:
        if 0 <= idx < len(self.options):
            return self.options[idx].name
        return "Invalid"
    
    def select_option(self, idx: int, state: np.ndarray) -> Tuple[bool, str]:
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
        if self.current_option is None:
            return True, False
        
        if self.current_option.should_terminate(state):
            self.current_option = None
            return True, True
        
        is_done = self.current_option.execute_step(controller, state)
        
        if is_done:
            self.current_option = None
            return True, False
        
        return False, False
    
    def get_valid_options(self, state: np.ndarray) -> list:
        valid = []
        for idx, option in enumerate(self.options):
            if option.can_initiate(state):
                valid.append(idx)
        return valid
    
    def reset(self):
        self.current_option = None
        self.current_option_idx = None


if __name__ == "__main__":
    manager = OptionManager()
    print(f"总共 {manager.get_action_space_size()} 个Options:")
    for idx in range(manager.get_action_space_size()):
        print(f"  {idx:2d}: {manager.get_option_name(idx)}")
    
    print("\n⭐ 核心命中确认Options:")
    print("  10: MPConfirm - 中拳确认 → honda_medium_combo()")
    print("  11: HPConfirm - 重拳确认 → honda_heavy_combo()")
