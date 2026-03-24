"""
智谱 GLM API 服务模块
用于内容总结和评论生成
"""
from zhipuai import ZhipuAI
from typing import Optional
import json
import os


class GLMService:
    """智谱 GLM API 服务"""
    
    def __init__(self, api_key: str):
        """
        初始化 GLM 服务
        
        Args:
            api_key: 智谱 API Key
        """
        self.client = ZhipuAI(api_key=api_key)
        self.model = "glm-4-flash"
    
    def summarize(self, content: str) -> str:
        """
        总结笔记内容
        
        Args:
            content: 笔记原文内容
            
        Returns:
            总结后的内容（100字以内）
        """
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个内容总结助手，请用简洁的语言总结以下小红书笔记的核心内容，100字以内。直接输出总结内容，不要有任何前缀。"
                    },
                    {
                        "role": "user",
                        "content": content
                    }
                ],
                temperature=0.7,
                max_tokens=200
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            return f"总结失败: {str(e)}"
    
    def generate_comment(self, content: str, prompt: Optional[str] = None) -> str:
        """
        生成个性化评论
        
        Args:
            content: 笔记内容
            prompt: 自定义提示词（可选）
            
        Returns:
            生成的评论内容
        """
        default_prompt = """你是一个小红书用户，请根据以下笔记内容生成一条友好、真诚、有价值的评论。
要求：
1. 评论长度 30-50 字
2. 像真实用户一样表达，自然不做作
3. 可以适当使用 1-2 个 emoji
4. 评论风格可以是：提问、赞美、分享经验、表达共鸣等
5. 避免敏感词汇和广告性质内容
6. 直接输出评论内容，不要有任何前缀或解释"""
        
        system_prompt = prompt if prompt else default_prompt
        
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": system_prompt
                    },
                    {
                        "role": "user",
                        "content": f"笔记内容：\n{content}"
                    }
                ],
                temperature=0.9,
                max_tokens=100
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            return f"评论生成失败: {str(e)}"
    
    def batch_summarize(self, contents: list) -> list:
        """
        批量总结多篇笔记
        
        Args:
            contents: 笔记内容列表
            
        Returns:
            总结结果列表
        """
        results = []
        for content in contents:
            summary = self.summarize(content)
            results.append(summary)
        return results
    
    def analyze_content_quality(self, content: str) -> dict:
        """
        分析内容质量，判断是否值得互动
        
        Args:
            content: 笔记内容
            
        Returns:
            分析结果字典，包含评分和建议
        """
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": """分析以下小红书笔记的内容质量，返回 JSON 格式：
{
    "score": 1-10 的评分,
    "is_valuable": true/false 是否值得互动,
    "reason": "简短的理由",
    "suggested_action": "like/collect/comment/skip"
}
只返回 JSON，不要有其他内容。"""
                    },
                    {
                        "role": "user",
                        "content": content
                    }
                ],
                temperature=0.3,
                max_tokens=200
            )
            result_text = response.choices[0].message.content.strip()
            # 尝试解析 JSON
            if result_text.startswith("```"):
                result_text = result_text.split("```")[1]
                if result_text.startswith("json"):
                    result_text = result_text[4:]
            return json.loads(result_text)
        except Exception as e:
            return {
                "score": 5,
                "is_valuable": True,
                "reason": f"分析失败: {str(e)}",
                "suggested_action": "like"
            }


def load_glm_service(config_path: str = "config.json") -> Optional[GLMService]:
    """
    从配置文件加载 GLM 服务
    
    Args:
        config_path: 配置文件路径
        
    Returns:
        GLMService 实例，如果 API Key 未配置则返回 None
    """
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        
        api_key = config.get('glm_api_key', '')
        if not api_key:
            return None
        
        return GLMService(api_key)
    except Exception as e:
        print(f"加载 GLM 服务失败: {str(e)}")
        return None
