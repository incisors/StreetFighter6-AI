"""
Street Fighter 6 Option-based RL Training Script
训练智能体学习"出招确认击中再跟上连招"
"""
import argparse
import os
import time
import json
from datetime import datetime
from typing import Dict, List
import numpy as np

import torch

from rl_environment import SF6Environment
from rl_agent import PPOAgent
from rl_options import OptionManager


class TrainingLogger:
    """训练日志记录器"""
    
    def __init__(self, log_dir: str = 'logs'):
        self.log_dir = log_dir
        os.makedirs(log_dir, exist_ok=True)
        
        # 创建本次训练的子目录
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        self.run_dir = os.path.join(log_dir, f'run_{timestamp}')
        os.makedirs(self.run_dir, exist_ok=True)
        
        # 日志文件
        self.log_file = os.path.join(self.run_dir, 'training.log')
        self.metrics_file = os.path.join(self.run_dir, 'metrics.json')
        
        # 指标存储
        self.metrics = {
            'episode_rewards': [],
            'episode_lengths': [],
            'win_rate': [],
            'avg_damage_dealt': [],
            'avg_damage_taken': [],
            'max_combo': [],
            'policy_loss': [],
            'value_loss': [],
        }
        
        print(f"Logging to: {self.run_dir}")
    
    def log(self, message: str, print_console: bool = True):
        """写入日志"""
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        log_message = f"[{timestamp}] {message}"
        
        if print_console:
            print(log_message)
        
        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(log_message + '\n')
    
    def log_episode(self, episode: int, stats: Dict):
        """记录episode统计"""
        self.metrics['episode_rewards'].append(stats.get('total_reward', 0))
        self.metrics['episode_lengths'].append(stats.get('actions_taken', 0))
        self.metrics['avg_damage_dealt'].append(stats.get('damage_dealt', 0))
        self.metrics['avg_damage_taken'].append(stats.get('damage_taken', 0))
        self.metrics['max_combo'].append(stats.get('combo_max', 0))
    
    def log_training(self, train_stats: Dict):
        """记录训练统计"""
        if 'policy_loss' in train_stats:
            self.metrics['policy_loss'].append(train_stats['policy_loss'])
        if 'value_loss' in train_stats:
            self.metrics['value_loss'].append(train_stats['value_loss'])
    
    def save_metrics(self):
        """保存指标到JSON"""
        with open(self.metrics_file, 'w', encoding='utf-8') as f:
            json.dump(self.metrics, f, indent=2)
    
    def print_summary(self, episode: int, window: int = 100):
        """打印训练摘要"""
        if len(self.metrics['episode_rewards']) < window:
            return
        
        recent_rewards = self.metrics['episode_rewards'][-window:]
        recent_damage_dealt = self.metrics['avg_damage_dealt'][-window:]
        recent_damage_taken = self.metrics['avg_damage_taken'][-window:]
        recent_combo = self.metrics['max_combo'][-window:]
        
        summary = f"""
╔══════════════════════════════════════════════════════════════╗
║  Episode {episode:5d} - 最近{window}局统计                    
╠══════════════════════════════════════════════════════════════╣
║  平均奖励: {np.mean(recent_rewards):8.2f} (±{np.std(recent_rewards):6.2f})
║  平均伤害输出: {np.mean(recent_damage_dealt):6.2%}
║  平均受伤: {np.mean(recent_damage_taken):6.2%}
║  最大连击: {np.max(recent_combo):3.0f} 击
║  连击平均: {np.mean(recent_combo):5.2f} 击
╚══════════════════════════════════════════════════════════════╝
"""
        self.log(summary, print_console=True)


