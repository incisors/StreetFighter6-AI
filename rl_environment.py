"""
Street Fighter 6 RL Training Environment
整合YOLO状态提取、Option控制和奖励函数的训练环境
"""
import numpy as np
import time
from typing import Tuple, Dict, Optional, List
from collections import deque

from yolo_state import SF6Vision, HUDReader, RLStatePacker
from gamepad_agent import SF6Controller
from rl_options import OptionManager


class RewardFunction:
    """
    奖励函数：专门设计用于学习"出招确认击中再跟上连招"
    """
    
    def __init__(self):
        # 奖励权重配置
        self.weights = {
            'hit_damage': 100.0,        # 造成伤害奖励
            'take_damage': -50.0,       # 受到伤害惩罚
            'combo_multiplier': 2.0,    # 连击倍数奖励
            'drive_usage': -5.0,        # Drive消耗惩罚（轻微）
            'distance_control': 1.0,    # 距离控制奖励
            'wall_pressure': -2.0,      # 被压墙惩罚
            'timeout': -0.1,            # 时间拖延惩罚
            'round_win': 1000.0,        # 回合胜利奖励
            'round_lose': -500.0,       # 回合失败惩罚
            'hit_confirm': 50.0,        # 命中确认奖励（关键！）
        }
        
        # 连击计数器
        self.combo_count = 0
        self.last_opponent_hp = 1.0
        self.consecutive_hits = deque(maxlen=10)  # 记录最近10次攻击是否命中
        
    def compute_reward(self, prev_state: np.ndarray, action_idx: int, 
                      next_state: np.ndarray, option_name: str) -> Tuple[float, Dict]:
        """
        计算奖励
        
        状态向量索引参考 (yolo_state.py RLStatePacker):
        [0-7]   Self Physics (位置、速度、形变、跳跃)
        [8-10]  Self Resources (血量、Drive、Super)
        [11-18] Opponent Physics
        [19-21] Opponent Resources
        [22]    Relative Distance
        [23-25] Hit Detection (对手上上帧、上一帧、当前帧血量)
        
        Args:
            prev_state: 上一状态 [26]
            action_idx: 执行的动作索引
            next_state: 当前状态 [26]
            option_name: 执行的Option名称
        
        Returns:
            total_reward: 总奖励
            reward_details: 奖励明细字典
        """
        reward_details = {}
        total_reward = 0.0
        
        # === 1. 伤害奖励/惩罚 ===
        my_hp_prev = prev_state[8]
        my_hp_now = next_state[8]
        opp_hp_prev = prev_state[19]
        opp_hp_now = next_state[19]
        
        # 造成伤害（使用命中检测通道）
        hit_detected = next_state[23] - next_state[25] > 0.005
        damage_dealt = opp_hp_prev - opp_hp_now
        
        if damage_dealt > 0:
            # 基础伤害奖励
            damage_reward = damage_dealt * self.weights['hit_damage']
            
            # === 核心：命中确认奖励 ===
            # 如果这是连招的起手（轻/中拳），额外给予命中确认奖励
            if 'Light' in option_name or 'Medium' in option_name or 'HitConfirm' in option_name:
                damage_reward += self.weights['hit_confirm']
                reward_details['hit_confirm'] = self.weights['hit_confirm']
            
            # 连击倍数奖励
            if hit_detected:
                self.combo_count += 1
                self.consecutive_hits.append(1)
                combo_bonus = damage_reward * (self.combo_count - 1) * self.weights['combo_multiplier']
                damage_reward += combo_bonus
                reward_details['combo_bonus'] = combo_bonus
            else:
                self.combo_count = 0
                self.consecutive_hits.append(0)
            
            reward_details['damage_dealt'] = damage_reward
            total_reward += damage_reward
        else:
            self.combo_count = 0
            self.consecutive_hits.append(0)
        
        # 受到伤害
        damage_taken = my_hp_prev - my_hp_now
        if damage_taken > 0:
            damage_penalty = damage_taken * self.weights['take_damage']
            reward_details['damage_taken'] = damage_penalty
            total_reward += damage_penalty
            self.combo_count = 0  # 被打断连招
        
        # === 2. Drive管理 ===
        drive_prev = prev_state[9]
        drive_now = next_state[9]
        drive_used = drive_prev - drive_now
        
        if drive_used > 0.05:  # 使用了Drive技能
            # 如果命中了，Drive使用是值得的
            if damage_dealt > 0:
                drive_penalty = drive_used * self.weights['drive_usage'] * 0.5  # 减半惩罚
            else:
                drive_penalty = drive_used * self.weights['drive_usage']
            
            reward_details['drive_usage'] = drive_penalty
            total_reward += drive_penalty
        
        # === 3. 距离控制 ===
        distance = next_state[22]
        
        # 理想距离范围：0.15 - 0.35（攻击范围）
        if 0.15 < distance < 0.35:
            distance_reward = self.weights['distance_control']
            reward_details['distance_control'] = distance_reward
            total_reward += distance_reward
        elif distance < 0.08:
            # 太近容易被投技
            distance_penalty = -self.weights['distance_control']
            reward_details['distance_control'] = distance_penalty
            total_reward += distance_penalty
        
        # === 4. 墙压惩罚 ===
        my_wall_distance = next_state[6]  # 离墙距离
        if my_wall_distance < 0.1:  # 被压在墙角
            wall_penalty = self.weights['wall_pressure']
            reward_details['wall_pressure'] = wall_penalty
            total_reward += wall_penalty
        
        # === 5. 时间惩罚（轻微，鼓励主动进攻）===
        timeout_penalty = self.weights['timeout']
        reward_details['timeout'] = timeout_penalty
        total_reward += timeout_penalty
        
        # === 6. 回合结束奖励/惩罚 ===
        if opp_hp_now <= 0.01:  # 对手血量耗尽
            win_reward = self.weights['round_win']
            reward_details['round_win'] = win_reward
            total_reward += win_reward
        elif my_hp_now <= 0.01:  # 自己血量耗尽
            lose_penalty = self.weights['round_lose']
            reward_details['round_lose'] = lose_penalty
            total_reward += lose_penalty
        
        # === 7. 命中率奖励（鼓励精准攻击）===
        if len(self.consecutive_hits) >= 5:
            hit_rate = sum(self.consecutive_hits) / len(self.consecutive_hits)
            if hit_rate > 0.6:  # 60%以上命中率
                hit_rate_bonus = 10.0 * hit_rate
                reward_details['hit_rate_bonus'] = hit_rate_bonus
                total_reward += hit_rate_bonus
        
        return total_reward, reward_details
    
    def reset(self):
        """重置奖励函数状态"""
        self.combo_count = 0
        self.last_opponent_hp = 1.0
        self.consecutive_hits.clear()


