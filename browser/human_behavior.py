"""
人类行为模拟模块
用于模拟真实用户的浏览器操作行为，降低被风控检测的风险
"""
import random
import time
import math
from typing import Tuple, List, Optional
from playwright.async_api import Page


class HumanBehavior:
    """人类行为模拟器"""
    
    def __init__(self, config: dict = None):
        """
        初始化人类行为模拟器
        
        Args:
            config: 行为配置参数
        """
        default_config = {
            "action_delay_min": 2,
            "action_delay_max": 8,
            "post_view_time_min": 10,
            "post_view_time_max": 30,
            "scroll_speed": "natural",
            "typing_speed_min": 50,
            "typing_speed_max": 150,
            "random_browse_ratio": 0.3
        }
        self.config = {**default_config, **(config or {})}
    
    async def random_delay(self, min_seconds: float = None, max_seconds: float = None):
        """
        随机延迟
        
        Args:
            min_seconds: 最小延迟秒数
            max_seconds: 最大延迟秒数
        """
        min_s = min_seconds if min_seconds is not None else self.config["action_delay_min"]
        max_s = max_seconds if max_seconds is not None else self.config["action_delay_max"]
        delay = random.uniform(min_s, max_s)
        await self._async_sleep(delay)
    
    async def _async_sleep(self, seconds: float):
        """异步睡眠"""
        import asyncio
        await asyncio.sleep(seconds)
    
    def generate_bezier_curve(
        self, 
        start: Tuple[float, float], 
        end: Tuple[float, float], 
        control_points: int = 2,
        steps: int = 50
    ) -> List[Tuple[float, float]]:
        """
        使用贝塞尔曲线生成自然的鼠标移动路径
        
        Args:
            start: 起始点坐标 (x, y)
            end: 终点坐标 (x, y)
            control_points: 控制点数量
            steps: 路径点数量
            
        Returns:
            路径点列表
        """
        points = [start]
        
        # 生成随机控制点
        for i in range(control_points):
            ratio = (i + 1) / (control_points + 1)
            # 在起点和终点之间插值，并添加随机偏移
            x = start[0] + (end[0] - start[0]) * ratio
            y = start[1] + (end[1] - start[1]) * ratio
            
            # 添加随机偏移，模拟人类手部抖动
            offset_range = max(abs(end[0] - start[0]), abs(end[1] - start[1])) * 0.2
            x += random.uniform(-offset_range, offset_range)
            y += random.uniform(-offset_range, offset_range)
            
            points.append((x, y))
        
        points.append(end)
        
        # 使用贝塞尔曲线插值
        path = []
        for t in range(steps + 1):
            t_normalized = t / steps
            point = self._bezier_point(points, t_normalized)
            path.append(point)
        
        return path
    
    def _bezier_point(
        self, 
        control_points: List[Tuple[float, float]], 
        t: float
    ) -> Tuple[float, float]:
        """
        计算贝塞尔曲线上的点
        
        Args:
            control_points: 控制点列表
            t: 参数 t (0-1)
            
        Returns:
            曲线上的点坐标
        """
        n = len(control_points) - 1
        x = 0
        y = 0
        
        for i, point in enumerate(control_points):
            # 计算伯恩斯坦多项式
            bernstein = self._binomial(n, i) * (t ** i) * ((1 - t) ** (n - i))
            x += point[0] * bernstein
            y += point[1] * bernstein
        
        return (x, y)
    
    def _binomial(self, n: int, k: int) -> int:
        """计算二项式系数"""
        if k < 0 or k > n:
            return 0
        if k == 0 or k == n:
            return 1
        
        result = 1
        for i in range(min(k, n - k)):
            result = result * (n - i) // (i + 1)
        return result
    
    async def move_mouse_naturally(
        self, 
        page: Page, 
        target_x: float, 
        target_y: float,
        start_x: float = None,
        start_y: float = None
    ):
        """
        自然地移动鼠标到目标位置
        
        Args:
            page: Playwright 页面对象
            target_x: 目标 X 坐标
            target_y: 目标 Y 坐标
            start_x: 起始 X 坐标（可选）
            start_y: 起始 Y 坐标（可选）
        """
        # 如果没有指定起始位置，使用随机位置
        if start_x is None:
            viewport = page.viewport_size
            start_x = random.uniform(0, viewport['width'] if viewport else 800)
        if start_y is None:
            viewport = page.viewport_size
            start_y = random.uniform(0, viewport['height'] if viewport else 600)
        
        # 生成贝塞尔曲线路径
        path = self.generate_bezier_curve(
            (start_x, start_y), 
            (target_x, target_y),
            control_points=random.randint(1, 3),
            steps=random.randint(30, 60)
        )
        
        # 沿路径移动鼠标
        for i, (x, y) in enumerate(path):
            await page.mouse.move(x, y)
            # 随机延迟，模拟人类移动速度变化
            if i % 5 == 0:
                await self._async_sleep(random.uniform(0.001, 0.01))
    
    async def click_naturally(
        self, 
        page: Page, 
        selector: str = None,
        x: float = None,
        y: float = None
    ):
        """
        自然地点击元素或坐标
        
        Args:
            page: Playwright 页面对象
            selector: CSS 选择器（可选）
            x: X 坐标（可选）
            y: Y 坐标（可选）
        """
        if selector:
            # 获取元素位置
            element = await page.query_selector(selector)
            if element:
                box = await element.bounding_box()
                if box:
                    # 在元素范围内随机选择点击位置
                    click_x = box['x'] + random.uniform(box['width'] * 0.2, box['width'] * 0.8)
                    click_y = box['y'] + random.uniform(box['height'] * 0.2, box['height'] * 0.8)
                    
                    # 移动鼠标到目标位置
                    await self.move_mouse_naturally(page, click_x, click_y)
                    
                    # 短暂延迟后点击
                    await self._async_sleep(random.uniform(0.1, 0.3))
                    await page.mouse.click(click_x, click_y)
        elif x is not None and y is not None:
            await self.move_mouse_naturally(page, x, y)
            await self._async_sleep(random.uniform(0.1, 0.3))
            await page.mouse.click(x, y)
    
    async def scroll_naturally(
        self, 
        page: Page, 
        direction: str = "down",
        distance: int = None,
        duration: float = None
    ):
        """
        自然地滚动页面
        
        Args:
            page: Playwright 页面对象
            direction: 滚动方向 ("up" 或 "down")
            distance: 滚动距离（像素）
            duration: 滚动持续时间（秒）
        """
        if distance is None:
            distance = random.randint(200, 500)
        
        if duration is None:
            duration = random.uniform(0.5, 1.5)
        
        # 分多次滚动，模拟自然滚动
        scroll_steps = random.randint(5, 15)
        step_distance = distance / scroll_steps
        step_duration = duration / scroll_steps
        
        for i in range(scroll_steps):
            # 每步滚动距离有随机变化
            actual_distance = step_distance * random.uniform(0.7, 1.3)
            if direction == "up":
                actual_distance = -actual_distance
            
            await page.mouse.wheel(0, actual_distance)
            
            # 随机延迟
            await self._async_sleep(step_duration * random.uniform(0.5, 1.5))
        
        # 偶尔回滚一点，模拟人类阅读习惯
        if random.random() < 0.2:
            await self._async_sleep(random.uniform(0.3, 0.8))
            rollback_distance = distance * random.uniform(0.1, 0.3)
            if direction == "down":
                rollback_distance = -rollback_distance
            await page.mouse.wheel(0, rollback_distance)
    
    async def simulate_reading(
        self, 
        page: Page, 
        content_length: int = 500,
        min_time: float = None,
        max_time: float = None
    ):
        """
        模拟阅读行为
        
        Args:
            page: Playwright 页面对象
            content_length: 内容长度（字符数）
            min_time: 最小阅读时间（秒）
            max_time: 最大阅读时间（秒）
        """
        min_t = min_time if min_time is not None else self.config["post_view_time_min"]
        max_t = max_time if max_time is not None else self.config["post_view_time_max"]
        
        # 基础阅读时间
        base_time = random.uniform(min_t, max_t)
        
        # 根据内容长度增加时间（每100字+1-2秒，最多增加15秒）
        extra_time = min((content_length / 100) * random.uniform(1, 2), 15)
        total_time = base_time + extra_time
        
        import asyncio
        start_time = asyncio.get_event_loop().time()
        elapsed = 0
        
        while elapsed < total_time:
            # 随机选择一个行为
            action = random.choices(
                ["scroll", "pause", "view_image", "small_scroll"],
                weights=[0.3, 0.3, 0.2, 0.2]
            )[0]
            
            if action == "scroll":
                # 向下滚动
                await self.scroll_naturally(page, "down", random.randint(150, 400))
                await self._async_sleep(random.uniform(1, 3))
            
            elif action == "pause":
                # 暂停阅读
                await self._async_sleep(random.uniform(2, 5))
            
            elif action == "view_image":
                # 尝试点击图片查看（如果有的话）
                try:
                    images = await page.query_selector_all('img.note-image, .note-content img')
                    if images and len(images) > 0:
                        img = random.choice(images)
                        box = await img.bounding_box()
                        if box:
                            await self.move_mouse_naturally(page, box['x'] + box['width']/2, box['y'] + box['height']/2)
                            await self._async_sleep(random.uniform(1, 3))
                except Exception:
                    pass
                await self._async_sleep(random.uniform(2, 4))
            
            elif action == "small_scroll":
                # 小幅滚动
                direction = random.choice(["up", "down"])
                await self.scroll_naturally(page, direction, random.randint(50, 150))
                await self._async_sleep(random.uniform(0.5, 1.5))
            
            elapsed = asyncio.get_event_loop().time() - start_time
    
    async def type_naturally(
        self, 
        page: Page, 
        selector: str, 
        text: str
    ):
        """
        自然地输入文字
        
        Args:
            page: Playwright 页面对象
            selector: 输入框选择器
            text: 要输入的文字
        """
        # 先点击输入框
        await self.click_naturally(page, selector)
        await self._async_sleep(random.uniform(0.3, 0.8))
        
        # 逐字输入
        for i, char in enumerate(text):
            # 计算输入延迟（毫秒转秒）
            min_delay = self.config["typing_speed_min"] / 1000
            max_delay = self.config["typing_speed_max"] / 1000
            delay = random.uniform(min_delay, max_delay)
            
            await page.keyboard.type(char)
            await self._async_sleep(delay)
            
            # 偶尔停顿一下，模拟思考
            if random.random() < 0.05:
                await self._async_sleep(random.uniform(0.5, 2))
            
            # 偶尔打错字然后删除（增加真实感）
            if random.random() < 0.02 and i < len(text) - 1:
                wrong_char = random.choice('abcdefghijklmnopqrstuvwxyz')
                await page.keyboard.type(wrong_char)
                await self._async_sleep(random.uniform(0.2, 0.5))
                await page.keyboard.press('Backspace')
                await self._async_sleep(random.uniform(0.1, 0.3))
    
    def should_random_browse(self) -> bool:
        """
        判断是否应该随机浏览（不操作）
        
        Returns:
            是否随机浏览
        """
        return random.random() < self.config["random_browse_ratio"]
    
    async def random_browse_action(self, page: Page):
        """
        执行随机浏览行为（不进行点赞等操作）
        
        Args:
            page: Playwright 页面对象
        """
        # 模拟快速浏览
        browse_time = random.uniform(3, 8)
        
        import asyncio
        start_time = asyncio.get_event_loop().time()
        elapsed = 0
        
        while elapsed < browse_time:
            action = random.choice(["scroll", "pause"])
            
            if action == "scroll":
                await self.scroll_naturally(page, "down", random.randint(100, 300))
                await self._async_sleep(random.uniform(0.5, 1.5))
            else:
                await self._async_sleep(random.uniform(1, 2))
            
            elapsed = asyncio.get_event_loop().time() - start_time
