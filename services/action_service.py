"""
互动服务模块
实现自动点赞、收藏、评论等互动逻辑
"""
import json
import os
import asyncio
from typing import List, Dict, Optional
from datetime import datetime, date

from .content_service import ContentService


class ActionService:
    """互动服务"""
    
    ACTION_LOG_FILE = "action_log.json"
    
    def __init__(self, config: dict = None):
        """
        初始化互动服务
        
        Args:
            config: 配置参数
        """
        self.config = config or {}
        self.data_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.log_path = os.path.join(self.data_dir, self.ACTION_LOG_FILE)
        self.action_log: List[dict] = []
        self._load_log()
        
        # 内容服务（用于生成评论）
        self.content_service = ContentService(config)
    
    def get_auto_action_config(self) -> dict:
        """
        获取自动操作配置
        
        Returns:
            自动操作配置
        """
        return self.config.get("auto_actions", {
            "like": True,
            "collect": True,
            "comment": True
        })
    
    def should_like(self) -> bool:
        """是否应该点赞"""
        return self.get_auto_action_config().get("like", True)
    
    def should_collect(self) -> bool:
        """是否应该收藏"""
        return self.get_auto_action_config().get("collect", True)
    
    def should_comment(self) -> bool:
        """是否应该评论"""
        return self.get_auto_action_config().get("comment", True)
    
    def generate_comment_for_note(self, note: dict) -> str:
        """
        为笔记生成评论
        
        Args:
            note: 笔记信息
            
        Returns:
            生成的评论
        """
        return self.content_service.generate_comment(note)
    
    def log_action(self, note_id: str, action_type: str, success: bool, details: dict = None):
        """
        记录操作日志
        
        Args:
            note_id: 笔记 ID
            action_type: 操作类型
            success: 是否成功
            details: 详细信息
        """
        log_entry = {
            "note_id": note_id,
            "action_type": action_type,
            "success": success,
            "timestamp": datetime.now().isoformat(),
            "details": details or {}
        }
        
        self.action_log.append(log_entry)
        self._save_log()
    
    def get_action_log(self, note_id: str = None, action_type: str = None, date_str: str = None) -> List[dict]:
        """
        获取操作日志
        
        Args:
            note_id: 筛选特定笔记
            action_type: 筛选特定操作类型
            date_str: 筛选特定日期
            
        Returns:
            操作日志列表
        """
        self._load_log()
        
        logs = self.action_log
        
        if note_id:
            logs = [l for l in logs if l.get("note_id") == note_id]
        
        if action_type:
            logs = [l for l in logs if l.get("action_type") == action_type]
        
        if date_str:
            logs = [l for l in logs if l.get("timestamp", "").startswith(date_str)]
        
        return logs
    
    def get_today_stats(self) -> dict:
        """
        获取今日操作统计
        
        Returns:
            统计信息
        """
        today = date.today().isoformat()
        today_logs = self.get_action_log(date_str=today)
        
        stats = {
            "date": today,
            "total_actions": len(today_logs),
            "successful_actions": len([l for l in today_logs if l.get("success")]),
            "by_type": {}
        }
        
        for log in today_logs:
            action_type = log.get("action_type", "unknown")
            if action_type not in stats["by_type"]:
                stats["by_type"][action_type] = {"total": 0, "success": 0}
            stats["by_type"][action_type]["total"] += 1
            if log.get("success"):
                stats["by_type"][action_type]["success"] += 1
        
        return stats
    
    def has_interacted(self, note_id: str, action_type: str = None) -> bool:
        """
        检查是否已与笔记互动
        
        Args:
            note_id: 笔记 ID
            action_type: 操作类型（可选）
            
        Returns:
            是否已互动
        """
        logs = self.get_action_log(note_id=note_id, action_type=action_type)
        return len([l for l in logs if l.get("success")]) > 0
    
    def get_pending_notes(self, notes: List[dict]) -> List[dict]:
        """
        获取待处理的笔记（未互动过的）
        
        Args:
            notes: 笔记列表
            
        Returns:
            待处理的笔记列表
        """
        pending = []
        for note in notes:
            note_id = note.get("id")
            if not self.has_interacted(note_id):
                pending.append(note)
        
        return pending
    
    def clear_log(self):
        """清除操作日志"""
        self.action_log = []
        if os.path.exists(self.log_path):
            os.remove(self.log_path)
    
    def _save_log(self):
        """保存日志到文件"""
        with open(self.log_path, 'w', encoding='utf-8') as f:
            json.dump(self.action_log, f, ensure_ascii=False, indent=2)
    
    def _load_log(self):
        """从文件加载日志"""
        if os.path.exists(self.log_path):
            try:
                with open(self.log_path, 'r', encoding='utf-8') as f:
                    self.action_log = json.load(f)
            except Exception:
                self.action_log = []
        else:
            self.action_log = []
    
    def get_action_summary(self) -> dict:
        """
        获取操作汇总
        
        Returns:
            汇总信息
        """
        self._load_log()
        
        total = len(self.action_log)
        success = len([l for l in self.action_log if l.get("success")])
        
        # 按类型统计
        by_type = {}
        for log in self.action_log:
            action_type = log.get("action_type", "unknown")
            if action_type not in by_type:
                by_type[action_type] = {"total": 0, "success": 0}
            by_type[action_type]["total"] += 1
            if log.get("success"):
                by_type[action_type]["success"] += 1
        
        # 按日期统计
        by_date = {}
        for log in self.action_log:
            date_str = log.get("timestamp", "")[:10]
            if date_str not in by_date:
                by_date[date_str] = 0
            by_date[date_str] += 1
        
        return {
            "total": total,
            "success": success,
            "failure": total - success,
            "success_rate": f"{(success / total * 100):.1f}%" if total > 0 else "0%",
            "by_type": by_type,
            "by_date": by_date
        }
