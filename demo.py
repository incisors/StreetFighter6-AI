"""
Street Fighter 6 RL System Demo
演示如何使用Option-based RL系统的各个组件
"""
import numpy as np
import time

def demo_options():
    """演示Option系统"""
    print("\n" + "="*60)
    print("DEMO 1: Option系统演示")
    print("="*60)
    
    from rl_options import OptionManager
    
    # 创建Option管理器
    manager = OptionManager()
    
    print(f"\n✓ 已加载 {manager.get_action_space_size()} 个Options:")
    print("-" * 60)
    
    for idx in range(manager.get_action_space_size()):
        option_name = manager.get_option_name(idx)
        print(f"  [{idx:2d}] {option_name:25s}", end="")
        
        # 显示Option类型
        if 'Walk' in option_name or 'Jump' in option_name:
            print(" | 类型: 移动")
        elif 'Block' in option_name or 'Nothing' in option_name:
            print(" | 类型: 防御/等待")
        elif 'Combo' in option_name or 'Honda' in option_name:
            print(" | 类型: 连招")
        elif 'Drive' in option_name or 'Throw' in option_name:
            print(" | 类型: 特殊技")
        else:
            print(" | 类型: 基础攻击")
    
    # 测试有效动作筛选
    print("\n" + "-" * 60)
    print("测试有效动作筛选：")
    
    # 模拟不同场景的状态
    scenarios = {
        "远距离场景": np.array([0]*22 + [0.5] + [0]*3),  # 距离0.5
        "近距离场景": np.array([0]*8 + [0.5] + [0]*13 + [0.15] + [0]*3),  # 距离0.15, Drive 0.5
        "极近距离场景": np.array([0]*22 + [0.05] + [0]*3),  # 距离0.05
    }
    
    for scenario_name, state in scenarios.items():
        valid_actions = manager.get_valid_options(state)
        print(f"\n{scenario_name} (距离={state[22]:.2f}):")
        print(f"  有效Options: {len(valid_actions)}/{manager.get_action_space_size()}")
        print(f"  Options: ", end="")
        print(", ".join([manager.get_option_name(idx) for idx in valid_actions[:5]]) + "...")


def demo_agent():
    """演示RL Agent"""
    print("\n" + "="*60)
    print("DEMO 2: PPO Agent演示")
    print("="*60)
    
    from rl_agent import PPOAgent
    
    # 创建智能体
    agent = PPOAgent(state_dim=26, action_dim=16)
    
    print(f"\n✓ PPO Agent已创建:")
    print(f"  计算设备: {agent.device}")
    print(f"  策略网络参数量: {sum(p.numel() for p in agent.policy_net.parameters()):,}")
    print(f"  价值网络参数量: {sum(p.numel() for p in agent.value_net.parameters()):,}")
    
    # 模拟状态
    test_state = np.random.randn(26)
    test_state[22] = 0.3  # 设置距离
    test_state[8] = 0.8   # 自己血量80%
    test_state[19] = 0.6  # 对手血量60%
    
    print("\n测试动作选择:")
    print(f"  当前状态: 距离={test_state[22]:.2f}, 我方HP={test_state[8]:.0%}, 敌方HP={test_state[19]:.0%}")
    
    # 选择动作（探索模式）
    valid_actions = [0, 1, 5, 10, 11, 12]
    action, log_prob = agent.select_action(test_state, valid_actions, explore=True)
    
    print(f"  探索模式: 选择动作 {action} (log_prob={log_prob:.4f})")
    
    # 选择动作（贪婪模式）
    action_greedy, log_prob_greedy = agent.select_action(test_state, valid_actions, explore=False)
    
    print(f"  贪婪模式: 选择动作 {action_greedy} (log_prob={log_prob_greedy:.4f})")
    
    # 模拟训练
    print("\n模拟训练更新:")
    
    # 生成随机经验
    for i in range(100):
        state = np.random.randn(26)
        action = np.random.randint(0, 16)
        reward = np.random.uniform(-10, 50)
        next_state = np.random.randn(26)
        done = np.random.random() < 0.1
        log_prob = np.random.uniform(-2, 0)
        
        agent.store_transition(state, action, reward, next_state, done, log_prob)
    
    print(f"  已存储 {len(agent.buffer)} 条经验")
    
    # 执行更新
    stats = agent.update(batch_size=32, epochs=2)
    
    print(f"  训练统计:")
    for key, value in stats.items():
        print(f"    {key}: {value:.4f}")


