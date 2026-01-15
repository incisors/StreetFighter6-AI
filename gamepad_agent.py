import time
import vgamepad as vg

class SF6Controller:
    def __init__(self, facing_right=True):
        self.pad = vg.VX360Gamepad()
        self.facing_right = facing_right
        
        # 帧率控制
        self.FPS = 60.0
        self.FRAME_TIME = 1.0 / self.FPS

        # 基础按键映射
        self.KEYS = {
            'LP': vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
            'MP': vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
            'HP': vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
            'LK': vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
            'MK': vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
            # HK (RT) 特殊处理
            
            'START': vg.XUSB_BUTTON.XUSB_GAMEPAD_START,
            'BACK':  vg.XUSB_BUTTON.XUSB_GAMEPAD_BACK,
        }

        self.DIRS = {
            'UP':    vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP,
            'DOWN':  vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
            'LEFT':  vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT,
            'RIGHT': vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT
        }
        
        # print(f"SF6 Controller Ready. Facing Right: {self.facing_right}")

    # ================= 工具函数 =================

    def set_facing(self, is_facing_right):
        self.facing_right = is_facing_right

    def wait(self, frames):
        if frames > 0:
            time.sleep(frames * self.FRAME_TIME)

    def _resolve_direction(self, key_name):
        if key_name not in ['FORWARD', 'BACK']: return key_name
        if key_name == 'FORWARD': return 'RIGHT' if self.facing_right else 'LEFT'
        if key_name == 'BACK': return 'LEFT' if self.facing_right else 'RIGHT'
        return key_name

    def _get_buttons(self, atype, strength):
        """
        核心辅助：根据类型和强度返回具体的按键列表
        atype: 'P' (拳) 或 'K' (脚)
        strength: 'L' (轻), 'M' (中), 'H' (重), 'OD' (斗气/EX)
        """
        strength = strength.upper()
        atype = atype.upper()
        
        if strength == 'OD':
            # OD 通常是 中+重 同时按
            return [f"M{atype}", f"H{atype}"]
        else:
            # L, M, H -> LP, MP, HP
            return [f"{strength}{atype}"]

    # ================= 核心执行 =================

    def step(self, keys=[], frames=1):
        if isinstance(keys, str): keys = [keys]

        for k in keys:
            k = k.upper()
            real_k = self._resolve_direction(k)

            if real_k == 'HK':
                self.pad.right_trigger(value=255)
            elif real_k in self.KEYS:
                self.pad.press_button(button=self.KEYS[real_k])
            elif real_k in self.DIRS:
                self.pad.press_button(button=self.DIRS[real_k])

        self.pad.update()
        self.wait(frames)
        self.reset() # 这里的 Reset 保证了每一帧之间按键是清晰断开的，防止串键

    def reset(self):
        self.pad.reset()
        self.pad.right_trigger(value=0)
        self.pad.left_trigger(value=0)
        self.pad.update()

    # ================= 招式封装 (Combos) =================

    def move_236(self, atype='K', strength='M'):
        # 1. 获取要按的攻击键 (比如 ['MK', 'HK'])
        attack_btns = self._get_buttons(atype, strength)
        
        # print(f"执行 236{atype} ({strength}) -> 按键: {attack_btns}")

        # 2. 执行指令序列
        # ↓ (3帧)
        self.step(['DOWN'], 3)
        # ↓ + → (3帧)
        self.step(['DOWN', 'FORWARD'], 3)
        # → + 攻击键 (5帧)
        self.step(['FORWARD'] + attack_btns, 5)


    def move_214(self, atype='K', strength='M'):
        attack_btns = self._get_buttons(atype, strength)
        # print(f"执行 214{atype} ({strength})")

        self.step(['DOWN'], 3)
        self.step(['DOWN', 'BACK'], 3)
        self.step(['BACK'] + attack_btns, 5)


    def move_623(self, atype='P', strength='H'):
        attack_btns = self._get_buttons(atype, strength)
        # print(f"执行 623{atype} ({strength})")

        self.step(['FORWARD'], 3)
        self.step(['DOWN'], 3)
        self.step(['DOWN', 'FORWARD'] + attack_btns, 5)

    def move_360(self, atype='P', strength='H'):
        """
        转一圈 360度指令 (通常用于摔投类招式)
        按顺序: 上 → 右 → 下 → 左 → 上 + 攻击键
        """
        attack_btns = self._get_buttons(atype, strength)
        # print(f"执行 360{atype} ({strength})")

        # 上 (2帧)
        self.step(['UP'], 2)
        # 右 (2帧)
        self.step(['RIGHT'], 2)
        # 下 (2帧)
        self.step(['DOWN'], 2)
        # 左 (2帧)
        self.step(['LEFT'], 2)
        # 上 + 攻击键 (5帧)
        self.step(['UP'] + attack_btns, 5)

    def move_720(self, atype='P', strength='H'):
        """
        转两圈 720度指令 (超级摔投类招式)
        按顺序: 上 → 右 → 下 → 左 → 上 → 右 → 下 → 左 → 上 + 攻击键
        """
        attack_btns = self._get_buttons(atype, strength)
        # print(f"执行 720{atype} ({strength})")

        # 第一圈
        self.step(['UP'], 1)
        self.step(['RIGHT'], 1)
        self.step(['DOWN'], 1)
        self.step(['LEFT'], 1)
        # 第二圈
        self.step(['UP'], 1)
        self.step(['RIGHT'], 1)
        self.step(['DOWN'], 1)
        self.step(['LEFT'], 1)
        # 上 + 攻击键 (5帧)
        self.step(['UP'] + attack_btns, 2)

    def move_624(self, atype='P', strength='M'):
        """
        624指令: 前 → 下前 → 下 → 下后 → 后 + 攻击键
        精细化的半圆指令输入
        """
        attack_btns = self._get_buttons(atype, strength)
        # print(f"执行 624{atype} ({strength})")

        # 前 (2帧)
        self.step(['FORWARD'], 2)
        # 下前 (2帧)
        self.step(['DOWN', 'FORWARD'], 2)
        # 下 (2帧)
        self.step(['DOWN'], 2)
        # 下后 (2帧)
        self.step(['DOWN', 'BACK'], 2)
        # 后 + 攻击键 (2帧)
        self.step(['BACK'] + attack_btns, 2)


