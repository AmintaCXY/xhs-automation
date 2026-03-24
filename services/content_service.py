"""
内容处理服务模块
调用 GLM 进行内容总结
"""
import json
import os
from typing import List, Dict, Optional

from .glm_service import GLMService, load_glm_service


class ContentService:
    """内容处理服务"""
    
    SUMMARIES_FILE = "note_summaries.json"
    
    def __init__(self, config: dict = None):
        """
        初始化内容服务
        
        Args:
            config: 配置参数
        """
        self.config = config or {}
        self.data_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.summaries_path = os.path.join(self.data_dir, self.SUMMARIES_FILE)
        self.summaries: Dict[str, dict] = {}
        self._load_summaries()
        
        # 初始化 GLM 服务
        api_key = self.config.get("glm_api_key", "")
        self.glm_service = GLMService(api_key) if api_key else None
    
    def set_api_key(self, api_key: str):
        """
        设置 GLM API Key
        
        Args:
            api_key: API Key
        """
        self.glm_service = GLMService(api_key)
    
    def is_available(self) -> bool:
        """
        检查服务是否可用
        
        Returns:
            是否可用
        """
        return self.glm_service is not None
    
    def summarize_note(self, note: dict) -> str:
        """
        总结笔记内容
        
        Args:
            note: 笔记信息
            
        Returns:
            总结内容
        """
        note_id = note.get("id")
        
        # 检查是否已有缓存
        if note_id in self.summaries:
            return self.summaries[note_id].get("summary", "")
        
        if not self.glm_service:
            return "GLM 服务未配置，请先设置 API Key"
        
        # 构建内容
        content = f"标题：{note.get('title', '')}\n\n内容：{note.get('content', '')}"
        
        # 调用 GLM 总结
        summary = self.glm_service.summarize(content)
        
        # 缓存结果
        self.summaries[note_id] = {
            "note_id": note_id,
            "title": note.get("title", ""),
            "summary": summary
        }
        self._save_summaries()
        
        return summary
    
    def batch_summarize(self, notes: List[dict]) -> List[dict]:
        """
        批量总结笔记
        
        Args:
            notes: 笔记列表
            
        Returns:
            带总结的笔记列表
        """
        results = []
        for note in notes:
            summary = self.summarize_note(note)
            note_with_summary = note.copy()
            note_with_summary["summary"] = summary
            results.append(note_with_summary)
        
        return results
    
    def generate_comment(self, note: dict) -> str:
        """
        为笔记生成评论
        
        Args:
            note: 笔记信息
            
        Returns:
            生成的评论
        """
        if not self.glm_service:
            return ""
        
        # 构建内容
        content = f"标题：{note.get('title', '')}\n\n内容：{note.get('content', '')}"
        
        # 获取自定义提示词
        prompt = self.config.get("comment_prompt")
        
        # 调用 GLM 生成评论
        comment = self.glm_service.generate_comment(content, prompt)
        
        return comment
    
    def analyze_note(self, note: dict) -> dict:
        """
        分析笔记质量
        
        Args:
            note: 笔记信息
            
        Returns:
            分析结果
        """
        if not self.glm_service:
            return {
                "score": 5,
                "is_valuable": True,
                "reason": "GLM 服务未配置",
                "suggested_action": "like"
            }
        
        # 构建内容
        content = f"标题：{note.get('title', '')}\n\n内容：{note.get('content', '')}"
        
        # 调用 GLM 分析
        analysis = self.glm_service.analyze_content_quality(content)
        
        return analysis
    
    def get_summary(self, note_id: str) -> Optional[str]:
        """
        获取已缓存的总结
        
        Args:
            note_id: 笔记 ID
            
        Returns:
            总结内容
        """
        if note_id in self.summaries:
            return self.summaries[note_id].get("summary")
        return None
    
    def clear_summaries(self):
        """清除所有缓存的总结"""
        self.summaries = {}
        if os.path.exists(self.summaries_path):
            os.remove(self.summaries_path)
    
    def _save_summaries(self):
        """保存总结到文件"""
        with open(self.summaries_path, 'w', encoding='utf-8') as f:
            json.dump(self.summaries, f, ensure_ascii=False, indent=2)
    
    def _load_summaries(self):
        """从文件加载总结"""
        if os.path.exists(self.summaries_path):
            try:
                with open(self.summaries_path, 'r', encoding='utf-8') as f:
                    self.summaries = json.load(f)
            except Exception:
                self.summaries = {}
        else:
            self.summaries = {}
