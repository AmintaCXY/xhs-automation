"""
小红书浏览器自动化客户端
实现搜索、获取笔记、点赞、收藏、评论等核心功能
"""
import asyncio
import json
import os
import re
from typing import List, Dict, Optional, Any
from datetime import datetime, date
from playwright.async_api import async_playwright, Browser, BrowserContext, Page

from .auth import AuthManager
from .human_behavior import HumanBehavior


class XHSClient:
    """小红书浏览器自动化客户端"""
    
    BASE_URL = "https://www.xiaohongshu.com"
    SEARCH_URL = "https://www.xiaohongshu.com/search_result"
    STATS_FILE = "daily_stats.json"
    
    def __init__(self, config: dict = None, headless: bool = False):
        """
        初始化小红书客户端
        
        Args:
            config: 配置参数
            headless: 是否无头模式
        """
        self.config = config or {}
        self.headless = headless
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.auth_manager = AuthManager()
        self.human_behavior = HumanBehavior(self.config.get("human_behavior", {}))
        
        # 每日操作统计
        self.daily_stats = self._load_daily_stats()
    
    def _get_stats_path(self) -> str:
        """获取统计文件路径"""
        data_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(data_dir, self.STATS_FILE)
    
    def _load_daily_stats(self) -> dict:
        """加载每日统计数据"""
        stats_path = self._get_stats_path()
        today = date.today().isoformat()
        
        if os.path.exists(stats_path):
            try:
                with open(stats_path, 'r', encoding='utf-8') as f:
                    stats = json.load(f)
                
                # 如果是新的一天，重置统计
                if stats.get("date") != today:
                    stats = self._create_empty_stats(today)
                
                return stats
            except Exception:
                pass
        
        return self._create_empty_stats(today)
    
    def _create_empty_stats(self, date_str: str) -> dict:
        """创建空的统计数据"""
        return {
            "date": date_str,
            "likes": 0,
            "collects": 0,
            "comments": 0,
            "searches": 0,
            "notes_viewed": 0
        }
    
    def _save_daily_stats(self):
        """保存每日统计数据"""
        stats_path = self._get_stats_path()
        with open(stats_path, 'w', encoding='utf-8') as f:
            json.dump(self.daily_stats, f, ensure_ascii=False, indent=2)
    
    def get_daily_stats(self) -> dict:
        """获取今日统计数据"""
        # 确保是今天的数据
        today = date.today().isoformat()
        if self.daily_stats.get("date") != today:
            self.daily_stats = self._create_empty_stats(today)
        return self.daily_stats.copy()
    
    def can_perform_action(self, action_type: str) -> bool:
        """
        检查是否可以执行操作（未超过每日限制）
        
        Args:
            action_type: 操作类型 (like/collect/comment)
            
        Returns:
            是否可以执行
        """
        limits = self.config.get("human_behavior", {})
        
        limit_map = {
            "like": ("likes", limits.get("daily_like_limit", 30)),
            "collect": ("collects", limits.get("daily_collect_limit", 20)),
            "comment": ("comments", limits.get("daily_comment_limit", 10))
        }
        
        if action_type not in limit_map:
            return True
        
        stat_key, limit = limit_map[action_type]
        current = self.daily_stats.get(stat_key, 0)
        
        return current < limit
    
    def _increment_stat(self, stat_key: str):
        """增加统计计数"""
        today = date.today().isoformat()
        if self.daily_stats.get("date") != today:
            self.daily_stats = self._create_empty_stats(today)
        
        self.daily_stats[stat_key] = self.daily_stats.get(stat_key, 0) + 1
        self._save_daily_stats()
    
    async def start(self):
        """启动浏览器 - 支持多种模式"""
        self._playwright = await async_playwright().start()
        
        # 检查是否要连接到已运行的 Chrome（通过远程调试端口）
        cdp_url = self.config.get("chrome_cdp_url", "")
        if cdp_url:
            try:
                print(f"尝试连接到 Chrome 远程调试端口: {cdp_url}")
                self.browser = await self._playwright.chromium.connect_over_cdp(cdp_url)
                contexts = self.browser.contexts
                if contexts:
                    self.context = contexts[0]
                    pages = self.context.pages
                    if pages:
                        self.page = pages[0]
                    else:
                        self.page = await self.context.new_page()
                else:
                    self.context = await self.browser.new_context()
                    self.page = await self.context.new_page()
                print("成功连接到 Chrome")
                return
            except Exception as e:
                print(f"连接 Chrome 失败: {e}")
                print("回退到独立浏览器模式...")
        
        # 使用独立浏览器模式
        await self._start_standalone_browser()
        
        # 注入脚本以隐藏自动化特征
        await self.context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
            
            Object.defineProperty(navigator, 'plugins', {
                get: () => [1, 2, 3, 4, 5]
            });
            
            Object.defineProperty(navigator, 'languages', {
                get: () => ['zh-CN', 'zh', 'en']
            });
            
            window.chrome = {
                runtime: {}
            };
        """)
        
        self.page = await self.context.new_page()
    
    async def _start_standalone_browser(self):
        """启动独立浏览器 - 优先使用 Chrome 用户数据目录"""
        print("使用独立浏览器模式...")
        
        # 尝试使用 Chrome 用户数据目录（需要先关闭 Chrome）
        chrome_user_data_dir = self.config.get("chrome_user_data_dir", "")
        
        if not chrome_user_data_dir:
            # macOS 默认 Chrome 用户数据目录
            chrome_user_data_dir = os.path.expanduser("~/Library/Application Support/Google/Chrome")
        
        use_chrome_profile = self.config.get("use_chrome_profile", False)
        
        if use_chrome_profile and os.path.exists(chrome_user_data_dir):
            try:
                print(f"尝试使用 Chrome 用户数据目录: {chrome_user_data_dir}")
                # 使用 launch_persistent_context 来复用 Chrome 的登录状态
                self.context = await self._playwright.chromium.launch_persistent_context(
                    user_data_dir=chrome_user_data_dir,
                    headless=self.headless,
                    channel="chrome",  # 使用系统安装的 Chrome
                    args=[
                        '--disable-blink-features=AutomationControlled',
                        '--disable-infobars',
                        '--no-sandbox'
                    ],
                    viewport={'width': 1920, 'height': 1080},
                    locale='zh-CN',
                    timezone_id='Asia/Shanghai'
                )
                self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
                print("成功使用 Chrome 用户数据目录")
                return
            except Exception as e:
                print(f"使用 Chrome 用户数据目录失败: {e}")
                print("回退到独立浏览器模式...")
        
        # 使用系统安装的 Chrome 浏览器（而不是 Chromium/Chrome for Testing）
        # channel="chrome" 会使用系统安装的 Chrome
        self.browser = await self._playwright.chromium.launch(
            headless=self.headless,
            channel="chrome",  # 使用系统安装的 Chrome
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-infobars',
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-dev-shm-usage'
            ]
        )
        
        # 创建浏览器上下文
        context_options = {
            'viewport': {'width': 1920, 'height': 1080},
            'user_agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'locale': 'zh-CN',
            'timezone_id': 'Asia/Shanghai'
        }
        
        # 检查是否有保存的登录状态，使用 storage_state 参数加载
        storage_state_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "xhs_storage_state.json"
        )
        
        if os.path.exists(storage_state_path):
            context_options['storage_state'] = storage_state_path
            print(f"[XHS] 使用 storage_state 加载登录状态: {storage_state_path}")
        else:
            print(f"[XHS] 未找到 storage_state 文件: {storage_state_path}")
        
        self.context = await self.browser.new_context(**context_options)
        print(f"[XHS] 浏览器上下文已创建")
    
    async def _load_cookies_manually(self):
        """手动加载 Cookies 到浏览器上下文"""
        storage_state_path = self.auth_manager.get_storage_state_path()
        if not storage_state_path or not os.path.exists(storage_state_path):
            print("未找到 Cookie 文件，将需要手动登录")
            return
        
        try:
            with open(storage_state_path, 'r', encoding='utf-8') as f:
                storage_data = json.load(f)
            
            cookies = storage_data.get('cookies', [])
            if not cookies:
                print("Cookie 文件为空")
                return
            
            # 转换 Cookie 格式为 Playwright 需要的格式
            playwright_cookies = []
            for cookie in cookies:
                pc = {
                    'name': cookie.get('name', ''),
                    'value': cookie.get('value', ''),
                    'domain': cookie.get('domain', '.xiaohongshu.com'),
                    'path': cookie.get('path', '/'),
                }
                
                # 可选字段
                if cookie.get('secure'):
                    pc['secure'] = True
                if cookie.get('httpOnly'):
                    pc['httpOnly'] = True
                
                # sameSite 处理
                same_site = cookie.get('sameSite', 'Lax')
                if same_site in ['Strict', 'Lax', 'None']:
                    # sameSite=None 必须配合 secure=true
                    if same_site == 'None' and not pc.get('secure'):
                        same_site = 'Lax'
                    pc['sameSite'] = same_site
                
                # 只添加有效的 cookie
                if pc['name'] and pc['value']:
                    playwright_cookies.append(pc)
            
            if playwright_cookies:
                await self.context.add_cookies(playwright_cookies)
                print(f"成功加载 {len(playwright_cookies)} 个 Cookies")
            else:
                print("没有有效的 Cookies 可加载")
                
        except Exception as e:
            print(f"加载 Cookies 失败: {e}")
    
    async def stop(self):
        """停止浏览器"""
        try:
            if self.page:
                await self.page.close()
                self.page = None
            if self.context:
                await self.context.close()
                self.context = None
            if self.browser:
                await self.browser.close()
                self.browser = None
            if hasattr(self, '_playwright') and self._playwright:
                await self._playwright.stop()
                self._playwright = None
        except Exception as e:
            print(f"关闭浏览器时出错: {e}")
    
    async def login(self) -> bool:
        """
        执行登录流程（在新标签页中打开）
        
        Returns:
            是否登录成功
        """
        if not self.context:
            await self.start()
        
        # 在新标签页中打开登录页面
        login_page = await self.context.new_page()
        
        # 访问小红书首页 - 使用更宽松的等待策略
        await login_page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=60000)
        
        # 将新标签页置于前台
        await login_page.bring_to_front()
        
        # 等待页面加载
        await self.human_behavior.random_delay(2, 4)
        
        # 检查是否已登录
        is_logged_in = await self.auth_manager.check_login_status(login_page)
        
        if is_logged_in:
            print("已检测到登录状态")
            await self.auth_manager.save_cookies(self.context)
            return True
        
        # 等待用户手动登录
        print("请在浏览器中完成登录...")
        success = await self.auth_manager.wait_for_login(login_page, timeout=300)
        
        if success:
            await self.auth_manager.save_cookies(self.context)
            print("登录成功，Cookie 已保存")
        
        return success
    
    async def check_login(self, force_check: bool = False) -> bool:
        """
        检查登录状态
        
        Args:
            force_check: 是否强制通过访问页面检查（默认 False，优先使用本地状态）
        
        Returns:
            是否已登录
        """
        # 如果有保存的登录状态文件，且不强制检查，直接返回 True
        if not force_check and self.auth_manager.get_storage_state_path():
            return True
        
        if not self.page:
            await self.start()
        
        return await self.auth_manager.check_login_status(self.page)
    
    async def search(self, keyword: str, max_results: int = 20) -> List[Dict]:
        """
        搜索笔记 - 通过拦截网络请求获取搜索结果
        
        Args:
            keyword: 搜索关键词
            max_results: 最大结果数量
            
        Returns:
            笔记列表
        """
        if not self.page:
            await self.start()
        
        notes = []
        api_responses = []
        
        # 设置网络请求拦截器来捕获搜索 API 响应
        async def handle_response(response):
            try:
                url = response.url
                # 小红书搜索 API 的 URL 模式
                if 'api/sns/web/v1/search/notes' in url or 'search' in url and 'api' in url:
                    if response.status == 200:
                        try:
                            data = await response.json()
                            api_responses.append(data)
                            print(f"捕获到搜索 API 响应: {url[:100]}...")
                        except Exception:
                            pass
            except Exception:
                pass
        
        # 添加响应监听器
        self.page.on('response', handle_response)
        
        try:
            # 构建搜索 URL
            search_url = f"{self.SEARCH_URL}?keyword={keyword}&source=web_search_result_notes"
            
            print(f"正在搜索: {keyword}")
            try:
                await self.page.goto(search_url, wait_until="commit", timeout=60000)
            except Exception as e:
                print(f"页面加载出错，尝试继续: {e}")
                # 即使超时也继续，可能页面已经部分加载
            
            # 等待页面加载和 API 响应
            await self.human_behavior.random_delay(3, 5)
            
            # 滚动页面触发更多加载
            await self.page.evaluate("window.scrollBy(0, 300)")
            await self.human_behavior.random_delay(2, 3)
            
            # 增加搜索计数
            self._increment_stat("searches")
            
            # 从 API 响应中提取笔记
            for response_data in api_responses:
                extracted = self._extract_notes_from_api_response(response_data)
                for note in extracted:
                    if note.get("id") and note.get("id") not in [n.get("id") for n in notes]:
                        notes.append(note)
                        if len(notes) >= max_results:
                            break
            
            # 如果 API 拦截没有获取到数据，尝试从页面 DOM 提取
            if not notes:
                print("API 拦截未获取到数据，尝试从页面提取...")
                notes = await self._extract_notes_from_page(max_results)
            
            print(f"搜索完成，共获取 {len(notes)} 条笔记")
            
        finally:
            # 移除响应监听器
            self.page.remove_listener('response', handle_response)
        
        return notes[:max_results]
    
    def _extract_notes_from_api_response(self, data: dict) -> List[Dict]:
        """
        从 API 响应中提取笔记信息
        
        Args:
            data: API 响应数据
            
        Returns:
            笔记列表
        """
        notes = []
        
        try:
            # 尝试不同的数据结构
            items = None
            
            # 结构1: data.data.items
            if isinstance(data, dict):
                if 'data' in data and isinstance(data['data'], dict):
                    items = data['data'].get('items') or data['data'].get('notes')
                # 结构2: data.items
                elif 'items' in data:
                    items = data['items']
                # 结构3: data.notes
                elif 'notes' in data:
                    items = data['notes']
            
            if not items:
                return notes
            
            for item in items:
                try:
                    # 提取笔记信息
                    note_card = item.get('note_card') or item.get('noteCard') or item
                    
                    note_id = (
                        item.get('id') or 
                        item.get('note_id') or 
                        item.get('noteId') or
                        note_card.get('id') or
                        note_card.get('note_id')
                    )
                    
                    if not note_id:
                        continue
                    
                    # 提取标题
                    title = (
                        note_card.get('title') or 
                        note_card.get('display_title') or
                        item.get('title') or
                        ''
                    )
                    
                    # 提取作者
                    user = note_card.get('user') or item.get('user') or {}
                    author = user.get('nickname') or user.get('nick_name') or ''
                    
                    # 提取互动数据
                    interact_info = note_card.get('interact_info') or item.get('interact_info') or {}
                    likes = self._parse_count(str(interact_info.get('liked_count', 0)))
                    
                    # 提取封面
                    cover = ''
                    cover_info = note_card.get('cover') or item.get('cover') or {}
                    if isinstance(cover_info, dict):
                        cover = cover_info.get('url') or cover_info.get('url_default') or ''
                    elif isinstance(cover_info, str):
                        cover = cover_info
                    
                    notes.append({
                        "id": note_id,
                        "title": title.strip(),
                        "author": author.strip(),
                        "likes": likes,
                        "cover": cover,
                        "url": f"{self.BASE_URL}/explore/{note_id}"
                    })
                    
                except Exception as e:
                    print(f"解析单条笔记失败: {str(e)}")
                    continue
                    
        except Exception as e:
            print(f"解析 API 响应失败: {str(e)}")
        
        return notes
    
    async def _extract_notes_from_page(self, max_results: int = 20) -> List[Dict]:
        """
        从页面 DOM 中提取笔记信息
        
        Args:
            max_results: 最大结果数量
            
        Returns:
            笔记列表
        """
        notes = []
        scroll_count = 0
        max_scrolls = 5
        
        while len(notes) < max_results and scroll_count < max_scrolls:
            # 尝试多种选择器
            selectors = [
                'section.note-item',
                'div[class*="note-item"]', 
                'a[href*="/explore/"]',
                '.feeds-page section',
                '[class*="noteContainer"]'
            ]
            
            for selector in selectors:
                elements = await self.page.query_selector_all(selector)
                if elements:
                    print(f"使用选择器 '{selector}' 找到 {len(elements)} 个元素")
                    for element in elements:
                        if len(notes) >= max_results:
                            break
                        try:
                            note_data = await self._extract_note_from_element(element)
                            if note_data and note_data.get("id"):
                                if note_data["id"] not in [n.get("id") for n in notes]:
                                    notes.append(note_data)
                        except Exception:
                            continue
                    if notes:
                        break
            
            # 如果还是没有找到，尝试 JavaScript 提取
            if not notes:
                js_notes = await self._extract_notes_via_js()
                notes.extend(js_notes)
            
            if len(notes) < max_results:
                await self.human_behavior.scroll_naturally(self.page, "down", 500)
                await self.human_behavior.random_delay(1, 2)
                scroll_count += 1
        
        return notes
    
    async def _extract_notes_via_js(self) -> List[Dict]:
        """
        通过 JavaScript 提取笔记信息
        
        Returns:
            笔记列表
        """
        try:
            notes = await self.page.evaluate("""
                () => {
                    const notes = [];
                    
                    // 查找所有包含笔记链接的元素
                    const links = document.querySelectorAll('a[href*="/explore/"], a[href*="/search_result/"]');
                    
                    links.forEach(link => {
                        const href = link.getAttribute('href') || '';
                        
                        // 提取笔记 ID
                        let noteId = null;
                        const exploreMatch = href.match(/\\/explore\\/([a-zA-Z0-9]+)/);
                        const searchMatch = href.match(/\\/search_result\\/([a-zA-Z0-9]+)/);
                        
                        if (exploreMatch) {
                            noteId = exploreMatch[1];
                        } else if (searchMatch) {
                            noteId = searchMatch[1];
                        }
                        
                        if (!noteId) return;
                        
                        // 查找父容器
                        const container = link.closest('section') || link.closest('div[class*="note"]') || link.parentElement;
                        
                        // 提取标题
                        const titleEl = container?.querySelector('.title, [class*="title"], span[class*="title"]');
                        const title = titleEl?.innerText || '';
                        
                        // 提取作者
                        const authorEl = container?.querySelector('.author, [class*="author"], .name, [class*="name"]');
                        const author = authorEl?.innerText || '';
                        
                        // 提取点赞数
                        const likeEl = container?.querySelector('[class*="like"] span, .like-wrapper span, .count');
                        let likes = 0;
                        if (likeEl) {
                            const likeText = likeEl.innerText || '0';
                            if (likeText.includes('万') || likeText.includes('w')) {
                                likes = parseFloat(likeText) * 10000;
                            } else {
                                likes = parseInt(likeText.replace(/[^0-9]/g, '')) || 0;
                            }
                        }
                        
                        // 提取封面图
                        const imgEl = container?.querySelector('img');
                        const cover = imgEl?.src || imgEl?.getAttribute('data-src') || '';
                        
                        // 避免重复
                        if (!notes.find(n => n.id === noteId)) {
                            notes.push({
                                id: noteId,
                                title: title.trim(),
                                author: author.trim(),
                                likes: likes,
                                cover: cover,
                                url: 'https://www.xiaohongshu.com/explore/' + noteId
                            });
                        }
                    });
                    
                    return notes;
                }
            """)
            return notes or []
        except Exception as e:
            print(f"JS 提取笔记失败: {str(e)}")
            return []
    
    async def _extract_note_from_element(self, element) -> Optional[Dict]:
        """
        从元素中提取笔记信息
        
        Args:
            element: 笔记元素
            
        Returns:
            笔记信息字典
        """
        try:
            # 获取笔记链接
            link_element = await element.query_selector('a[href*="/explore/"], a[href*="/discovery/item/"]')
            if not link_element:
                link_element = await element.query_selector('a')
            
            href = await link_element.get_attribute('href') if link_element else None
            
            # 提取笔记 ID
            note_id = None
            if href:
                match = re.search(r'/explore/([a-zA-Z0-9]+)', href)
                if match:
                    note_id = match.group(1)
                else:
                    match = re.search(r'/discovery/item/([a-zA-Z0-9]+)', href)
                    if match:
                        note_id = match.group(1)
            
            # 获取标题
            title_element = await element.query_selector('.title, .note-title, [class*="title"]')
            title = await title_element.inner_text() if title_element else ""
            
            # 获取作者
            author_element = await element.query_selector('.author, .user-name, [class*="author"]')
            author = await author_element.inner_text() if author_element else ""
            
            # 获取点赞数
            like_element = await element.query_selector('.like-count, .like-wrapper span, [class*="like"] span')
            like_text = await like_element.inner_text() if like_element else "0"
            likes = self._parse_count(like_text)
            
            # 获取封面图
            img_element = await element.query_selector('img')
            cover = await img_element.get_attribute('src') if img_element else None
            
            return {
                "id": note_id,
                "title": title.strip(),
                "author": author.strip(),
                "likes": likes,
                "cover": cover,
                "url": f"{self.BASE_URL}/explore/{note_id}" if note_id else None
            }
        except Exception as e:
            return None
    
    def _parse_count(self, text: str) -> int:
        """
        解析数量文本（如 "1.2万" -> 12000）
        
        Args:
            text: 数量文本
            
        Returns:
            数值
        """
        text = text.strip()
        if not text:
            return 0
        
        try:
            if '万' in text:
                return int(float(text.replace('万', '')) * 10000)
            elif 'w' in text.lower():
                return int(float(text.lower().replace('w', '')) * 10000)
            else:
                return int(re.sub(r'[^\d]', '', text) or 0)
        except Exception:
            return 0
    
    async def get_note_detail(self, note_id: str) -> Optional[Dict]:
        """
        获取笔记详情
        
        Args:
            note_id: 笔记 ID
            
        Returns:
            笔记详情字典
        """
        if not self.page:
            await self.start()
        
        note_url = f"{self.BASE_URL}/explore/{note_id}"
        
        await self.page.goto(note_url, wait_until="networkidle", timeout=30000)
        
        # 等待页面加载
        await self.human_behavior.random_delay(2, 4)
        
        # 增加浏览计数
        self._increment_stat("notes_viewed")
        
        try:
            # 获取标题
            title_element = await self.page.query_selector('.title, h1, [class*="title"]')
            title = await title_element.inner_text() if title_element else ""
            
            # 获取内容
            content_element = await self.page.query_selector('.content, .desc, [class*="content"], [class*="desc"]')
            content = await content_element.inner_text() if content_element else ""
            
            # 获取作者
            author_element = await self.page.query_selector('.author-name, .user-name, [class*="author"]')
            author = await author_element.inner_text() if author_element else ""
            
            # 获取点赞数
            like_element = await self.page.query_selector('.like-count, [class*="like"] span')
            like_text = await like_element.inner_text() if like_element else "0"
            likes = self._parse_count(like_text)
            
            # 获取收藏数
            collect_element = await self.page.query_selector('.collect-count, [class*="collect"] span')
            collect_text = await collect_element.inner_text() if collect_element else "0"
            collects = self._parse_count(collect_text)
            
            # 获取评论数
            comment_element = await self.page.query_selector('.comment-count, [class*="comment"] span')
            comment_text = await comment_element.inner_text() if comment_element else "0"
            comments = self._parse_count(comment_text)
            
            return {
                "id": note_id,
                "title": title.strip(),
                "content": content.strip(),
                "author": author.strip(),
                "likes": likes,
                "collects": collects,
                "comments": comments,
                "url": note_url
            }
        except Exception as e:
            print(f"获取笔记详情失败: {str(e)}")
            return None
    
    async def view_note(self, note_id: str) -> Optional[Dict]:
        """
        浏览笔记（模拟真实阅读行为）
        
        Args:
            note_id: 笔记 ID
            
        Returns:
            笔记详情
        """
        detail = await self.get_note_detail(note_id)
        
        if detail:
            # 模拟阅读行为
            content_length = len(detail.get("content", ""))
            await self.human_behavior.simulate_reading(self.page, content_length)
        
        return detail
    
    async def like_note(self, note_id: str = None) -> Dict[str, Any]:
        """
        点赞笔记
        
        Args:
            note_id: 笔记 ID（如果为 None，则对当前页面点赞）
            
        Returns:
            包含 success, message, already_liked 的字典
        """
        if not self.can_perform_action("like"):
            print("今日点赞次数已达上限")
            return {"success": False, "message": "今日点赞次数已达上限", "already_liked": False}
        
        if note_id:
            await self.page.goto(f"{self.BASE_URL}/explore/{note_id}", wait_until="networkidle", timeout=30000)
            await self.human_behavior.random_delay(2, 4)
        
        try:
            # 第一步：用 JS 检测状态 - 使用 SVG fill 颜色判断
            state = await self.page.evaluate('''() => {
                const selectors = [
                    '.engage-bar .like-wrapper',
                    '.engage-bar-container .like-wrapper',
                    '.interactions .like-wrapper',
                    '.like-wrapper'
                ];
                
                for (const selector of selectors) {
                    const el = document.querySelector(selector);
                    if (el) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 0 && rect.height > 0) {
                            // 检查 SVG 的 fill 颜色来判断是否已点赞
                            const svg = el.querySelector('svg');
                            let isLiked = false;
                            let svgFill = '';
                            
                            if (svg) {
                                const computedStyle = window.getComputedStyle(svg);
                                svgFill = computedStyle.fill || '';
                                // 红色包含 255，灰色是 rgb(51, 51, 51)
                                isLiked = svgFill.includes('255') && !svgFill.includes('51, 51, 51');
                            }
                            
                            return { found: true, already_liked: isLiked, selector: selector, svgFill: svgFill };
                        }
                    }
                }
                return { found: false, already_liked: false, selector: null };
            }''')
            
            print(f"[like_note] svgFill: {state.get('svgFill')}, already_liked: {state.get('already_liked')}")
            
            if not state.get('found'):
                return {"success": False, "message": "未找到点赞按钮", "already_liked": False}
            
            if state.get('already_liked'):
                print("该笔记已点赞，跳过点击")
                return {"success": True, "message": "该笔记已点赞", "already_liked": True}
            
            # 第二步：使用 Playwright 原生点击
            selector = state['selector']
            try:
                locator = self.page.locator(selector).first
                await locator.click(timeout=5000)
            except Exception:
                box = await self.page.evaluate(f'''() => {{
                    const el = document.querySelector('{selector}');
                    if (el) {{
                        const rect = el.getBoundingClientRect();
                        return {{ x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }};
                    }}
                    return null;
                }}''')
                if box:
                    await self.page.mouse.click(box['x'], box['y'])
                else:
                    return {"success": False, "message": "点赞按钮定位失败", "already_liked": False}
            
            await self.human_behavior.random_delay(1, 2)
            self._increment_stat("likes")
            print("点赞成功")
            return {"success": True, "message": "点赞成功", "already_liked": False}
                
        except Exception as e:
            print(f"点赞失败: {str(e)}")
            return {"success": False, "message": str(e), "already_liked": False}
    
    async def collect_note(self, note_id: str = None) -> Dict[str, Any]:
        """
        收藏笔记
        
        Args:
            note_id: 笔记 ID（如果为 None，则对当前页面收藏）
            
        Returns:
            包含 success, message, already_collected 的字典
        """
        if not self.can_perform_action("collect"):
            print("今日收藏次数已达上限")
            return {"success": False, "message": "今日收藏次数已达上限", "already_collected": False}
        
        if note_id:
            await self.page.goto(f"{self.BASE_URL}/explore/{note_id}", wait_until="networkidle", timeout=30000)
            await self.human_behavior.random_delay(2, 4)
        
        try:
            # 第一步：用 JS 检测状态 - 使用 SVG fill 颜色判断
            state = await self.page.evaluate('''() => {
                const selectors = [
                    '.engage-bar .collect-wrapper',
                    '.engage-bar-container .collect-wrapper',
                    '.interactions .collect-wrapper',
                    '.collect-wrapper'
                ];
                
                for (const selector of selectors) {
                    const el = document.querySelector(selector);
                    if (el) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 0 && rect.height > 0) {
                            // 检查 SVG 的 fill 颜色来判断是否已收藏
                            const svg = el.querySelector('svg');
                            let isCollected = false;
                            let svgFill = '';
                            
                            if (svg) {
                                const computedStyle = window.getComputedStyle(svg);
                                svgFill = computedStyle.fill || '';
                                // 红色/黄色包含 255 或 250，灰色是 rgb(51, 51, 51)
                                isCollected = (svgFill.includes('255') || svgFill.includes('250')) && !svgFill.includes('51, 51, 51');
                            }
                            
                            return { found: true, already_collected: isCollected, selector: selector, svgFill: svgFill };
                        }
                    }
                }
                return { found: false, already_collected: false, selector: null };
            }''')
            
            print(f"[collect_note] svgFill: {state.get('svgFill')}, already_collected: {state.get('already_collected')}")
            
            if not state.get('found'):
                return {"success": False, "message": "未找到收藏按钮", "already_collected": False}
            
            if state.get('already_collected'):
                print("该笔记已收藏，跳过点击")
                return {"success": True, "message": "该笔记已收藏", "already_collected": True}
            
            # 第二步：使用 Playwright 原生点击
            selector = state['selector']
            try:
                locator = self.page.locator(selector).first
                await locator.click(timeout=5000)
            except Exception:
                box = await self.page.evaluate(f'''() => {{
                    const el = document.querySelector('{selector}');
                    if (el) {{
                        const rect = el.getBoundingClientRect();
                        return {{ x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }};
                    }}
                    return null;
                }}''')
                if box:
                    await self.page.mouse.click(box['x'], box['y'])
                else:
                    return {"success": False, "message": "收藏按钮定位失败", "already_collected": False}
            
            await self.human_behavior.random_delay(1, 2)
            self._increment_stat("collects")
            print("收藏成功")
            return {"success": True, "message": "收藏成功", "already_collected": False}
                
        except Exception as e:
            print(f"收藏失败: {str(e)}")
            return {"success": False, "message": str(e), "already_collected": False}
    
    async def comment_note(self, comment: str, note_id: str = None) -> bool:
        """
        评论笔记
        
        Args:
            comment: 评论内容
            note_id: 笔记 ID（如果为 None，则对当前页面评论）
            
        Returns:
            是否成功
        """
        if not self.can_perform_action("comment"):
            print("今日评论次数已达上限")
            return False
        
        if note_id:
            await self.page.goto(f"{self.BASE_URL}/explore/{note_id}", wait_until="networkidle", timeout=30000)
            await self.human_behavior.random_delay(2, 4)
        
        try:
            # 查找评论输入框
            comment_input = await self.page.query_selector('.comment-input, textarea[placeholder*="评论"], [class*="comment"] textarea, [class*="comment"] input')
            
            if not comment_input:
                # 可能需要先点击评论区域
                comment_area = await self.page.query_selector('.comment-wrapper, [class*="comment-area"]')
                if comment_area:
                    await self.human_behavior.click_naturally(self.page, '.comment-wrapper, [class*="comment-area"]')
                    await self.human_behavior.random_delay(1, 2)
                    comment_input = await self.page.query_selector('.comment-input, textarea[placeholder*="评论"]')
            
            if comment_input:
                # 自然地输入评论
                await self.human_behavior.type_naturally(self.page, '.comment-input, textarea[placeholder*="评论"]', comment)
                
                # 等待一下
                await self.human_behavior.random_delay(1, 2)
                
                # 点击发送按钮
                send_button = await self.page.query_selector('.send-btn, [class*="submit"], button[type="submit"]')
                if send_button:
                    await self.human_behavior.click_naturally(self.page, '.send-btn, [class*="submit"]')
                else:
                    # 尝试按回车发送
                    await self.page.keyboard.press('Enter')
                
                # 等待操作完成
                await self.human_behavior.random_delay(2, 4)
                
                # 增加统计
                self._increment_stat("comments")
                
                print("评论成功")
                return True
            else:
                print("未找到评论输入框")
                return False
                
        except Exception as e:
            print(f"评论失败: {str(e)}")
            return False
    
    async def interact_with_note(
        self, 
        note_id: str, 
        like: bool = True, 
        collect: bool = True, 
        comment: str = None
    ) -> Dict[str, bool]:
        """
        与笔记互动（点赞、收藏、评论）
        
        Args:
            note_id: 笔记 ID
            like: 是否点赞
            collect: 是否收藏
            comment: 评论内容（如果为 None 则不评论）
            
        Returns:
            各操作的结果
        """
        results = {
            "like": False,
            "collect": False,
            "comment": False
        }
        
        # 先浏览笔记
        detail = await self.view_note(note_id)
        
        if not detail:
            return results
        
        # 点赞
        if like:
            results["like"] = await self.like_note()
            await self.human_behavior.random_delay(2, 5)
        
        # 收藏
        if collect:
            results["collect"] = await self.collect_note()
            await self.human_behavior.random_delay(2, 5)
        
        # 评论
        if comment:
            results["comment"] = await self.comment_note(comment)
        
        return results

    # ==================== 弹窗模式操作方法 ====================

    async def close_login_modal(self) -> bool:
        """
        关闭登录弹窗（如果存在）
        
        Returns:
            是否关闭了弹窗
        """
        try:
            closed = await self.page.evaluate('''() => {
                // 查找登录弹窗
                const loginModal = document.querySelector('.login-container, [class*="login-modal"], .login-modal');
                if (loginModal) {
                    // 查找关闭按钮
                    const closeBtn = loginModal.querySelector('.close-btn, [class*="close"], button[aria-label*="关闭"], .modal-close');
                    if (closeBtn) {
                        closeBtn.click();
                        return true;
                    }
                    // 如果没有关闭按钮，尝试点击弹窗外区域
                    const overlay = document.querySelector('.login-mask, [class*="mask"], .modal-overlay');
                    if (overlay) {
                        overlay.click();
                        return true;
                    }
                }
                return false;
            }''')
            
            if closed:
                print("已关闭登录弹窗")
                await self.human_behavior.random_delay(0.5, 1)
            
            return closed
        except Exception as e:
            print(f"关闭登录弹窗失败: {str(e)}")
            return False

    async def click_note_card(self, note_id: str, keyword: str = None) -> bool:
        """
        在搜索结果页点击笔记卡片打开弹窗
        
        Args:
            note_id: 笔记 ID
            keyword: 搜索关键词（如果不在搜索结果页，用于导航）
            
        Returns:
            是否成功打开弹窗
        """
        if not self.page:
            print("❌ 页面未初始化")
            return False
        
        try:
            # 检查是否在搜索结果页
            current_url = self.page.url
            print(f"📍 当前页面 URL: {current_url}")
            
            # 如果不在搜索结果页（包括在详情页），需要先导航到搜索结果页
            is_search_page = "search_result" in current_url or ("search" in current_url and "/explore/" not in current_url)
            
            if not is_search_page:
                print("🔄 当前不在搜索结果页，尝试导航...")
                # 如果有关键词，直接搜索
                if keyword:
                    search_url = f"{self.SEARCH_URL}?keyword={keyword}&source=web_search_result_notes"
                    print(f"🔗 导航到: {search_url}")
                    await self.page.goto(search_url, wait_until="networkidle", timeout=60000)
                    await asyncio.sleep(5)
                    print(f"✅ 已导航到搜索结果页: {keyword}")
                    print(f"📍 导航后 URL: {self.page.url}")
                    # 尝试关闭登录弹窗
                    await self.close_login_modal()
                else:
                    print("❌ 无法导航：未提供搜索关键词")
                    return False
            
            # 再次尝试关闭登录弹窗
            await self.close_login_modal()
            
            # 先滚动一下页面，确保卡片都已渲染
            print("📜 滚动页面...")
            await self.page.evaluate("window.scrollBy(0, 500)")
            await asyncio.sleep(2)
            
            # 尝试多种方式定位笔记卡片
            print(f"🔍 尝试定位笔记卡片: {note_id}")
            
            # 使用 JavaScript 查找可见的卡片
            card_info = await self.page.evaluate(f'''() => {{
                // 查找所有包含 note_id 的可见链接
                const allLinks = document.querySelectorAll('a[href*="{note_id}"]');
                for (const link of allLinks) {{
                    const rect = link.getBoundingClientRect();
                    if (rect.width > 50 && rect.height > 50) {{
                        return {{
                            found: true,
                            href: link.getAttribute('href'),
                            rect: {{ x: rect.x, y: rect.y, width: rect.width, height: rect.height }}
                        }};
                    }}
                }}
                
                // 如果没找到，查找 section 中的可见链接
                const sections = document.querySelectorAll('section a');
                for (const section of sections) {{
                    const rect = section.getBoundingClientRect();
                    if (rect.width > 50 && rect.height > 50) {{
                        const href = section.getAttribute('href') || '';
                        if (href.includes('{note_id}')) {{
                            return {{
                                found: true,
                                href: href,
                                rect: {{ x: rect.x, y: rect.y, width: rect.width, height: rect.height }}
                            }};
                        }}
                    }}
                }}
                
                return {{ found: false }};
            }}''')
            
            if card_info.get('found'):
                print(f"✅ 找到可见卡片: {card_info['href']}")
                
                # 直接使用 Playwright locator 点击元素（会自动滚动到可见位置）
                try:
                    locator = self.page.locator(f'a[href*="{note_id}"] >> visible=true')
                    count = await locator.count()
                    print(f"🔍 找到 {count} 个可见的 locator")
                    if count > 0:
                        print(f"🖱️ 使用 Playwright locator 点击卡片...")
                        await locator.first.click(timeout=10000)
                        await asyncio.sleep(3)
                        
                        # 检查是否成功跳转
                        new_url = self.page.url
                        print(f"📍 点击后 URL: {new_url}")
                        
                        if note_id in new_url or "/explore/" in new_url:
                            print(f"✅ 已跳转到笔记详情页")
                            return True
                        
                        print(f"❌ 点击后未能跳转到详情页")
                        return False
                except Exception as e:
                    print(f"⚠️ Playwright locator 点击失败: {e}")
                
                # 备用：使用坐标点击
                rect = card_info['rect']
                click_x = rect['x'] + rect['width'] / 2
                click_y = rect['y'] + rect['height'] / 2
                
                # 如果卡片在视口外（Y 坐标为负或太小），先滚动到卡片位置
                if click_y < 100:
                    print(f"📜 卡片不在可见区域(Y={click_y:.0f})，滚动到卡片位置...")
                    # 使用 scrollIntoView 滚动到卡片
                    await self.page.evaluate(f'''() => {{
                        const el = document.querySelector('a[href*="{note_id}"]');
                        if (el) {{
                            el.scrollIntoView({{ behavior: 'instant', block: 'center' }});
                        }}
                    }}''')
                    await asyncio.sleep(1)
                    # 重新获取卡片位置
                    card_info = await self.page.evaluate(f'''() => {{
                        const allLinks = document.querySelectorAll('a[href*="{note_id}"]');
                        for (const link of allLinks) {{
                            const rect = link.getBoundingClientRect();
                            if (rect.width > 50 && rect.height > 50) {{
                                return {{
                                    found: true,
                                    href: link.getAttribute('href'),
                                    rect: {{ x: rect.x, y: rect.y, width: rect.width, height: rect.height }}
                                }};
                            }}
                        }}
                        return {{ found: false }};
                    }}''')
                    if card_info.get('found'):
                        rect = card_info['rect']
                        click_x = rect['x'] + rect['width'] / 2
                        click_y = rect['y'] + rect['height'] / 2
                        print(f"📜 滚动后新坐标: Y={click_y:.0f}")
                
                print(f"🖱️ 点击坐标: ({click_x:.1f}, {click_y:.1f})")
                
                await self.page.mouse.click(click_x, click_y)
                await asyncio.sleep(3)
                
                # 检查是否成功跳转
                new_url = self.page.url
                print(f"📍 点击后 URL: {new_url}")
                
                if note_id in new_url or "/explore/" in new_url:
                    print(f"✅ 已跳转到笔记详情页")
                    return True
                
                print(f"❌ 点击后未能跳转到详情页")
                return False
            
            # 备用方法：查找包含目标 note_id 的可见卡片
            print("🔄 使用备用方法查找目标卡片...")
            visible_card = await self.page.evaluate(f'''() => {{
                const selectors = ['section a', '.note-item a', '[class*="noteItem"] a'];
                for (const selector of selectors) {{
                    const els = document.querySelectorAll(selector);
                    for (const el of els) {{
                        const rect = el.getBoundingClientRect();
                        const href = el.getAttribute('href') || '';
                        // 必须包含目标 note_id
                        if (rect.width > 50 && rect.height > 50 && href.includes('{note_id}')) {{
                            return {{
                                href: href,
                                rect: {{ x: rect.x, y: rect.y, width: rect.width, height: rect.height }}
                            }};
                        }}
                    }}
                }}
                return null;
            }}''')
            
            if visible_card:
                print(f"✅ 找到目标卡片: {visible_card['href']}")
                rect = visible_card['rect']
                await self.page.mouse.click(
                    rect['x'] + rect['width'] / 2,
                    rect['y'] + rect['height'] / 2
                )
                await asyncio.sleep(3)
                
                # 检查是否成功跳转
                new_url = self.page.url
                print(f"📍 点击后 URL: {new_url}")
                
                if "/explore/" in new_url:
                    print(f"✅ 已跳转到笔记详情页")
                    return True
                
                print(f"❌ 点击后未能跳转到详情页")
                return False
            
            print(f"❌ 未找到可见的笔记卡片: {note_id}")
            return False

        except Exception as e:
            print(f"❌ 点击笔记卡片失败: {str(e)}")
            import traceback
            traceback.print_exc()
            return False

    async def get_note_detail_from_modal(self) -> Optional[Dict]:
        """
        从当前打开的弹窗中获取笔记详情
        
        Returns:
            笔记详情字典
        """
        if not self.page:
            return None
        
        try:
            # 弹窗内容选择器
            modal_selectors = [
                '.note-detail-mask',
                '[class*="noteDetail"]',
                '.note-container',
                '[class*="noteContainer"]'
            ]
            
            modal = None
            for selector in modal_selectors:
                try:
                    modal = await self.page.query_selector(selector)
                    if modal and await modal.is_visible():
                        break
                except Exception:
                    continue
            
            if not modal:
                print("未找到弹窗")
                return None
            
            # 使用 JavaScript 从弹窗中提取信息
            detail = await self.page.evaluate('''() => {
                // 查找弹窗容器
                const modalSelectors = [
                    '.note-detail-mask',
                    '[class*="noteDetail"]',
                    '.note-container',
                    '[class*="noteContainer"]'
                ];
                
                let modal = null;
                for (const selector of modalSelectors) {
                    modal = document.querySelector(selector);
                    if (modal) break;
                }
                
                if (!modal) return null;
                
                // 提取标题
                const titleEl = modal.querySelector('.title, h1, [class*="title"]');
                const title = titleEl?.innerText || '';
                
                // 提取内容
                const contentEl = modal.querySelector('.desc, [class*="desc"], .content, [class*="content"]');
                const content = contentEl?.innerText || '';
                
                // 提取作者
                const authorEl = modal.querySelector('.author-name, .user-name, [class*="author"], [class*="username"]');
                const author = authorEl?.innerText || '';
                
                // 提取笔记 ID（从 URL 或数据属性）
                const noteIdMatch = window.location.href.match(/\\/explore\\/([a-zA-Z0-9]+)/);
                const noteId = noteIdMatch ? noteIdMatch[1] : '';
                
                // 提取互动数据
                const likeEl = modal.querySelector('[class*="like"] span, .like-count');
                const likeText = likeEl?.innerText || '0';
                
                const collectEl = modal.querySelector('[class*="collect"] span, .collect-count');
                const collectText = collectEl?.innerText || '0';
                
                const commentEl = modal.querySelector('[class*="comment"] span, .comment-count');
                const commentText = commentEl?.innerText || '0';
                
                // 解析数字
                function parseCount(text) {
                    if (!text) return 0;
                    text = text.trim();
                    if (text.includes('万')) {
                        return Math.round(parseFloat(text.replace('万', '')) * 10000);
                    } else if (text.toLowerCase().includes('w')) {
                        return Math.round(parseFloat(text.toLowerCase().replace('w', '')) * 10000);
                    } else {
                        return parseInt(text.replace(/[^0-9]/g, '')) || 0;
                    }
                }
                
                return {
                    id: noteId,
                    title: title.trim(),
                    content: content.trim(),
                    author: author.trim(),
                    likes: parseCount(likeText),
                    collects: parseCount(collectText),
                    comments: parseCount(commentText)
                };
            }''')
            
            if detail:
                detail['url'] = f"{self.BASE_URL}/explore/{detail.get('id', '')}"
                print(f"获取笔记详情成功: {detail.get('title', '')[:30]}")
            
            return detail
            
        except Exception as e:
            print(f"从弹窗获取笔记详情失败: {str(e)}")
            return None

    async def like_in_modal(self) -> Dict[str, Any]:
        """
        在弹窗中点赞
        
        Returns:
            包含 success, message, already_liked 的字典
        """
        if not self.can_perform_action("like"):
            print("今日点赞次数已达上限")
            return {"success": False, "message": "今日点赞次数已达上限", "already_liked": False}
        
        try:
            # 第一步：用 JS 检测点赞状态
            # 关键发现：like-active 类不可靠，需要检查 SVG fill 颜色
            # 灰色 rgb(51, 51, 51) = 未点赞
            # 红色 = 已点赞
            state = await self.page.evaluate('''() => {
                const selectors = [
                    '.engage-bar .like-wrapper',
                    '.engage-bar-container .like-wrapper',
                    '.interactions .like-wrapper',
                    '.like-wrapper'
                ];
                
                for (const selector of selectors) {
                    const el = document.querySelector(selector);
                    if (el) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 0 && rect.height > 0) {
                            // 检查 SVG 的 fill 颜色来判断是否已点赞
                            const svg = el.querySelector('svg');
                            let isLiked = false;
                            let svgFill = '';
                            
                            if (svg) {
                                const computedStyle = window.getComputedStyle(svg);
                                svgFill = computedStyle.fill || '';
                                // 红色包含 255 (如 rgb(255, 45, 85) 或 rgba(255, ...))
                                // 灰色是 rgb(51, 51, 51)
                                isLiked = svgFill.includes('255') && !svgFill.includes('51, 51, 51');
                            }
                            
                            return { 
                                found: true, 
                                already_liked: isLiked, 
                                selector: selector,
                                svgFill: svgFill,
                                rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height }
                            };
                        }
                    }
                }
                return { found: false, already_liked: false, selector: null };
            }''')
            
            print(f"[点赞检测] svgFill: {state.get('svgFill')}, already_liked: {state.get('already_liked')}")
            
            if not state.get('found'):
                print("未找到点赞按钮")
                return {"success": False, "message": "未找到点赞按钮", "already_liked": False}
            
            if state.get('already_liked'):
                print("该笔记已点赞，跳过点击")
                return {"success": True, "message": "该笔记已点赞", "already_liked": True}
            
            # 第二步：使用 Playwright 原生点击（产生 trusted event）
            selector = state['selector']
            try:
                locator = self.page.locator(selector).first
                await locator.click(timeout=5000)
                print(f"Playwright 原生点击点赞按钮: {selector}")
            except Exception as click_err:
                print(f"Playwright 点击失败，尝试坐标点击: {click_err}")
                # 备用：获取坐标后用 mouse.click
                box = await self.page.evaluate(f'''() => {{
                    const el = document.querySelector('{selector}');
                    if (el) {{
                        const rect = el.getBoundingClientRect();
                        return {{ x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }};
                    }}
                    return null;
                }}''')
                if box:
                    await self.page.mouse.click(box['x'], box['y'])
                else:
                    return {"success": False, "message": "点赞按钮定位失败", "already_liked": False}
            
            await self.human_behavior.random_delay(1, 2)
            
            # 第三步：验证点赞是否生效（检查 SVG fill 颜色）
            verify = await self.page.evaluate(f'''() => {{
                const el = document.querySelector('{selector}');
                if (el) {{
                    const svg = el.querySelector('svg');
                    if (svg) {{
                        const fill = window.getComputedStyle(svg).fill;
                        // 红色包含 255
                        return fill.includes('255') && !fill.includes('51, 51, 51');
                    }}
                }}
                return false;
            }}''')
            
            if verify:
                print("点赞验证成功 - SVG 变为红色")
                self._increment_stat("likes")
                return {"success": True, "message": "点赞成功", "already_liked": False}
            else:
                print("点赞验证：SVG 未变红，但点击已执行")
                self._increment_stat("likes")
                return {"success": True, "message": "点赞已点击", "already_liked": False}
            
        except Exception as e:
            print(f"弹窗点赞失败: {str(e)}")
            return {"success": False, "message": f"弹窗点赞失败: {str(e)}", "already_liked": False}

    async def collect_in_modal(self) -> Dict[str, Any]:
        """
        在弹窗中收藏
        
        Returns:
            包含 success, message, already_collected 的字典
        """
        if not self.can_perform_action("collect"):
            print("今日收藏次数已达上限")
            return {"success": False, "message": "今日收藏次数已达上限", "already_collected": False}
        
        try:
            # 第一步：用 JS 检测收藏状态
            # 使用 SVG fill 颜色判断，红色/黄色 = 已收藏，灰色 = 未收藏
            state = await self.page.evaluate('''() => {
                const selectors = [
                    '.engage-bar .collect-wrapper',
                    '.engage-bar-container .collect-wrapper',
                    '.interactions .collect-wrapper',
                    '.collect-wrapper'
                ];
                
                for (const selector of selectors) {
                    const el = document.querySelector(selector);
                    if (el) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 0 && rect.height > 0) {
                            // 检查 SVG 的 fill 颜色来判断是否已收藏
                            const svg = el.querySelector('svg');
                            let isCollected = false;
                            let svgFill = '';
                            
                            if (svg) {
                                const computedStyle = window.getComputedStyle(svg);
                                svgFill = computedStyle.fill || '';
                                // 红色/黄色包含 255 或 250
                                // 灰色是 rgb(51, 51, 51)
                                isCollected = (svgFill.includes('255') || svgFill.includes('250')) && !svgFill.includes('51, 51, 51');
                            }
                            
                            return { 
                                found: true, 
                                already_collected: isCollected, 
                                selector: selector,
                                svgFill: svgFill
                            };
                        }
                    }
                }
                return { found: false, already_collected: false, selector: null };
            }''')
            
            print(f"[收藏检测] svgFill: {state.get('svgFill')}, already_collected: {state.get('already_collected')}")
            
            if not state.get('found'):
                print("未找到收藏按钮")
                return {"success": False, "message": "未找到收藏按钮", "already_collected": False}
            
            if state.get('already_collected'):
                print("该笔记已收藏，跳过点击")
                return {"success": True, "message": "该笔记已收藏", "already_collected": True}
            
            # 第二步：使用 Playwright 原生点击（产生 trusted event）
            selector = state['selector']
            try:
                locator = self.page.locator(selector).first
                await locator.click(timeout=5000)
                print(f"Playwright 原生点击收藏按钮: {selector}")
            except Exception as click_err:
                print(f"Playwright 点击失败，尝试坐标点击: {click_err}")
                box = await self.page.evaluate(f'''() => {{
                    const el = document.querySelector('{selector}');
                    if (el) {{
                        const rect = el.getBoundingClientRect();
                        return {{ x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }};
                    }}
                    return null;
                }}''')
                if box:
                    await self.page.mouse.click(box['x'], box['y'])
                else:
                    return {"success": False, "message": "收藏按钮定位失败", "already_collected": False}
            
            await self.human_behavior.random_delay(1, 2)
            
            # 第三步：验证收藏是否生效（检查 SVG fill 颜色）
            verify = await self.page.evaluate(f'''() => {{
                const el = document.querySelector('{selector}');
                if (el) {{
                    const svg = el.querySelector('svg');
                    if (svg) {{
                        const fill = window.getComputedStyle(svg).fill;
                        // 红色/黄色包含 255 或 250
                        return (fill.includes('255') || fill.includes('250')) && !fill.includes('51, 51, 51');
                    }}
                }}
                return false;
            }}''')
            
            if verify:
                print("收藏验证成功 - SVG 变为红色/黄色")
                self._increment_stat("collects")
                return {"success": True, "message": "收藏成功", "already_collected": False}
            else:
                print("收藏验证：SVG 未变色，但点击已执行")
                self._increment_stat("collects")
                return {"success": True, "message": "收藏已点击", "already_collected": False}
            
        except Exception as e:
            print(f"弹窗收藏失败: {str(e)}")
            return {"success": False, "message": f"弹窗收藏失败: {str(e)}", "already_collected": False}

    async def comment_in_modal(self, comment: str) -> bool:
        """
        在弹窗中评论
        
        Args:
            comment: 评论内容
            
        Returns:
            是否成功
        """
        if not self.can_perform_action("comment"):
            print("今日评论次数已达上限")
            return False
        
        try:
            # 查找评论输入框
            comment_selectors = [
                '.note-detail-mask textarea[placeholder*="评论"]',
                '[class*="noteDetail"] textarea',
                '.note-container textarea',
                '[class*="noteContainer"] textarea',
                'textarea[placeholder*="说点什么"]',
                'textarea[class*="comment"]'
            ]
            
            comment_input = None
            for selector in comment_selectors:
                try:
                    comment_input = await self.page.query_selector(selector)
                    if comment_input:
                        print(f"找到评论输入框: {selector}")
                        break
                except Exception:
                    continue
            
            if not comment_input:
                # 可能需要先点击评论区域
                print("未找到评论输入框，尝试点击评论区域...")
                comment_area_selectors = [
                    '.note-detail-mask [class*="comment-area"]',
                    '[class*="noteDetail"] [class*="comment"]',
                    '.chat-wrapper'
                ]
                for selector in comment_area_selectors:
                    try:
                        area = await self.page.query_selector(selector)
                        if area:
                            await area.click()
                            await asyncio.sleep(1)
                            # 再次查找输入框
                            for sel in comment_selectors:
                                comment_input = await self.page.query_selector(sel)
                                if comment_input:
                                    break
                            if comment_input:
                                break
                    except Exception:
                        continue
            
            if not comment_input:
                print("未找到评论输入框")
                return False
            
            # 自然输入评论
            await comment_input.click()
            await self.human_behavior.random_delay(0.5, 1)
            
            # 清空现有内容
            await self.page.keyboard.press('Control+A')
            await self.page.keyboard.press('Backspace')
            
            # 逐字输入
            for char in comment:
                await self.page.keyboard.type(char)
                await asyncio.sleep(0.05 + 0.1 * (hash(char) % 10) / 10)  # 随机延迟
            
            await self.human_behavior.random_delay(1, 2)
            
            # 点击发送按钮
            send_selectors = [
                '.note-detail-mask .send-btn',
                '[class*="noteDetail"] [class*="submit"]',
                '.note-container button[type="submit"]',
                'button[class*="send"]'
            ]
            
            sent = False
            for selector in send_selectors:
                try:
                    send_btn = await self.page.query_selector(selector)
                    if send_btn:
                        await send_btn.click()
                        sent = True
                        print("点击发送按钮成功")
                        break
                except Exception:
                    continue
            
            if not sent:
                # 尝试按回车发送
                await self.page.keyboard.press('Enter')
                print("按回车发送")
            
            await self.human_behavior.random_delay(2, 4)
            self._increment_stat("comments")
            
            print("评论成功")
            return True
            
        except Exception as e:
            print(f"弹窗评论失败: {str(e)}")
            return False

    async def close_modal(self) -> bool:
        """
        关闭当前弹窗，返回搜索结果页
        
        Returns:
            是否成功关闭
        """
        try:
            # 方法1: 点击关闭按钮
            close_selectors = [
                '.note-detail-mask .close-button',
                '.note-detail-mask [class*="close"]',
                '[class*="noteDetail"] [class*="close"]',
                '.note-container [class*="close"]',
                'button[aria-label="关闭"]',
                'svg[class*="close"]'
            ]
            
            for selector in close_selectors:
                try:
                    close_btn = await self.page.query_selector(selector)
                    if close_btn:
                        await close_btn.click()
                        await asyncio.sleep(0.5)
                        print(f"点击关闭按钮: {selector}")
                        return True
                except Exception:
                    continue
            
            # 方法2: 点击遮罩层
            mask_selectors = [
                '.note-detail-mask',
                '[class*="mask"]',
                '[class*="overlay"]'
            ]
            
            for selector in mask_selectors:
                try:
                    mask = await self.page.query_selector(selector)
                    if mask:
                        # 点击遮罩层的边缘（不是内容区域）
                        box = await mask.bounding_box()
                        if box:
                            # 点击左上角
                            await self.page.mouse.click(box['x'] + 10, box['y'] + 10)
                            await asyncio.sleep(0.5)
                            print("点击遮罩层关闭")
                            return True
                except Exception:
                    continue
            
            # 方法3: 按 ESC 键
            await self.page.keyboard.press('Escape')
            await asyncio.sleep(0.5)
            print("按 ESC 关闭弹窗")
            return True
            
        except Exception as e:
            print(f"关闭弹窗失败: {str(e)}")
            return False

    async def interact_with_note_in_modal(
        self,
        note_id: str,
        like: bool = True,
        collect: bool = True,
        comment: str = None,
        simulate_reading: bool = True,
        keyword: str = None
    ) -> Dict[str, Any]:
        """
        在弹窗中与笔记完整互动
        
        Args:
            note_id: 笔记 ID
            like: 是否点赞
            collect: 是否收藏
            comment: 评论内容（None 则不评论）
            simulate_reading: 是否模拟阅读行为
            keyword: 搜索关键词（用于导航到搜索结果页）
            
        Returns:
            互动结果
        """
        results = {
            "note_id": note_id,
            "click_success": False,
            "detail": None,
            "like": False,
            "collect": False,
            "comment": False,
            "close_success": False
        }
        
        try:
            # 检查当前是否已在目标笔记详情页
            current_url = self.page.url
            already_on_target_page = f"/explore/{note_id}" in current_url or note_id in current_url
            
            if already_on_target_page:
                print(f"✅ 已在目标笔记详情页，跳过点击卡片")
                results["click_success"] = True
                is_detail_page = True
            else:
                # 1. 点击卡片打开弹窗
                click_success = await self.click_note_card(note_id, keyword=keyword)
                if not click_success:
                    print(f"无法打开笔记弹窗: {note_id}")
                    return results
                
                results["click_success"] = True
                await self.human_behavior.random_delay(1, 2)
                
                # 检查当前页面是弹窗还是详情页
                current_url = self.page.url
                is_detail_page = "/explore/" in current_url
            
            print(f"当前页面类型: {'详情页' if is_detail_page else '弹窗模式'}")
            
            # 2. 获取笔记详情
            detail = await self.get_note_detail_from_modal()
            results["detail"] = detail
            
            # 3. 模拟阅读行为
            if simulate_reading and detail:
                content_length = len(detail.get("content", ""))
                await self.human_behavior.simulate_reading(self.page, content_length)
            
            # 4. 点赞（根据页面类型选择方法）
            if like:
                if is_detail_page:
                    # 在详情页，使用现有的 like_note 方法
                    print("使用详情页点赞方法")
                    like_result = await self.like_note()
                else:
                    # 在弹窗中
                    print("使用弹窗点赞方法")
                    like_result = await self.like_in_modal()
                
                # 保存完整的点赞结果（包含 already_liked 状态）
                results["like"] = like_result
                results["like_success"] = like_result.get("success", False) if isinstance(like_result, dict) else bool(like_result)
                results["already_liked"] = like_result.get("already_liked", False) if isinstance(like_result, dict) else False
                
                if results["already_liked"]:
                    print("该笔记已点赞，跳过点击")
                await self.human_behavior.random_delay(2, 5)
            
            # 5. 收藏（根据页面类型选择方法）
            if collect:
                if is_detail_page:
                    # 在详情页，使用现有的 collect_note 方法
                    print("使用详情页收藏方法")
                    collect_result = await self.collect_note()
                else:
                    # 在弹窗中
                    print("使用弹窗收藏方法")
                    collect_result = await self.collect_in_modal()
                
                # 保存完整的收藏结果（包含 already_collected 状态）
                results["collect"] = collect_result
                results["collect_success"] = collect_result.get("success", False) if isinstance(collect_result, dict) else bool(collect_result)
                results["already_collected"] = collect_result.get("already_collected", False) if isinstance(collect_result, dict) else False
                
                if results["already_collected"]:
                    print("该笔记已收藏，跳过点击")
                await self.human_behavior.random_delay(2, 5)
            
            # 6. 评论
            if comment:
                results["comment"] = await self.comment_in_modal(comment)
                await self.human_behavior.random_delay(2, 4)
            
            # 7. 互动完成后保持在详情页，不返回搜索页
            # 这样可以避免刷新搜索结果导致笔记位置变化
            if is_detail_page:
                # 保持在详情页，标记为成功
                results["close_success"] = True
                print("互动完成，保持在详情页")
            else:
                # 如果是弹窗模式，关闭弹窗
                results["close_success"] = await self.close_modal()
            
            # 增加浏览计数
            self._increment_stat("notes_viewed")
            
            return results
            
        except Exception as e:
            print(f"弹窗互动失败: {str(e)}")
            # 尝试关闭弹窗
            await self.close_modal()
            return results

    async def batch_interact_on_search_page(
        self,
        notes: List[Dict],
        actions: Dict[str, Any] = None,
        on_progress: callable = None,
        keyword: str = None
    ) -> Dict[str, Any]:
        """
        在搜索结果页批量处理笔记
        
        Args:
            notes: 待处理的笔记列表
            actions: 操作配置 {like: bool, collect: bool, comment: str/"auto"}
            on_progress: 进度回调函数
            keyword: 搜索关键词（用于导航到搜索结果页）
            
        Returns:
            批量处理结果
        """
        if actions is None:
            actions = {"like": True, "collect": True, "comment": None}
        
        results = {
            "total": len(notes),
            "processed": 0,
            "failed": 0,
            "results": []
        }
        
        for i, note in enumerate(notes):
            note_id = note.get("id")
            note_keyword = note.get("keyword") or keyword  # 使用笔记的关键词或传入的关键词
            if not note_id:
                continue
            
            print(f"\n处理笔记 {i+1}/{len(notes)}: {note_id}")
            
            # 检查是否可以继续操作
            can_like = actions.get("like", False) and self.can_perform_action("like")
            can_collect = actions.get("collect", False) and self.can_perform_action("collect")
            can_comment = actions.get("comment") and self.can_perform_action("comment")
            
            if not (can_like or can_collect or can_comment):
                print("已达到每日操作限制")
                break
            
            # 确定评论内容
            comment_text = None
            if can_comment:
                comment_text = actions.get("comment")
                if comment_text == "auto":
                    # 自动生成评论（需要外部处理）
                    comment_text = None  # 由调用方生成
            
            # 执行互动
            result = await self.interact_with_note_in_modal(
                note_id,
                like=can_like,
                collect=can_collect,
                comment=comment_text,
                simulate_reading=True,
                keyword=note_keyword
            )
            
            results["results"].append(result)
            
            if result.get("click_success"):
                results["processed"] += 1
            else:
                results["failed"] += 1
            
            # 进度回调
            if on_progress:
                on_progress(i + 1, len(notes), note_id, result)
            
            # 操作间隔
            await self.human_behavior.random_delay(5, 15)
        
        return results