def train(
    num_episodes: int = 1000,
    max_steps_per_episode: int = 1800,
    update_frequency: int = 10,
    save_frequency: int = 100,
    monitor_index: int = 2,
    model_save_dir: str = 'models',
    log_dir: str = 'logs',
    resume_from: str = None,
):
    """
    训练主函数
    
    Args:
        num_episodes: 训练episode数量
        max_steps_per_episode: 每个episode最大步数
        update_frequency: 更新网络的频率（每N个episode）
        save_frequency: 保存模型的频率（每N个episode）
        monitor_index: 显示器索引
        model_save_dir: 模型保存目录
        log_dir: 日志目录
        resume_from: 从checkpoint恢复训练
    """
    # 创建目录
    os.makedirs(model_save_dir, exist_ok=True)
    
    # 初始化日志
    logger = TrainingLogger(log_dir)
    logger.log("=" * 60)
    logger.log("Street Fighter 6 Option-based RL Training")
    logger.log("=" * 60)
    
    # 初始化环境
    logger.log("Initializing environment...")
    env = SF6Environment(
        monitor_index=monitor_index,
        yolo_model_path='yolov8n.pt',
        frame_skip=4,
        max_episode_steps=max_steps_per_episode
    )
    
    # 初始化智能体
    logger.log("Initializing PPO agent...")
    action_dim = env.option_manager.get_action_space_size()
    agent = PPOAgent(
        state_dim=26,
        action_dim=action_dim,
        lr_policy=3e-4,
        lr_value=1e-3,
        gamma=0.99,
        gae_lambda=0.95,
        clip_epsilon=0.2,
        entropy_coef=0.01,
    )
    
    start_episode = 0
    
    # 从checkpoint恢复
    if resume_from and os.path.exists(resume_from):
        logger.log(f"Resuming from checkpoint: {resume_from}")
        agent.load(resume_from)
        # 尝试从文件名提取episode数
        try:
            start_episode = int(resume_from.split('_')[-1].split('.')[0])
        except:
            start_episode = 0
    
    logger.log(f"Training configuration:")
    logger.log(f"  Episodes: {num_episodes}")
    logger.log(f"  Max steps per episode: {max_steps_per_episode}")
    logger.log(f"  Action space: {action_dim} options")
    logger.log(f"  State space: 26 dimensions")
    logger.log(f"  Device: {agent.device}")
    logger.log(f"  Update frequency: every {update_frequency} episodes")
    logger.log(f"  Save frequency: every {save_frequency} episodes")
    logger.log("")
    
    # 打印所有Options
    logger.log("Available Options:")
    for i in range(action_dim):
        logger.log(f"  {i:2d}: {env.option_manager.get_option_name(i)}")
    logger.log("")
    
    # ========== 训练循环 ==========
    try:
        for episode in range(start_episode, num_episodes):
            episode_start_time = time.time()
            
            # 重置环境
            state = env.reset()
            done = False
            episode_reward = 0
            step_count = 0
            
            logger.log(f"\n{'='*60}")
            logger.log(f"Episode {episode + 1}/{num_episodes}")
            logger.log(f"{'='*60}")
            
            # Episode循环
            while not done and step_count < max_steps_per_episode:
                # 获取有效动作
                valid_actions = env.get_valid_actions()
                
                # 选择动作
                action, log_prob = agent.select_action(state, valid_actions, explore=True)
                
                # 执行动作
                next_state, reward, done, info = env.step(action)
                
                # 存储转换
                agent.store_transition(state, action, reward, next_state, done, log_prob)
                
                # 更新状态
                state = next_state
                episode_reward += reward
                step_count += 1
                
                # 打印步骤信息（每10步）
                if step_count % 10 == 0:
                    logger.log(
                        f"  Step {step_count:3d}: "
                        f"Action={env.option_manager.get_option_name(action):20s} "
                        f"Reward={reward:7.2f} "
                        f"HP: Self={state[8]:.2%} Opp={state[19]:.2%}"
                    )
            
            # Episode结束
            episode_time = time.time() - episode_start_time
            
            # 记录统计
            episode_stats = info.get('episode_stats', {})
            episode_stats['total_reward'] = episode_reward
            episode_stats['actions_taken'] = step_count
            
            logger.log_episode(episode, episode_stats)
            
            logger.log(f"\nEpisode {episode + 1} finished:")
            logger.log(f"  Total reward: {episode_reward:.2f}")
            logger.log(f"  Steps taken: {step_count}")
            logger.log(f"  Damage dealt: {episode_stats.get('damage_dealt', 0):.2%}")
            logger.log(f"  Damage taken: {episode_stats.get('damage_taken', 0):.2%}")
            logger.log(f"  Max combo: {episode_stats.get('combo_max', 0)} hits")
            logger.log(f"  Time: {episode_time:.2f}s")
            logger.log(f"  Termination: {info.get('termination_reason', 'unknown')}")
            
            # 更新网络
            if (episode + 1) % update_frequency == 0:
                logger.log("\n--- Training neural networks ---")
                train_stats = agent.update(batch_size=64, epochs=4)
                
                if train_stats:
                    logger.log(f"  Policy loss: {train_stats['policy_loss']:.4f}")
                    logger.log(f"  Value loss: {train_stats['value_loss']:.4f}")
                    logger.log(f"  Entropy: {train_stats['entropy']:.4f}")
                    logger.log(f"  Avg reward: {train_stats['avg_reward']:.2f}")
                    
                    logger.log_training(train_stats)
            
            # 保存模型
            if (episode + 1) % save_frequency == 0:
                save_path = os.path.join(model_save_dir, f'model_episode_{episode + 1}.pth')
                agent.save(save_path)
                logger.log(f"\n✓ Model saved: {save_path}")
            
            # 打印摘要（每100个episode）
            if (episode + 1) % 100 == 0:
                logger.print_summary(episode + 1, window=100)
                logger.save_metrics()
    
    except KeyboardInterrupt:
        logger.log("\n\n!!! Training interrupted by user !!!")
    
    except Exception as e:
        logger.log(f"\n\n!!! Training error: {e} !!!")
        import traceback
        logger.log(traceback.format_exc())
    
    finally:
        # 保存最终模型
        final_path = os.path.join(model_save_dir, 'model_final.pth')
        agent.save(final_path)
        logger.log(f"\nFinal model saved: {final_path}")
        
        # 保存最终指标
        logger.save_metrics()
        logger.log(f"Metrics saved: {logger.metrics_file}")
        
        # 关闭环境
        env.close()
        
        logger.log("\n" + "=" * 60)
        logger.log("Training completed!")
        logger.log("=" * 60)