# ================= 基础移动与防御招式封装 =================

    def walk_forward(self, frames=10):
        """
        前走 - 按住前进方向
        frames: 持续帧数 (默认10帧)
        """
        # print(f"前走 {frames}帧")
        self.step(['FORWARD'], frames)

    def walk_backward(self, frames=10):
        """
        后走 - 按住后退方向
        frames: 持续帧数 (默认10帧)
        """
        # print(f"后走 {frames}帧")
        self.step(['BACK'], frames)

    def jump_forward(self):
        """
        前跳 - 斜上前方向
        跳跃总时长约43帧，这里保持输入5帧后释放
        """
        # print("前跳")
        self.step(['UP', 'FORWARD'], 5)
        # 跳跃后空中时间
        self.wait(38)

    def jump_backward(self):
        """
        后跳 - 斜上后方向
        跳跃总时长约40帧，这里保持输入5帧后释放
        """
        # print("后跳")
        self.step(['UP', 'BACK'], 5)
        # 跳跃后空中时间
        self.wait(38)

    def dash_forward(self):
        """
        前前滑步 (前冲) - 快速双击前进方向
        指令: 前 → 松开 → 前
        """
        # print("前前滑步")
        self.wait(1)
        # 第一次前
        self.step(['FORWARD'], 2)
        # 短暂松开 (1帧空档)
        self.wait(1)
        # 第二次前 (持续按住)
        self.step(['FORWARD'], 2)
        self.wait(18)

    def dash_backward(self):
        """
        后后滑步 (后撤) - 快速双击后退方向
        指令: 后 → 松开 → 后
        """
        # print("后后滑步")
        self.wait(1)
        # 第一次后
        self.step(['BACK'], 2)
        # 短暂松开 (1帧空档)
        self.wait(1)
        # 第二次后 (持续按住)
        self.step(['BACK'], 2)
        self.wait(22)

    def crouch_block(self, frames=10):
        """
        蹲防御 - 按住后下方向 (下+后)
        在街霸6中，下+后 = 蹲防御
        frames: 持续帧数 (默认60帧 = 1秒)
        """
        # print(f"蹲防御 {frames}帧")
        self.step(['DOWN', 'BACK'], frames)
    
    def drive_impact(self):
        """斗气迸发 (HP + HK)"""
        # print("执行 Drive Impact")
        self.step(['HP', 'HK'], 2)

    def drive_defense(self, frames=10):
        """斗气防御 (MP + MK)"""
        # print("执行 Drive Defense")
        self.step(['MP', 'MK'], frames)

    def drive_reversal(self):
        """
        斗气反攻 - 前 + HP + HK
        用于从防御状态反击
        """
        # print("执行斗气反攻")
        self.step(['FORWARD', 'HP', 'HK'], 5)

    def throw(self):
        """
        摔投 - LP + LK
        近距离投技
        """
        # print("执行摔投")
        self.step(['LP', 'LK'], 5)

    def back_throw(self):
        """
        后摔投 - 后 + LP + LK
        向后方向投掷对手
        """
        # print("执行后摔投")
        self.step(['BACK', 'LP', 'LK'], 5)

    def drive_dash(self):
        """
        绿冲 - 斗气防御 + 前前滑步
        完美格挡后的快速前冲
        组合技：Drive Defense → Dash Forward
        """
        # print("执行绿冲 (斗气防御+前冲)")
        # 斗气防御 (短暂按住)
        self.step(['MP', 'MK'], 2)
        self.step(['FORWARD', 'MP', 'MK'], 2)
        # 短暂松开
        self.step(['MP', 'MK'], 2)
        # 立即前冲
        self.step(['FORWARD', 'MP', 'MK'], 2)
        self.step(['MP', 'MK'], 2)

    def command_throw(self, strength='M'):
        """
        指令投 - 624指令 (前→下→后 + 腿)
        通常用于近距离投技，比普通投更远
        strength: 'L' (轻), 'M' (中), 'H' (重)
        """
        # print(f"执行指令投 624K ({strength})")

        self.move_624(atype='K', strength=strength)

    def light_punch(self, frames=3):
        """
        轻拳 (LP)
        frames: 持续帧数 (默认3帧)
        """
        # print("轻拳")
        self.step(['LP'], frames)

    def medium_punch(self, frames=3):
        """
        中拳 (MP)
        fraes: 持续帧数 (默认3帧)
        """
        # print("中拳")
        self.step(['MP'], frames)

    def heavy_punch(self, frames=3):
        """
        重拳 (HP)
        frames: 持续帧数 (默认3帧)
        """
        # print("重拳")
        self.step(['HP'], frames)

    def light_kick(self, frames=3):
        """
        轻腿 (LK)
        frames: 持续帧数 (默认3帧)
        """
        # print("轻腿")
        self.step(['LK'], frames)

    def medium_kick(self, frames=3):
        """
        中腿 (MK)
        frames: 持续帧数 (默认3帧)
        """
        # print("中腿")
        self.step(['MK'], frames)

    def heavy_kick(self, frames=3):
        """
        重腿 (HK)
        frames: 持续帧数 (默认3帧)
        """
        # print("重腿")
        self.step(['HK'], frames)