class SF6Environment:
    """
    Street Fighter 6强化学习训练环境
    整合视觉、控制、Option和奖励系统
    """
    
    def __init__(
        self,
        monitor_index: int = 2,
        yolo_model_path: str = 'yolov8n.pt',
        frame_skip: int = 4,  # 每个Option执行后等待的帧数
        max_episode_steps: int = 1800,  # 最大步数（30秒@60fps）
    ):
        """
        Args:
            monitor_index: 显示器索引
            yolo_model_path: YOLO模型路径
            frame_skip: 帧跳过数（加速训练）
            max_episode_steps: 单局最大步数
        """
        # 初始化视觉系统
        print("Initializing SF6 Vision System...")
        self.vision = SF6Vision(
            monitor_index=monitor_index,
            yolo_period=1,
            infer_size=(640, 360)
        )
        
        # HUD坐标配置 (640x360分辨率)
        import numpy as np
        P1_HP_QUAD = np.array([[57, 23],[282, 23],[290, 31],[65, 31]], dtype=np.float32)
        P2_HP_QUAD = np.array([[357, 23],[582, 23],[574, 31],[349, 31]], dtype=np.float32)
        p1_drive_roi = dict(x=185, y=36, w=110, h=8)
        p2_drive_roi = dict(x=340, y=36, w=110, h=8)
        p1_super_roi = dict(x=30, y=320, w=20, h=24)
        p2_super_roi = dict(x=590, y=320, w=20, h=24)
        
        self.hud_reader = HUDReader(
            p1_hp_quad=P1_HP_QUAD,
            p2_hp_quad=P2_HP_QUAD,
            p1_drive_roi=p1_drive_roi,
            p2_drive_roi=p2_drive_roi,
            p1_super_roi=p1_super_roi,
            p2_super_roi=p2_super_roi,
            alpha=0.15,
            hp_rect_size=(320, 24)
        )
        
        self.state_packer = RLStatePacker(infer_w=640, infer_h=360)
        
        # 初始化控制系统
        print("Initializing SF6 Controller...")
        self.controller = SF6Controller()
        
        # 初始化Option系统
        print("Initializing Option Manager...")
        self.option_manager = OptionManager()
        
        # 初始化奖励函数
        self.reward_function = RewardFunction()
        
        # 环境参数
        self.frame_skip = frame_skip
        self.max_episode_steps = max_episode_steps
        self.current_step = 0
        
        # 状态缓存
        self.current_state = None
        self.prev_state = None
        
        # 统计信息
        self.episode_stats = {
            'total_reward': 0.0,
            'damage_dealt': 0.0,
            'damage_taken': 0.0,
            'combo_max': 0,
            'actions_taken': 0,
        }
        
        print(f"Environment initialized:")
        print(f"  Action space: {self.option_manager.get_action_space_size()} options")
        print(f"  State space: 26-dimensional vector")
        print(f"  Frame skip: {frame_skip}")
    
    def get_state(self) -> np.ndarray:
        """
        获取当前游戏状态（26维向量）
        """
        # SF6Vision.step() 返回: (img_small, left, right, left_jump, right_jump, left_knock, right_knock)
        img_small, left_box, right_box, left_jump, right_jump, left_knock, right_knock = self.vision.step()
        
        # HUDReader.read() 返回状态字典
        hud_data = self.hud_reader.read(img_small)
        
        # 假设我们控制左侧角色（P1）
        self_is_left = True
        
        # 构建状态字典
        self_status = {
            'hp': hud_data.get('p1_hp') or 0.0,
            'drive': hud_data.get('p1_drive') or 0.0,
            'super': float(hud_data.get('p1_super') or 0),
            'is_jumping': left_jump,
        }
        
        opp_status = {
            'hp': hud_data.get('p2_hp') or 0.0,
            'drive': hud_data.get('p2_drive') or 0.0,
            'super': float(hud_data.get('p2_super') or 0),
            'is_jumping': right_jump,
        }
        
        # RLStatePacker.pack() 返回26维向量
        state = self.state_packer.pack(
            self_box=left_box,
            opp_box=right_box,
            self_is_left=self_is_left,
            self_status=self_status,
            opp_status=opp_status
        )
        
        return state
    
    def reset(self) -> np.ndarray:
        """
        重置环境（新一局开始）
        Returns:
            initial_state: 初始状态 [26]
        """
        print("\n=== Resetting Environment ===")
        
        # 重置控制器
        self.controller.reset()
        
        # 重置Option管理器
        self.option_manager.reset()
        
        # 重置奖励函数
        self.reward_function.reset()
        
        # 重置计数器
        self.current_step = 0
        self.episode_stats = {
            'total_reward': 0.0,
            'damage_dealt': 0.0,
            'damage_taken': 0.0,
            'combo_max': 0,
            'actions_taken': 0,
        }
        
        # 等待游戏稳定
        time.sleep(0.5)
        
        # 获取初始状态
        self.current_state = self.get_state()
        self.prev_state = self.current_state.copy()
        
        print(f"Initial state acquired. HP: Self={self.current_state[8]:.2f}, Opp={self.current_state[19]:.2f}")
        
        return self.current_state
    
    def step(self, action_idx: int) -> Tuple[np.ndarray, float, bool, Dict]:
        """
        执行一个动作（Option）
        
        Args:
            action_idx: Option索引
        
        Returns:
            next_state: 下一状态 [26]
            reward: 奖励值
            done: 是否结束
            info: 额外信息字典
        """
        self.current_step += 1
        info = {}
        
        # === 1. 选择并执行Option ===
        self.prev_state = self.current_state.copy()
        
        success, message = self.option_manager.select_option(action_idx, self.current_state)
        
        if not success:
            # Option无法执行，使用默认等待动作
            info['option_failed'] = message
            action_idx = 4  # DoNothing
            self.option_manager.select_option(action_idx, self.current_state)
        
        option_name = self.option_manager.get_option_name(action_idx)
        info['option_name'] = option_name
        
        # 执行Option（可能需要多帧）
        option_done = False
        frames_executed = 0
        max_option_frames = 200  # 防止Option卡死
        
        while not option_done and frames_executed < max_option_frames:
            # 执行Option的一步
            option_done, terminated = self.option_manager.execute_current_option(
                self.controller, self.current_state
            )
            
            # 等待帧跳过
            time.sleep(self.frame_skip / 60.0)  # 转换为秒
            
            # 更新状态
            self.current_state = self.get_state()
            
            frames_executed += self.frame_skip
            
            if terminated:
                info['option_terminated_early'] = True
                break
        
        info['frames_executed'] = frames_executed
        
        # === 2. 计算奖励 ===
        reward, reward_details = self.reward_function.compute_reward(
            self.prev_state, action_idx, self.current_state, option_name
        )
        
        info['reward_details'] = reward_details
        
        # === 3. 更新统计信息 ===
        self.episode_stats['total_reward'] += reward
        self.episode_stats['actions_taken'] += 1
        
        opp_hp_change = self.prev_state[19] - self.current_state[19]
        if opp_hp_change > 0:
            self.episode_stats['damage_dealt'] += opp_hp_change
        
        my_hp_change = self.prev_state[8] - self.current_state[8]
        if my_hp_change > 0:
            self.episode_stats['damage_taken'] += my_hp_change
        
        self.episode_stats['combo_max'] = max(
            self.episode_stats['combo_max'],
            self.reward_function.combo_count
        )
        
        # === 4. 判断是否结束 ===
        done = False
        
        # 回合结束（任一方血量耗尽）
        if self.current_state[8] <= 0.01 or self.current_state[19] <= 0.01:
            done = True
            info['termination_reason'] = 'round_end'
        
        # 超过最大步数
        elif self.current_step >= self.max_episode_steps:
            done = True
            info['termination_reason'] = 'timeout'
        
        # 添加episode统计
        if done:
            info['episode_stats'] = self.episode_stats.copy()
        
        return self.current_state, reward, done, info
    
    def get_valid_actions(self) -> List[int]:
        """获取当前状态下有效的Option索引"""
        return self.option_manager.get_valid_options(self.current_state)
    
    def render(self):
        """渲染当前状态（可选，用于调试）"""
        print(f"\n[Step {self.current_step}]")
        print(f"  Self  - HP: {self.current_state[8]:.2%}, Drive: {self.current_state[9]:.2%}, Super: {self.current_state[10]:.0f}")
        print(f"  Opponent - HP: {self.current_state[19]:.2%}, Drive: {self.current_state[20]:.2%}")
        print(f"  Distance: {self.current_state[22]:.3f}")
        print(f"  Combo: {self.reward_function.combo_count}")
        print(f"  Episode Reward: {self.episode_stats['total_reward']:.1f}")
    
    def close(self):
        """关闭环境"""
        self.controller.reset()
        print("Environment closed.")