def demo_reward_function():
    """演示奖励函数"""
    print("\n" + "="*60)
    print("DEMO 3: 奖励函数演示")
    print("="*60)
    
    from rl_environment import RewardFunction
    
    reward_fn = RewardFunction()
    
    print("\n奖励函数权重配置:")
    for key, value in reward_fn.weights.items():
        print(f"  {key:20s}: {value:8.1f}")
    
    # 测试场景1: 轻拳命中
    print("\n" + "-" * 60)
    print("场景1: 轻拳命中 (命中确认)")
    
    prev_state = np.zeros(26)
    prev_state[8] = 1.0   # 我方满血
    prev_state[19] = 0.8  # 对手80%血
    prev_state[23] = 0.8  # 对手上一帧血量
    
    next_state = prev_state.copy()
    next_state[19] = 0.75  # 对手掉血到75%
    next_state[25] = 0.75  # 当前帧血量
    
    reward, details = reward_fn.compute_reward(prev_state, 5, next_state, "LightPunch")
    
    print(f"  造成伤害: {prev_state[19] - next_state[19]:.2%}")
    print(f"  总奖励: {reward:.2f}")
    print(f"  奖励明细:")
    for key, value in details.items():
        print(f"    {key}: {value:.2f}")
    
    # 测试场景2: 连击
    print("\n" + "-" * 60)
    print("场景2: 3连击")
    
    for i in range(3):
        prev_state = next_state.copy()
        next_state = prev_state.copy()
        next_state[19] -= 0.05  # 每次5%伤害
        next_state[23] = prev_state[19]
        next_state[25] = next_state[19]
        
        reward, details = reward_fn.compute_reward(prev_state, 10, next_state, "HondaLightCombo")
        
        print(f"\n  第{i+1}击: 奖励={reward:.2f}, 连击数={reward_fn.combo_count}")
        if 'combo_bonus' in details:
            print(f"    连击奖励: +{details['combo_bonus']:.2f}")
    
    # 测试场景3: 受到伤害
    print("\n" + "-" * 60)
    print("场景3: 受到伤害")
    
    prev_state = next_state.copy()
    next_state = prev_state.copy()
    next_state[8] -= 0.1  # 我方掉10%血
    
    reward, details = reward_fn.compute_reward(prev_state, 3, next_state, "CrouchBlock")
    
    print(f"  受到伤害: {prev_state[8] - next_state[8]:.2%}")
    print(f"  总奖励: {reward:.2f}")
    print(f"  连击数重置: {reward_fn.combo_count}")


def demo_state_vector():
    """演示状态向量结构"""
    print("\n" + "="*60)
    print("DEMO 4: 26维状态向量结构")
    print("="*60)
    
    # 创建示例状态
    state = np.random.rand(26) * 0.5 + 0.25  # [0.25, 0.75]范围
    
    # 设置一些有意义的值
    state[8] = 0.65   # 我方血量65%
    state[9] = 0.45   # Drive 45%
    state[10] = 2/3   # Super 2级
    state[19] = 0.80  # 对手血量80%
    state[20] = 0.60  # 对手Drive 60%
    state[21] = 1/3   # 对手Super 1级
    state[22] = 0.25  # 距离0.25
    state[7] = 0      # 在地面
    state[18] = 1     # 对手跳跃
    
    print("\n状态向量解析:")
    print("-" * 60)
    
    print("\n【自身物理状态】 (索引 0-7)")
    print(f"  位置: 宽度={state[0]:.3f}, 高度={state[1]:.3f}")
    print(f"  速度: vx={state[2]:.3f}, vy={state[3]:.3f}")
    print(f"  形变: dw={state[4]:.3f}, dh={state[5]:.3f}")
    print(f"  墙距: {state[6]:.3f}")
    print(f"  跳跃: {'空中' if state[7] > 0.5 else '地面'}")
    
    print("\n【自身资源】 (索引 8-10)")
    print(f"  HP: {state[8]:.1%}")
    print(f"  Drive: {state[9]:.1%}")
    print(f"  Super: {int(state[10] * 3)}级")
    
    print("\n【对手物理状态】 (索引 11-18)")
    print(f"  位置: 宽度={state[11]:.3f}, 高度={state[12]:.3f}")
    print(f"  速度: vx={state[13]:.3f}, vy={state[14]:.3f}")
    print(f"  形变: dw={state[15]:.3f}, dh={state[16]:.3f}")
    print(f"  墙距: {state[17]:.3f}")
    print(f"  跳跃: {'空中' if state[18] > 0.5 else '地面'}")
    
    print("\n【对手资源】 (索引 19-21)")
    print(f"  HP: {state[19]:.1%}")
    print(f"  Drive: {state[20]:.1%}")
    print(f"  Super: {int(state[21] * 3)}级")
    
    print("\n【相对位置】 (索引 22)")
    print(f"  距离: {state[22]:.3f} ({'近距离' if state[22] < 0.2 else '中距离' if state[22] < 0.4 else '远距离'})")
    
    print("\n【命中检测】 (索引 23-25) - 核心功能！")
    print(f"  对手血量历史:")
    print(f"    t-2帧: {state[23]:.3f}")
    print(f"    t-1帧: {state[24]:.3f}")
    print(f"    t帧:   {state[25]:.3f}")
    
    # 模拟命中检测
    state[23] = 0.82
    state[25] = 0.75
    hit_detected = state[23] - state[25] > 0.005
    print(f"\n  命中检测: {'✓ 命中确认!' if hit_detected else '✗ 未命中'}")
    print(f"  伤害量: {(state[23] - state[25]):.2%}")