# ================= 本田专用连招 (Honda Combos) =================
    
    def honda_light_combo(self):
        self.step(['BACK', 'DOWN', 'LP'], 6)
        self.step(['BACK', 'DOWN'], 6)
        self.step(['BACK', 'DOWN', 'LP'], 6)
        self.step(['BACK', 'DOWN'], 6)
        self.step(['BACK', 'DOWN', 'LP'], 6)
        self.step(['BACK', 'DOWN'], 10)
        self.step(['UP', 'HK'], 3)
        self.wait(80)
    
    def honda_medium_combo_no_drive(self):
        self.move_214(atype='P', strength='M')
        
        
    def honda_medium_combo(self):
        """
        本田中连招: 中拳 -> 斗气防御 -> 中拳 -> 重拳 -> 本田重连招
        """
        # print("执行本田中连招")

        # 中拳
        # self.medium_punch(frames=3)

        # 斗气防御 (取消)
        self.drive_defense(frames=3)
        
        self.wait(25)

        # 中拳
        self.medium_punch(frames=3)

        # 等待
        self.wait(35)

        # 重拳
        self.heavy_punch(frames=3)

        # 接本田重连招
        self.honda_heavy_combo()

    def honda_heavy_combo(self):
        """
        本田连招1: 前进重拳 -> 236轻腿 -> 下蹲重拳 -> 跳跃重腿
        """
        # print("执行本田连招1")

        # 236轻腿波动
        self.move_236(atype='K', strength='L')

        # 等待恢复
        self.wait(20)

        # 下蹲重拳
        self.step(['DOWN', 'HP'], 3)

        # 下蹲持续
        self.step(['DOWN'], 80)

        # 跳跃重腿
        self.step(['UP', 'HK'], 3)

        self.wait(80)
    
    def honda_46(self, strength='H'):
        """
        本田连招2: 下蓄力 -> 前冲拳
        蓄力指令: 按住下 50帧 -> 前 + 拳
        """
        attack_btns = self._get_buttons('P', strength)
        # print(f"执行本田头槌 {strength})")

        # 按住下蹲蓄力
        self.step(['DOWN','BACK'], 45)

        # 前冲 + 拳
        self.step(['FORWARD'] + attack_btns, 5)


    def honda_28(self, strength='H'):
        """
        本田连招3: 下蓄力 -> 上升头槌
        蓄力指令: 按住下 50帧 -> 上 + 腿
        """
        attack_btns = self._get_buttons('K', strength)
        # print(f"执行本田连招3 (下蓄上升头槌 {strength})")

        # 按住下蹲蓄力
        self.step(['DOWN','BACK'], 45)

        # 上升 + 腿
        self.step(['UP'] + attack_btns, 5)



# ================= 使用示例 =================
if __name__ == "__main__":
    sf = SF6Controller(facing_right=True)
    
    print("3秒后开始测试...")
    time.sleep(3)
    sf.reset()
    
    sf.walk_forward(30)      # 前走30帧
    sf.medium_punch()        # 中拳
    sf.wait(5)              # 等待15帧
    sf.honda_medium_combo_no_drive()  # 本田中连招（无斗气防御）
    print("测试完成")