if __name__ == "__main__":
    # 测试代码
    print("=== 测试SF6 Environment ===\n")
    
    try:
        # 创建环境
        env = SF6Environment(
            monitor_index=2,
            yolo_model_path='yolov8n.pt',
            frame_skip=4,
            max_episode_steps=600  # 10秒测试
        )
        
        # 重置环境
        state = env.reset()
        print(f"\n✓ Initial state shape: {state.shape}")
        print(f"  State sample: {state[:5]}")
        
        # 获取有效动作
        valid_actions = env.get_valid_actions()
        print(f"\n✓ Valid actions: {len(valid_actions)} / {env.option_manager.get_action_space_size()}")
        print(f"  Valid action indices: {valid_actions[:10]}...")
        
        # 执行几步
        print("\n=== 执行测试步骤 ===")
        for i in range(3):
            # 随机选择一个有效动作
            import random
            action = random.choice(valid_actions)
            
            print(f"\nStep {i+1}: Executing option {action} ({env.option_manager.get_option_name(action)})")
            
            next_state, reward, done, info = env.step(action)
            
            print(f"  Reward: {reward:.2f}")
            print(f"  Info: {list(info.keys())}")
            print(f"  Done: {done}")
            
            env.render()
            
            if done:
                print("\n Episode finished!")
                break
            
            valid_actions = env.get_valid_actions()
        
        # 关闭环境
        env.close()
        
        print("\n✓ Environment test passed!")
        
    except Exception as e:
        print(f"\n✗ Error during testing: {e}")
        import traceback
        traceback.print_exc()