def demo_integration():
    """演示完整系统集成（不需要游戏运行）"""
    print("\n" + "="*60)
    print("DEMO 5: 系统集成示例")
    print("="*60)
    
    from rl_options import OptionManager
    from rl_agent import PPOAgent
    from rl_environment import RewardFunction
    
    print("\n模拟训练流程:")
    print("-" * 60)
    
    # 初始化组件
    option_manager = OptionManager()
    agent = PPOAgent(state_dim=26, action_dim=option_manager.get_action_space_size())
    reward_fn = RewardFunction()
    
    print("\n1. 初始化环境")
    print(f"   ✓ Option数量: {option_manager.get_action_space_size()}")
    print(f"   ✓ Agent参数量: {sum(p.numel() for p in agent.policy_net.parameters()):,}")
    
    # 模拟episode
    print("\n2. 模拟Episode")
    
    state = np.random.rand(26)
    state[8] = 1.0    # 满血开局
    state[19] = 1.0
    state[22] = 0.3   # 中距离
    
    total_reward = 0
    
    for step in range(5):
        print(f"\n   Step {step + 1}:")
        
        # 获取有效动作
        valid_actions = option_manager.get_valid_options(state)
        print(f"     有效Options: {len(valid_actions)}")
        
        # 选择动作
        action, log_prob = agent.select_action(state, valid_actions, explore=True)
        option_name = option_manager.get_option_name(action)
        print(f"     选择: {option_name} (动作{action})")
        
        # 模拟执行结果
        next_state = state.copy()
        
        # 模拟状态变化
        if 'Attack' in option_name or 'Combo' in option_name or 'Punch' in option_name:
            # 攻击命中，对手掉血
            damage = np.random.uniform(0.05, 0.15)
            next_state[23] = state[19]  # 保存上一帧血量
            next_state[19] -= damage
            next_state[25] = next_state[19]
            print(f"     命中! 造成 {damage:.1%} 伤害")
        else:
            # 移动/防御
            next_state[22] += np.random.uniform(-0.1, 0.1)  # 距离变化
            next_state[22] = np.clip(next_state[22], 0.1, 0.6)
        
        # 计算奖励
        reward, details = reward_fn.compute_reward(state, action, next_state, option_name)
        print(f"     奖励: {reward:.2f}")
        
        # 存储转换
        agent.store_transition(state, action, reward, next_state, False, log_prob)
        
        total_reward += reward
        state = next_state
    
    print(f"\n   Episode总奖励: {total_reward:.2f}")
    print(f"   连击数: {reward_fn.combo_count}")
    
    print("\n3. 训练更新")
    
    # 填充更多随机数据以达到batch size
    for _ in range(64):
        s = np.random.rand(26)
        a = np.random.randint(0, option_manager.get_action_space_size())
        r = np.random.uniform(-10, 50)
        ns = np.random.rand(26)
        agent.store_transition(s, a, r, ns, False, np.random.uniform(-2, 0))
    
    stats = agent.update(batch_size=32, epochs=2)
    print(f"   训练完成:")
    for key, value in stats.items():
        print(f"     {key}: {value:.4f}")


def main():
    """主演示函数"""
    print("\n╔════════════════════════════════════════════════════════════╗")
    print("║   Street Fighter 6 Option-based RL System Demo            ║")
    print("╚════════════════════════════════════════════════════════════╝")
    
    demos = [
        ("Option系统", demo_options),
        ("PPO Agent", demo_agent),
        ("奖励函数", demo_reward_function),
        ("26维状态向量", demo_state_vector),
        ("系统集成", demo_integration),
    ]
    
    print("\n可用演示:")
    for i, (name, _) in enumerate(demos, 1):
        print(f"  [{i}] {name}")
    print(f"  [0] 运行所有演示")
    print(f"  [Q] 退出")
    
    while True:
        choice = input("\n请选择 (0-5, Q): ").strip().upper()
        
        if choice == 'Q':
            print("\n再见！")
            break
        
        try:
            choice_num = int(choice)
            
            if choice_num == 0:
                # 运行所有演示
                for name, demo_func in demos:
                    demo_func()
                    time.sleep(1)
                print("\n✓ 所有演示完成！")
                break
            
            elif 1 <= choice_num <= len(demos):
                name, demo_func = demos[choice_num - 1]
                demo_func()
            else:
                print("无效选择，请重试")
        
        except ValueError:
            print("无效输入，请输入数字或Q")
        except KeyboardInterrupt:
            print("\n\n演示中断")
            break
        except Exception as e:
            print(f"\n✗ 演示出错: {e}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    main()
