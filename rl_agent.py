"""
Reinforcement Learning Agent for Street Fighter 6
基于PPO算法的Option-based强化学习智能体
"""
import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
from torch.distributions import Categorical
import numpy as np
from typing import Tuple, List, Optional
from collections import deque
import random


class PolicyNetwork(nn.Module):
    """
    策略网络：输入26维状态，输出每个Option的概率分布
    """
    
    def __init__(self, state_dim: int = 26, action_dim: int = 16, hidden_dim: int = 256):
        super(PolicyNetwork, self).__init__()
        
        self.network = nn.Sequential(
            nn.Linear(state_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.ReLU(),
            nn.Dropout(0.1),
            
            nn.Linear(hidden_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.ReLU(),
            nn.Dropout(0.1),
            
            nn.Linear(hidden_dim, hidden_dim // 2),
            nn.LayerNorm(hidden_dim // 2),
            nn.ReLU(),
            
            nn.Linear(hidden_dim // 2, action_dim)
        )
        
        # 初始化权重
        self._initialize_weights()
    
    def _initialize_weights(self):
        """使用正交初始化提高训练稳定性"""
        for m in self.modules():
            if isinstance(m, nn.Linear):
                nn.init.orthogonal_(m.weight, gain=np.sqrt(2))
                nn.init.constant_(m.bias, 0.0)
    
    def forward(self, state: torch.Tensor, valid_actions_mask: Optional[torch.Tensor] = None) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        前向传播
        Args:
            state: [batch, 26] 状态向量
            valid_actions_mask: [batch, action_dim] 有效动作掩码 (1=可用, 0=不可用)
        Returns:
            action_probs: [batch, action_dim] 动作概率分布
            log_probs: [batch, action_dim] 对数概率
        """
        logits = self.network(state)
        
        # 应用有效动作掩码
        if valid_actions_mask is not None:
            # 将无效动作的logit设为-inf
            logits = logits.masked_fill(valid_actions_mask == 0, float('-inf'))
        
        # Softmax得到概率分布
        action_probs = F.softmax(logits, dim=-1)
        log_probs = F.log_softmax(logits, dim=-1)
        
        return action_probs, log_probs
    
    def sample_action(self, state: np.ndarray, valid_actions: Optional[List[int]] = None) -> Tuple[int, float]:
        """
        采样一个动作
        Args:
            state: [26] numpy状态向量
            valid_actions: 有效动作索引列表
        Returns:
            action: 选择的动作索引
            log_prob: 该动作的对数概率
        """
        state_tensor = torch.FloatTensor(state).unsqueeze(0)
        
        # 创建有效动作掩码
        if valid_actions is not None:
            mask = torch.zeros(1, self.network[-1].out_features)
            for a in valid_actions:
                mask[0, a] = 1.0
        else:
            mask = None
        
        with torch.no_grad():
            action_probs, log_probs = self.forward(state_tensor, mask)
        
        # 从概率分布中采样
        dist = Categorical(action_probs)
        action = dist.sample()
        
        return action.item(), log_probs[0, action].item()


class ValueNetwork(nn.Module):
    """
    价值网络：估计状态价值V(s)
    """
    
    def __init__(self, state_dim: int = 26, hidden_dim: int = 256):
        super(ValueNetwork, self).__init__()
        
        self.network = nn.Sequential(
            nn.Linear(state_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.ReLU(),
            
            nn.Linear(hidden_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.ReLU(),
            
            nn.Linear(hidden_dim, hidden_dim // 2),
            nn.ReLU(),
            
            nn.Linear(hidden_dim // 2, 1)
        )
        
        self._initialize_weights()
    
    def _initialize_weights(self):
        for m in self.modules():
            if isinstance(m, nn.Linear):
                nn.init.orthogonal_(m.weight, gain=np.sqrt(2))
                nn.init.constant_(m.bias, 0.0)
    
    def forward(self, state: torch.Tensor) -> torch.Tensor:
        """
        前向传播
        Args:
            state: [batch, 26]
        Returns:
            value: [batch, 1] 状态价值
        """
        return self.network(state)


class ReplayBuffer:
    """
    经验回放缓冲区
    """
    
    def __init__(self, capacity: int = 10000):
        self.buffer = deque(maxlen=capacity)
    
    def push(self, state, action, reward, next_state, done, log_prob):
        """存储一条经验"""
        self.buffer.append((state, action, reward, next_state, done, log_prob))
    
    def sample(self, batch_size: int) -> Tuple:
        """随机采样一批经验"""
        batch = random.sample(self.buffer, min(batch_size, len(self.buffer)))
        
        states, actions, rewards, next_states, dones, log_probs = zip(*batch)
        
        return (
            np.array(states),
            np.array(actions),
            np.array(rewards),
            np.array(next_states),
            np.array(dones),
            np.array(log_probs)
        )
    
    def __len__(self):
        return len(self.buffer)
    
    def clear(self):
        self.buffer.clear()


class PPOAgent:
    """
    PPO (Proximal Policy Optimization) 强化学习智能体
    专为Street Fighter 6的Option-based控制设计
    """
    
    def __init__(
        self,
        state_dim: int = 26,
        action_dim: int = 16,
        lr_policy: float = 3e-4,
        lr_value: float = 1e-3,
        gamma: float = 0.99,
        gae_lambda: float = 0.95,
        clip_epsilon: float = 0.2,
        entropy_coef: float = 0.01,
        value_coef: float = 0.5,
        max_grad_norm: float = 0.5,
        device: str = 'cuda' if torch.cuda.is_available() else 'cpu'
    ):
        """
        Args:
            state_dim: 状态维度 (26)
            action_dim: 动作维度 (Options数量)
            lr_policy: 策略网络学习率
            lr_value: 价值网络学习率
            gamma: 折扣因子
            gae_lambda: GAE优势估计的lambda
            clip_epsilon: PPO裁剪参数
            entropy_coef: 熵正则化系数
            value_coef: 价值损失系数
            max_grad_norm: 梯度裁剪阈值
            device: 计算设备
        """
        self.device = torch.device(device)
        
        # 网络
        self.policy_net = PolicyNetwork(state_dim, action_dim).to(self.device)
        self.value_net = ValueNetwork(state_dim).to(self.device)
        
        # 优化器
        self.policy_optimizer = optim.Adam(self.policy_net.parameters(), lr=lr_policy)
        self.value_optimizer = optim.Adam(self.value_net.parameters(), lr=lr_value)
        
        # 超参数
        self.gamma = gamma
        self.gae_lambda = gae_lambda
        self.clip_epsilon = clip_epsilon
        self.entropy_coef = entropy_coef
        self.value_coef = value_coef
        self.max_grad_norm = max_grad_norm
        
        # 经验缓冲
        self.buffer = ReplayBuffer(capacity=10000)
        
        # 统计信息
        self.training_stats = {
            'policy_loss': [],
            'value_loss': [],
            'entropy': [],
            'total_reward': []
        }
    
    def select_action(self, state: np.ndarray, valid_actions: Optional[List[int]] = None, 
                     explore: bool = True) -> Tuple[int, float]:
        """
        选择动作
        Args:
            state: 当前状态 [26]
            valid_actions: 有效动作列表
            explore: 是否探索（训练时True，测试时False）
        Returns:
            action: 选择的动作索引
            log_prob: 动作的对数概率
        """
        if explore:
            return self.policy_net.sample_action(state, valid_actions)
        else:
            # 贪婪策略：选择概率最高的动作
            state_tensor = torch.FloatTensor(state).unsqueeze(0).to(self.device)
            
            if valid_actions is not None:
                mask = torch.zeros(1, self.policy_net.network[-1].out_features).to(self.device)
                for a in valid_actions:
                    mask[0, a] = 1.0
            else:
                mask = None
            
            with torch.no_grad():
                action_probs, log_probs = self.policy_net(state_tensor, mask)
            
            action = action_probs.argmax(dim=-1).item()
            return action, log_probs[0, action].item()
    
    def store_transition(self, state, action, reward, next_state, done, log_prob):
        """存储一条转换"""
        self.buffer.push(state, action, reward, next_state, done, log_prob)
    
    def compute_gae(self, rewards: np.ndarray, values: np.ndarray, 
                   next_values: np.ndarray, dones: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """
        计算广义优势估计 (GAE)
        Args:
            rewards: [batch] 奖励
            values: [batch] 当前状态价值
            next_values: [batch] 下一状态价值
            dones: [batch] 是否终止
        Returns:
            advantages: [batch] 优势估计
            returns: [batch] 回报
        """
        advantages = np.zeros_like(rewards)
        last_gae = 0
        
        for t in reversed(range(len(rewards))):
            if t == len(rewards) - 1:
                next_value = next_values[t] * (1 - dones[t])
            else:
                next_value = values[t + 1]
            
            # TD error
            delta = rewards[t] + self.gamma * next_value - values[t]
            
            # GAE
            advantages[t] = last_gae = delta + self.gamma * self.gae_lambda * (1 - dones[t]) * last_gae
        
        # 回报 = 优势 + 价值
        returns = advantages + values
        
        return advantages, returns
    
    def update(self, batch_size: int = 64, epochs: int = 4) -> dict:
        """
        更新策略和价值网络
        Args:
            batch_size: 批次大小
            epochs: 训练轮数
        Returns:
            训练统计信息
        """
        if len(self.buffer) < batch_size:
            return {}
        
        # 采样经验
        states, actions, rewards, next_states, dones, old_log_probs = self.buffer.sample(batch_size)
        
        # 转换为tensor
        states_t = torch.FloatTensor(states).to(self.device)
        actions_t = torch.LongTensor(actions).to(self.device)
        rewards_t = torch.FloatTensor(rewards).to(self.device)
        next_states_t = torch.FloatTensor(next_states).to(self.device)
        dones_t = torch.FloatTensor(dones).to(self.device)
        old_log_probs_t = torch.FloatTensor(old_log_probs).to(self.device)
        
        # 计算价值和优势
        with torch.no_grad():
            values = self.value_net(states_t).squeeze(-1).cpu().numpy()
            next_values = self.value_net(next_states_t).squeeze(-1).cpu().numpy()
        
        advantages, returns = self.compute_gae(rewards, values, next_values, dones)
        
        # 标准化优势
        advantages = (advantages - advantages.mean()) / (advantages.std() + 1e-8)
        
        advantages_t = torch.FloatTensor(advantages).to(self.device)
        returns_t = torch.FloatTensor(returns).to(self.device)
        
        # 多轮训练
        total_policy_loss = 0
        total_value_loss = 0
        total_entropy = 0
        
        for epoch in range(epochs):
            # === 更新策略网络 ===
            action_probs, new_log_probs = self.policy_net(states_t)
            new_log_probs_selected = new_log_probs.gather(1, actions_t.unsqueeze(-1)).squeeze(-1)
            
            # PPO裁剪目标
            ratio = torch.exp(new_log_probs_selected - old_log_probs_t)
            surr1 = ratio * advantages_t
            surr2 = torch.clamp(ratio, 1 - self.clip_epsilon, 1 + self.clip_epsilon) * advantages_t
            
            # 熵奖励（鼓励探索）
            entropy = Categorical(action_probs).entropy().mean()
            
            # 策略损失 = -min(surr1, surr2) - 熵奖励
            policy_loss = -torch.min(surr1, surr2).mean() - self.entropy_coef * entropy
            
            self.policy_optimizer.zero_grad()
            policy_loss.backward()
            nn.utils.clip_grad_norm_(self.policy_net.parameters(), self.max_grad_norm)
            self.policy_optimizer.step()
            
            # === 更新价值网络 ===
            value_pred = self.value_net(states_t).squeeze(-1)
            value_loss = F.mse_loss(value_pred, returns_t)
            
            self.value_optimizer.zero_grad()
            value_loss.backward()
            nn.utils.clip_grad_norm_(self.value_net.parameters(), self.max_grad_norm)
            self.value_optimizer.step()
            
            total_policy_loss += policy_loss.item()
            total_value_loss += value_loss.item()
            total_entropy += entropy.item()
        
        # 统计信息
        stats = {
            'policy_loss': total_policy_loss / epochs,
            'value_loss': total_value_loss / epochs,
            'entropy': total_entropy / epochs,
            'avg_reward': rewards.mean(),
            'avg_advantage': advantages.mean()
        }
        
        self.training_stats['policy_loss'].append(stats['policy_loss'])
        self.training_stats['value_loss'].append(stats['value_loss'])
        self.training_stats['entropy'].append(stats['entropy'])
        
        return stats
    
    def save(self, path: str):
        """保存模型"""
        torch.save({
            'policy_net': self.policy_net.state_dict(),
            'value_net': self.value_net.state_dict(),
            'policy_optimizer': self.policy_optimizer.state_dict(),
            'value_optimizer': self.value_optimizer.state_dict(),
            'training_stats': self.training_stats
        }, path)
        print(f"Model saved to {path}")
    
    def load(self, path: str):
        """加载模型"""
        checkpoint = torch.load(path, map_location=self.device)
        self.policy_net.load_state_dict(checkpoint['policy_net'])
        self.value_net.load_state_dict(checkpoint['value_net'])
        self.policy_optimizer.load_state_dict(checkpoint['policy_optimizer'])
        self.value_optimizer.load_state_dict(checkpoint['value_optimizer'])
        self.training_stats = checkpoint.get('training_stats', self.training_stats)
        print(f"Model loaded from {path}")


class EpsilonGreedyExplorer:
    """
    Epsilon-greedy探索策略（可选）
    """
    
    def __init__(self, epsilon_start: float = 1.0, epsilon_end: float = 0.05, 
                 epsilon_decay: int = 1000):
        self.epsilon_start = epsilon_start
        self.epsilon_end = epsilon_end
        self.epsilon_decay = epsilon_decay
        self.steps = 0
    
    def get_epsilon(self) -> float:
        """获取当前epsilon值"""
        epsilon = self.epsilon_end + (self.epsilon_start - self.epsilon_end) * \
                  np.exp(-self.steps / self.epsilon_decay)
        self.steps += 1
        return epsilon
    
    def should_explore(self) -> bool:
        """判断是否探索"""
        return random.random() < self.get_epsilon()


if __name__ == "__main__":
    # 测试代码
    print("=== 测试RL Agent ===")
    
    # 创建智能体
    agent = PPOAgent(state_dim=26, action_dim=16)
    print(f"✓ PPO Agent created on device: {agent.device}")
    print(f"  Policy network parameters: {sum(p.numel() for p in agent.policy_net.parameters()):,}")
    print(f"  Value network parameters: {sum(p.numel() for p in agent.value_net.parameters()):,}")
    
    # 测试动作选择
    test_state = np.random.randn(26)
    valid_actions = [0, 1, 2, 5, 10]
    
    action, log_prob = agent.select_action(test_state, valid_actions, explore=True)
    print(f"\n✓ Action selection test:")
    print(f"  Selected action: {action} (from {valid_actions})")
    print(f"  Log probability: {log_prob:.4f}")
    
    # 测试经验存储和更新
    for i in range(100):
        state = np.random.randn(26)
        action = random.choice(range(16))
        reward = random.uniform(-1, 1)
        next_state = np.random.randn(26)
        done = random.random() < 0.1
        log_prob = random.uniform(-2, 0)
        
        agent.store_transition(state, action, reward, next_state, done, log_prob)
    
    print(f"\n✓ Stored {len(agent.buffer)} transitions")
    
    # 测试训练更新
    stats = agent.update(batch_size=32, epochs=2)
    print(f"\n✓ Training update test:")
    for key, value in stats.items():
        print(f"  {key}: {value:.4f}")
    
    # 测试保存/加载
    import tempfile
    import os
    
    with tempfile.TemporaryDirectory() as tmpdir:
        save_path = os.path.join(tmpdir, "test_model.pth")
        agent.save(save_path)
        
        new_agent = PPOAgent(state_dim=26, action_dim=16)
        new_agent.load(save_path)
        print(f"\n✓ Model save/load test passed")
    
    print("\n=== 所有测试通过！ ===")