def evaluate(
    model_path: str,
    num_episodes: int = 10,
    monitor_index: int = 2,
    render: bool = True
):
    """
    评估模型
    
    Args:
        model_path: 模型路径
        num_episodes: 评估episode数
        monitor_index: 显示器索引
        render: 是否渲染
    """
    print("=" * 60)
    print("Street Fighter 6 Model Evaluation")
    print("=" * 60)
    
    # 初始化环境
    env = SF6Environment(
        monitor_index=monitor_index,
        yolo_model_path='yolov8n.pt',
        frame_skip=4,
        max_episode_steps=1800
    )
    
    # 初始化智能体
    action_dim = env.option_manager.get_action_space_size()
    agent = PPOAgent(state_dim=26, action_dim=action_dim)
    agent.load(model_path)
    
    print(f"Model loaded: {model_path}")
    print(f"Evaluating for {num_episodes} episodes...\n")
    
    # 统计
    total_rewards = []
    win_count = 0
    
    for episode in range(num_episodes):
        state = env.reset()
        done = False
        episode_reward = 0
        
        print(f"\n--- Episode {episode + 1}/{num_episodes} ---")
        
        while not done:
            # 获取有效动作
            valid_actions = env.get_valid_actions()
            
            # 贪婪选择（不探索）
            action, _ = agent.select_action(state, valid_actions, explore=False)
            
            # 执行
            next_state, reward, done, info = env.step(action)
            
            episode_reward += reward
            state = next_state
            
            if render:
                env.render()
        
        # 判断胜负
        if state[19] <= 0.01:  # 对手血量耗尽
            win_count += 1
            result = "WIN"
        elif state[8] <= 0.01:
            result = "LOSE"
        else:
            result = "DRAW"
        
        total_rewards.append(episode_reward)
        
        stats = info.get('episode_stats', {})
        print(f"\nEpisode {episode + 1} - {result}")
        print(f"  Reward: {episode_reward:.2f}")
        print(f"  Damage dealt: {stats.get('damage_dealt', 0):.2%}")
        print(f"  Max combo: {stats.get('combo_max', 0)} hits")
    
    # 总结
    print("\n" + "=" * 60)
    print("Evaluation Summary")
    print("=" * 60)
    print(f"  Episodes: {num_episodes}")
    print(f"  Win rate: {win_count}/{num_episodes} ({win_count/num_episodes*100:.1f}%)")
    print(f"  Avg reward: {np.mean(total_rewards):.2f} (±{np.std(total_rewards):.2f})")
    print("=" * 60)
    
    env.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='SF6 Option-based RL Training')
    
    parser.add_argument('--mode', type=str, default='train', choices=['train', 'eval'],
                       help='Training or evaluation mode')
    parser.add_argument('--episodes', type=int, default=1000,
                       help='Number of training episodes')
    parser.add_argument('--max-steps', type=int, default=1800,
                       help='Max steps per episode')
    parser.add_argument('--update-freq', type=int, default=10,
                       help='Update network every N episodes')
    parser.add_argument('--save-freq', type=int, default=100,
                       help='Save model every N episodes')
    parser.add_argument('--monitor', type=int, default=2,
                       help='Monitor index for screen capture')
    parser.add_argument('--model-dir', type=str, default='models',
                       help='Model save directory')
    parser.add_argument('--log-dir', type=str, default='logs',
                       help='Log directory')
    parser.add_argument('--resume', type=str, default=None,
                       help='Resume from checkpoint')
    parser.add_argument('--eval-model', type=str, default='models/model_final.pth',
                       help='Model path for evaluation')
    parser.add_argument('--eval-episodes', type=int, default=10,
                       help='Number of evaluation episodes')
    
    args = parser.parse_args()
    
    if args.mode == 'train':
        train(
            num_episodes=args.episodes,
            max_steps_per_episode=args.max_steps,
            update_frequency=args.update_freq,
            save_frequency=args.save_freq,
            monitor_index=args.monitor,
            model_save_dir=args.model_dir,
            log_dir=args.log_dir,
            resume_from=args.resume
        )
    
    elif args.mode == 'eval':
        evaluate(
            model_path=args.eval_model,
            num_episodes=args.eval_episodes,
            monitor_index=args.monitor,
            render=True
        )
