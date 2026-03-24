"""
登录认证管理模块
用于管理小红书的登录状态和 Cookie 持久化
使用 Playwright 的 storage_state 功能实现可靠的登录状态保存
支持从 Chrome 浏览器提取已有的登录态
"""
import json
import os
from datetime import datetime
from typing import Optional, List, Dict
from playwright.async_api import Browser, BrowserContext, Page

from .cookie_extractor import ChromeCookieExtractor


class AuthManager:
    """登录认证管理器"""
    
    STORAGE_STATE_FILE = "xhs_storage_state.json"
    STATE_FILE = "xhs_state.json"
    
    def __init__(self, data_dir: str = None):
        """
        初始化认证管理器
        
        Args:
            data_dir: 数据存储目录
        """
        self.data_dir = data_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.storage_state_path = os.path.join(self.data_dir, self.STORAGE_STATE_FILE)
        self.state_path = os.path.join(self.data_dir, self.STATE_FILE)
        self._is_logged_in = False
    
    def get_storage_state_path(self) -> Optional[str]:
        """
        获取存储状态文件路径（如果存在）
        如果不存在，尝试从 Chrome 提取 Cookies
        
        Returns:
            存储状态文件路径，如果不存在则返回 None
        """
        if os.path.exists(self.storage_state_path):
            return self.storage_state_path
        
        # 尝试从 Chrome 提取 Cookies
        print("未找到登录状态文件，尝试从 Chrome 提取 Cookies...")
        result = self.extract_cookies_from_chrome()
        if result:
            return self.storage_state_path
        
        return None
    
    def extract_cookies_from_chrome(self) -> bool:
        """
        从 Chrome 浏览器提取小红书的 Cookies
        
        Returns:
            是否成功提取
        """
        try:
            extractor = ChromeCookieExtractor()
            result = extractor.extract_and_save(
                domain=".xiaohongshu.com",
                output_path=self.storage_state_path
            )
            
            if result:
                # 更新状态文件
                state = {
                    "last_login": datetime.now().isoformat(),
                    "is_valid": True,
                    "storage_state_file": self.storage_state_path,
                    "source": "chrome_extract"
                }
                with open(self.state_path, 'w', encoding='utf-8') as f:
                    json.dump(state, f, ensure_ascii=False, indent=2)
                
                self._is_logged_in = True
                print("成功从 Chrome 提取登录态")
                return True
            
        except Exception as e:
            print(f"从 Chrome 提取 Cookies 失败: {e}")
        
        return False
    
    async def save_storage_state(self, context: BrowserContext):
        """
        保存完整的浏览器存储状态（包括 Cookie、localStorage 等）
        
        Args:
            context: 浏览器上下文
        """
        # 使用 Playwright 的 storage_state 保存完整状态
        await context.storage_state(path=self.storage_state_path)
        
        # 更新状态文件
        state = {
            "last_login": datetime.now().isoformat(),
            "is_valid": True,
            "storage_state_file": self.storage_state_path
        }
        with open(self.state_path, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        
        self._is_logged_in = True
        print(f"登录状态已保存到: {self.storage_state_path}")
    
    def update_login_state(self, is_logged_in: bool):
        """
        更新登录状态
        
        Args:
            is_logged_in: 是否已登录
        """
        self._is_logged_in = is_logged_in
        
        state = {
            "last_login": datetime.now().isoformat(),
            "is_valid": is_logged_in,
            "storage_state_file": self.storage_state_path if is_logged_in else None
        }
        
        with open(self.state_path, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    
    async def save_cookies(self, context: BrowserContext):
        """
        保存 Cookie 到本地文件（兼容旧接口，实际调用 save_storage_state）
        
        Args:
            context: 浏览器上下文
        """
        await self.save_storage_state(context)
    
    async def load_cookies(self, context: BrowserContext) -> bool:
        """
        从本地文件加载 Cookie（兼容旧接口）
        注意：使用 storage_state 时，Cookie 在创建 context 时就已加载
        
        Args:
            context: 浏览器上下文
            
        Returns:
            是否成功加载
        """
        if os.path.exists(self.storage_state_path):
            self._is_logged_in = True
            return True
        return False
    
    def has_saved_cookies(self) -> bool:
        """
        检查是否有保存的登录状态
        
        Returns:
            是否存在登录状态文件
        """
        return os.path.exists(self.storage_state_path)
    
    def get_login_state(self) -> dict:
        """
        获取登录状态信息
        
        Returns:
            登录状态字典
        """
        if not os.path.exists(self.state_path):
            return {
                "is_logged_in": False,
                "last_login": None,
                "message": "未登录"
            }
        
        try:
            with open(self.state_path, 'r', encoding='utf-8') as f:
                state = json.load(f)
            
            return {
                "is_logged_in": state.get("is_valid", False),
                "last_login": state.get("last_login"),
                "cookie_count": state.get("cookie_count", 0),
                "message": "已登录" if state.get("is_valid") else "登录已过期"
            }
        except Exception:
            return {
                "is_logged_in": False,
                "last_login": None,
                "message": "状态读取失败"
            }
    
    async def check_login_status(self, page: Page) -> bool:
        """
        检查当前页面的登录状态
        
        Args:
            page: Playwright 页面对象
            
        Returns:
            是否已登录
        """
        try:
            # 访问小红书首页
            await page.goto("https://www.xiaohongshu.com", wait_until="domcontentloaded", timeout=30000)
            
            # 等待页面加载
            import asyncio
            await asyncio.sleep(3)
            
            # 检查是否存在登录按钮或用户头像
            user_avatar = await page.query_selector('.user-avatar, .side-bar-user-avatar, [class*="avatar"]')
            if user_avatar:
                self._is_logged_in = True
                return True
            
            # 检查是否有登录弹窗
            login_modal = await page.query_selector('.login-modal, [class*="login"]')
            if login_modal:
                self._is_logged_in = False
                return False
            
            self._is_logged_in = True
            return True
            
        except Exception as e:
            print(f"检查登录状态失败: {str(e)}")
            return False
    
    async def wait_for_login(self, page: Page, timeout: int = 300) -> bool:
        """
        等待用户完成登录
        
        Args:
            page: Playwright 页面对象
            timeout: 超时时间（秒）
            
        Returns:
            是否登录成功
        """
        import asyncio
        
        print("请在浏览器中完成登录...")
        print(f"等待登录，超时时间: {timeout} 秒")
        
        start_time = asyncio.get_event_loop().time()
        
        while True:
            elapsed = asyncio.get_event_loop().time() - start_time
            if elapsed > timeout:
                print("登录超时")
                return False
            
            try:
                user_element = await page.query_selector('.user-avatar, .side-bar-user-avatar, [class*="user-info"]')
                if user_element:
                    print("检测到登录成功！")
                    self._is_logged_in = True
                    return True
                
                current_url = page.url
                if "/user/profile" in current_url or "explore" in current_url:
                    await asyncio.sleep(2)
                    user_element = await page.query_selector('.user-avatar, .side-bar-user-avatar')
                    if user_element:
                        print("检测到登录成功！")
                        self._is_logged_in = True
                        return True
                
            except Exception:
                pass
            
            await asyncio.sleep(2)
    
    def clear_cookies(self):
        """清除保存的登录状态"""
        if os.path.exists(self.storage_state_path):
            os.remove(self.storage_state_path)
            print(f"已删除登录状态文件: {self.storage_state_path}")
        
        if os.path.exists(self.state_path):
            os.remove(self.state_path)
            print(f"已删除状态文件: {self.state_path}")
        
        self._is_logged_in = False
    
    def mark_invalid(self):
        """标记登录状态为无效"""
        if os.path.exists(self.state_path):
            try:
                with open(self.state_path, 'r', encoding='utf-8') as f:
                    state = json.load(f)
                
                state["is_valid"] = False
                
                with open(self.state_path, 'w', encoding='utf-8') as f:
                    json.dump(state, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        
        self._is_logged_in = False
    
    @property
    def is_logged_in(self) -> bool:
        """获取当前登录状态"""
        return self._is_logged_in
