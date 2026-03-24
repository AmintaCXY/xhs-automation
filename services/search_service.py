"""
搜索服务模块
实现搜索和筛选逻辑
"""
import json
import os
from typing import List, Dict, Optional
from datetime import datetime


class SearchService:
    """搜索服务"""
    
    RESULTS_FILE = "search_results.json"
    
    def __init__(self, config: dict = None):
        """
        初始化搜索服务
        
        Args:
            config: 配置参数
        """
        self.config = config or {}
        self.data_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.results_path = os.path.join(self.data_dir, self.RESULTS_FILE)
        self.results: List[Dict] = []
    
    def get_keywords(self) -> List[str]:
        """
        获取搜索关键词列表
        
        Returns:
            关键词列表
        """
        return self.config.get("keywords", [])
    
    def get_filter_config(self) -> dict:
        """
        获取筛选配置
        
        Returns:
            筛选配置字典
        """
        return self.config.get("filter", {
            "min_likes": 0,
            "max_likes": 999999
        })
    
    def filter_notes(self, notes: List[Dict]) -> List[Dict]:
        """
        根据配置筛选笔记
        
        Args:
            notes: 笔记列表
            
        Returns:
            筛选后的笔记列表
        """
        filter_config = self.get_filter_config()
        min_likes = filter_config.get("min_likes", 0)
        max_likes = filter_config.get("max_likes", 999999)
        
        filtered = []
        for note in notes:
            likes = note.get("likes", 0)
            
            # 检查点赞数是否在范围内
            if min_likes <= likes <= max_likes:
                filtered.append(note)
        
        return filtered
    
    def add_results(self, keyword: str, notes: List[Dict]):
        """
        添加搜索结果
        
        Args:
            keyword: 搜索关键词
            notes: 笔记列表
        """
        for note in notes:
            # 检查是否已存在
            existing_ids = [r.get("id") for r in self.results]
            if note.get("id") not in existing_ids:
                note["keyword"] = keyword
                note["search_time"] = datetime.now().isoformat()
                self.results.append(note)
        
        self._save_results()
    
    def get_results(self, keyword: str = None, filtered: bool = True) -> List[Dict]:
        """
        获取搜索结果
        
        Args:
            keyword: 筛选特定关键词的结果（可选）
            filtered: 是否应用筛选条件
            
        Returns:
            搜索结果列表
        """
        self._load_results()
        
        results = self.results
        
        # 按关键词筛选
        if keyword:
            results = [r for r in results if r.get("keyword") == keyword]
        
        # 应用筛选条件
        if filtered:
            results = self.filter_notes(results)
        
        return results
    
    def clear_results(self):
        """清除所有搜索结果"""
        self.results = []
        if os.path.exists(self.results_path):
            os.remove(self.results_path)
    
    def _save_results(self):
        """保存搜索结果到文件"""
        with open(self.results_path, 'w', encoding='utf-8') as f:
            json.dump(self.results, f, ensure_ascii=False, indent=2)
    
    def _load_results(self):
        """从文件加载搜索结果"""
        if os.path.exists(self.results_path):
            try:
                with open(self.results_path, 'r', encoding='utf-8') as f:
                    self.results = json.load(f)
            except Exception:
                self.results = []
        else:
            self.results = []
    
    def get_unprocessed_notes(self) -> List[Dict]:
        """
        获取未处理的笔记
        
        Returns:
            未处理的笔记列表
        """
        self._load_results()
        return [r for r in self.results if not r.get("processed", False)]
    
    def mark_as_processed(self, note_id: str, actions: dict = None):
        """
        标记笔记为已处理
        
        Args:
            note_id: 笔记 ID
            actions: 执行的操作
        """
        self._load_results()
        
        for note in self.results:
            if note.get("id") == note_id:
                note["processed"] = True
                note["processed_time"] = datetime.now().isoformat()
                if actions:
                    note["actions"] = actions
                break
        
        self._save_results()
    
    def update_note_summary(self, note_id: str, summary: str):
        """
        更新笔记的总结
        
        Args:
            note_id: 笔记 ID
            summary: AI 生成的总结
        """
        self._load_results()
        
        for note in self.results:
            if note.get("id") == note_id:
                note["summary"] = summary
                note["summary_time"] = datetime.now().isoformat()
                break
        
        self._save_results()
    
    def update_note_interaction(self, note_id: str, interaction: dict):
        """
        更新笔记的互动状态
        
        Args:
            note_id: 笔记 ID
            interaction: 互动状态 {liked: bool, collected: bool, commented: bool}
        """
        self._load_results()
        
        for note in self.results:
            if note.get("id") == note_id:
                if "interaction" not in note:
                    note["interaction"] = {}
                # 只更新为 True，不会从 True 变回 False
                for key, value in interaction.items():
                    if value:
                        note["interaction"][key] = True
                note["interaction_time"] = datetime.now().isoformat()
                break
        
        self._save_results()
    
    def get_statistics(self) -> dict:
        """
        获取搜索统计信息
        
        Returns:
            统计信息字典
        """
        self._load_results()
        
        total = len(self.results)
        processed = len([r for r in self.results if r.get("processed", False)])
        
        # 按关键词统计
        keyword_stats = {}
        for note in self.results:
            keyword = note.get("keyword", "unknown")
            if keyword not in keyword_stats:
                keyword_stats[keyword] = {"total": 0, "processed": 0}
            keyword_stats[keyword]["total"] += 1
            if note.get("processed", False):
                keyword_stats[keyword]["processed"] += 1
        
        return {
            "total": total,
            "processed": processed,
            "unprocessed": total - processed,
            "by_keyword": keyword_stats
        }
