"""
小红书 AI 助手 - Flask 主应用
提供 Web 管理界面和 API 接口
"""
import json
import os
import asyncio
import threading
from functools import wraps
from flask import Flask, render_template, request, jsonify
from flask_cors import CORS

from browser.xhs_client import XHSClient
from browser.auth import AuthManager
from services.search_service import SearchService
from services.content_service import ContentService
from services.action_service import ActionService

app = Flask(__name__)
CORS(app)

# 配置文件路径
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

# 全局客户端实例和事件循环
xhs_client = None
browser_loop = None
browser_thread = None
browser_started = False


def load_config() -> dict:
    """加载配置文件"""
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_config(config: dict):
    """保存配置文件"""
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def get_or_create_loop():
    """获取或创建持久化的事件循环"""
    global browser_loop, browser_thread
    
    if browser_loop is None or not browser_loop.is_running():
        browser_loop = asyncio.new_event_loop()
        
        def run_loop():
            asyncio.set_event_loop(browser_loop)
            browser_loop.run_forever()
        
        browser_thread = threading.Thread(target=run_loop, daemon=True)
        browser_thread.start()
    
    return browser_loop


def run_async(coro):
    """在持久化的事件循环中运行异步函数"""
    loop = get_or_create_loop()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result(timeout=300)  # 5分钟超时


def get_client() -> XHSClient:
    """获取或创建 XHS 客户端"""
    global xhs_client
    if xhs_client is None:
        config = load_config()
        xhs_client = XHSClient(config, headless=False)
    return xhs_client


def is_browser_running() -> bool:
    """检查浏览器是否正在运行"""
    global xhs_client, browser_started
    # 检查 context 和 page 而不是 browser（因为 browser 在某些模式下可能是 None）
    return xhs_client is not None and browser_started and xhs_client.context is not None and xhs_client.page is not None


# ==================== 页面路由 ====================

@app.route('/')
def index():
    """管理页面"""
    return render_template('index.html')


# ==================== 配置 API ====================

@app.route('/api/config', methods=['GET'])
def get_config():
    """获取配置"""
    config = load_config()
    # 隐藏 API Key 的部分内容
    if config.get('glm_api_key'):
        key = config['glm_api_key']
        if len(key) > 8:
            config['glm_api_key_masked'] = key[:4] + '****' + key[-4:]
        else:
            config['glm_api_key_masked'] = '****'
    return jsonify({"success": True, "data": config})


@app.route('/api/config', methods=['POST'])
def update_config():
    """更新配置"""
    try:
        new_config = request.json
        current_config = load_config()
        
        # 合并配置
        for key, value in new_config.items():
            if key == 'glm_api_key' and value == '':
                # 如果 API Key 为空，保留原值
                continue
            current_config[key] = value
        
        save_config(current_config)
        
        # 重新初始化客户端
        global xhs_client
        xhs_client = None
        
        return jsonify({"success": True, "message": "配置已更新"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/config/keywords', methods=['POST'])
def update_keywords():
    """更新关键词列表"""
    try:
        keywords = request.json.get('keywords', [])
        config = load_config()
        config['keywords'] = keywords
        save_config(config)
        return jsonify({"success": True, "message": "关键词已更新"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/config/filter', methods=['POST'])
def update_filter():
    """更新筛选条件"""
    try:
        filter_config = request.json
        config = load_config()
        config['filter'] = filter_config
        save_config(config)
        return jsonify({"success": True, "message": "筛选条件已更新"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


# ==================== 登录 API ====================

@app.route('/api/login/status', methods=['GET'])
def get_login_status():
    """获取登录状态"""
    auth_manager = AuthManager()
    state = auth_manager.get_login_state()
    return jsonify({"success": True, "data": state})


@app.route('/api/login/check', methods=['POST'])
def check_login_in_browser():
    """在浏览器中实际检查登录状态"""
    global browser_started
    try:
        client = get_client()
        
        async def do_check():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 访问小红书首页检查登录状态
            await client.page.goto("https://www.xiaohongshu.com", wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3)
            
            # 使用多种方式检测登录状态
            login_status = await client.page.evaluate('''() => {
                // 方法1：检查登录按钮（更精确的选择器）
                const loginBtns = document.querySelectorAll('button, a, [role="button"]');
                let hasLoginBtn = false;
                for (const btn of loginBtns) {
                    const text = btn.innerText?.trim();
                    if (text === '登录' || text === '登錄') {
                        // 确保是导航栏的登录按钮，而不是其他地方的
                        const rect = btn.getBoundingClientRect();
                        if (rect.top < 200) {  // 导航栏的登录按钮通常在页面顶部
                            hasLoginBtn = true;
                            break;
                        }
                    }
                }
                
                // 方法2：检查用户头像或用户名（已登录状态）
                const userAvatar = document.querySelector('[class*="avatar"], [class*="user-avatar"], img[alt*="头像"]');
                const userName = document.querySelector('[class*="user-name"], [class*="nickname"]');
                
                // 方法3：检查是否有"我的"或个人中心入口
                const myLink = document.querySelector('a[href*="/user/"], a[href*="/profile/"]');
                
                return {
                    hasLoginBtn: hasLoginBtn,
                    hasUserAvatar: !!userAvatar,
                    hasUserName: !!userName,
                    hasMyLink: !!myLink,
                    url: window.location.href
                };
            }''')
            
            # 如果有登录按钮且没有用户头像，则未登录
            is_logged_in = not login_status.get('hasLoginBtn') or login_status.get('hasUserAvatar') or login_status.get('hasMyLink')
            
            print(f"登录状态检测: {login_status}, 结果: {is_logged_in}")
            
            # 更新本地状态
            auth_manager = AuthManager()
            if is_logged_in:
                # 保存当前的登录状态
                await client.context.storage_state(path=auth_manager.storage_state_path)
                auth_manager.update_login_state(True)
            else:
                auth_manager.update_login_state(False)
            
            return is_logged_in
        
        is_logged_in = run_async(do_check())
        
        return jsonify({
            "success": True,
            "data": {
                "is_logged_in": is_logged_in,
                "message": "已登录" if is_logged_in else "未登录，请重新登录"
            }
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route('/api/login', methods=['POST'])
def trigger_login():
    """触发登录流程"""
    global browser_started
    try:
        client = get_client()
        
        async def do_login():
            global browser_started
            # 只有在浏览器未启动时才启动
            if not browser_started or client.browser is None:
                await client.start()
                browser_started = True
            success = await client.login()
            return success
        
        success = run_async(do_login())
        
        if success:
            return jsonify({"success": True, "message": "登录成功"})
        else:
            return jsonify({"success": False, "message": "登录失败或超时"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/logout', methods=['POST'])
def logout():
    """退出登录"""
    global xhs_client, browser_started
    try:
        auth_manager = AuthManager()
        auth_manager.clear_cookies()
        
        if xhs_client:
            try:
                run_async(xhs_client.stop())
            except Exception:
                pass
            xhs_client = None
            browser_started = False
        
        return jsonify({"success": True, "message": "已退出登录"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


# ==================== 搜索 API ====================

@app.route('/api/search', methods=['POST'])
def search_notes():
    """执行搜索"""
    global browser_started
    try:
        keyword = request.json.get('keyword', '')
        max_results = request.json.get('max_results', 20)
        
        if not keyword:
            return jsonify({"success": False, "message": "请输入搜索关键词"})
        
        client = get_client()
        config = load_config()
        search_service = SearchService(config)
        
        async def do_search():
            global browser_started
            # 复用已有的浏览器实例，如果没有则启动
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 检查登录状态（使用本地状态文件，不重新打开页面）
            is_logged_in = await client.check_login()
            if not is_logged_in:
                return None, "请先登录"
            
            # 执行搜索
            notes = await client.search(keyword, max_results)
            return notes, None
        
        notes, error = run_async(do_search())
        
        if error:
            return jsonify({"success": False, "message": error})
        
        # 筛选结果
        filtered_notes = search_service.filter_notes(notes)
        
        # 保存结果
        search_service.add_results(keyword, filtered_notes)
        
        # 自动生成总结（如果配置了 GLM API Key）
        content_service = ContentService(config)
        auto_summarize = config.get("auto_summarize", True)
        
        if auto_summarize and content_service.is_available() and filtered_notes:
            async def do_summarize():
                for note in filtered_notes:
                    note_id = note.get("id")
                    if not note_id or note.get("summary"):
                        continue
                    try:
                        # 获取笔记详情
                        detail = await client.get_note_detail(note_id)
                        if detail:
                            # 生成总结
                            summary = content_service.summarize_note(detail)
                            note["summary"] = summary
                            # 更新搜索结果中的总结
                            search_service.update_note_summary(note_id, summary)
                    except Exception as e:
                        print(f"生成总结失败 {note_id}: {e}")
                    # 添加延迟避免请求过快
                    await asyncio.sleep(1)
            
            try:
                run_async(do_summarize())
            except Exception as e:
                print(f"自动生成总结失败: {e}")
        
        return jsonify({
            "success": True,
            "data": {
                "total": len(notes),
                "filtered": len(filtered_notes),
                "notes": filtered_notes
            }
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/search/all', methods=['POST'])
def search_all_keywords():
    """搜索所有配置的关键词"""
    global browser_started
    try:
        config = load_config()
        keywords = config.get('keywords', [])
        max_results = request.json.get('max_results', 10)
        
        if not keywords:
            return jsonify({"success": False, "message": "请先配置搜索关键词"})
        
        client = get_client()
        search_service = SearchService(config)
        
        async def do_search_all():
            global browser_started
            # 复用已有的浏览器实例
            if not browser_started or client.browser is None:
                await client.start()
                browser_started = True
            
            # 检查登录状态
            is_logged_in = await client.check_login()
            if not is_logged_in:
                return None, "请先登录"
            
            all_notes = []
            content_service = ContentService(config)
            auto_summarize = config.get("auto_summarize", True)
            
            for keyword in keywords:
                notes = await client.search(keyword, max_results)
                filtered = search_service.filter_notes(notes)
                search_service.add_results(keyword, filtered)
                
                # 自动生成总结
                if auto_summarize and content_service.is_available():
                    for note in filtered:
                        note_id = note.get("id")
                        if not note_id or note.get("summary"):
                            continue
                        try:
                            detail = await client.get_note_detail(note_id)
                            if detail:
                                summary = content_service.summarize_note(detail)
                                note["summary"] = summary
                                search_service.update_note_summary(note_id, summary)
                        except Exception as e:
                            print(f"生成总结失败 {note_id}: {e}")
                        await asyncio.sleep(1)
                
                all_notes.extend(filtered)
                
                # 搜索间隔
                await asyncio.sleep(3)
            
            return all_notes, None
        
        notes, error = run_async(do_search_all())
        
        if error:
            return jsonify({"success": False, "message": error})
        
        return jsonify({
            "success": True,
            "data": {
                "total": len(notes),
                "notes": notes
            }
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/results', methods=['GET'])
def get_results():
    """获取搜索结果"""
    config = load_config()
    search_service = SearchService(config)
    
    keyword = request.args.get('keyword')
    results = search_service.get_results(keyword=keyword)
    stats = search_service.get_statistics()
    
    return jsonify({
        "success": True,
        "data": {
            "results": results,
            "statistics": stats
        }
    })


@app.route('/api/results/clear', methods=['POST'])
def clear_results():
    """清除搜索结果"""
    config = load_config()
    search_service = SearchService(config)
    search_service.clear_results()
    return jsonify({"success": True, "message": "搜索结果已清除"})


# ==================== 内容 API ====================

@app.route('/api/note/<note_id>', methods=['GET'])
def get_note_detail(note_id):
    """获取笔记详情"""
    global browser_started
    try:
        client = get_client()
        
        async def do_get_detail():
            global browser_started
            if not browser_started or client.browser is None:
                await client.start()
                browser_started = True
            detail = await client.get_note_detail(note_id)
            return detail
        
        detail = run_async(do_get_detail())
        
        if detail:
            return jsonify({"success": True, "data": detail})
        else:
            return jsonify({"success": False, "message": "获取笔记详情失败"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route('/api/note/<note_id>/view', methods=['POST'])
def view_note_in_browser(note_id):
    """在 Playwright 浏览器中查看笔记详情（通过搜索结果点击卡片进入）"""
    global browser_started
    try:
        keyword = request.json.get('keyword', '') if request.json else ''
        client = get_client()
        
        async def do_view():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 检查是否已在目标笔记详情页
            current_url = client.page.url
            if f"/explore/{note_id}" in current_url:
                print(f"已在目标笔记详情页: {note_id}")
                return True, None
            
            # 通过搜索结果页点击卡片进入
            if keyword:
                click_success = await client.click_note_card(note_id, keyword=keyword)
                if click_success:
                    return True, None
                else:
                    # 搜索结果页可能需要登录，尝试直接访问详情页
                    print("搜索结果点击失败，尝试直接访问详情页...")
                    try:
                        await client.page.goto(f"https://www.xiaohongshu.com/explore/{note_id}", wait_until="domcontentloaded", timeout=30000)
                        await asyncio.sleep(3)
                        return True, None
                    except Exception as e:
                        return False, f"无法打开笔记: {str(e)}"
            else:
                # 没有关键词，直接访问详情页
                try:
                    await client.page.goto(f"https://www.xiaohongshu.com/explore/{note_id}", wait_until="domcontentloaded", timeout=30000)
                    await asyncio.sleep(3)
                    return True, None
                except Exception as e:
                    return False, f"无法打开笔记: {str(e)}"
        
        success, error = run_async(do_view())
        
        if not success:
            return jsonify({"success": False, "message": error})
        
        return jsonify({"success": True, "message": "已在浏览器中打开笔记"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/note/<note_id>/summarize', methods=['POST'])
def summarize_note(note_id):
    """总结笔记内容（通过搜索结果点击卡片进入笔记获取详情）"""
    global browser_started
    try:
        keyword = request.json.get('keyword', '') if request.json else ''
        config = load_config()
        content_service = ContentService(config)
        search_service = SearchService(config)
        
        if not content_service.is_available():
            return jsonify({"success": False, "message": "请先配置 GLM API Key"})
        
        client = get_client()
        
        async def do_get_detail():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 检查是否已在目标笔记详情页
            current_url = client.page.url
            if f"/explore/{note_id}" in current_url:
                print(f"已在目标笔记详情页，直接获取详情")
                return await client.get_note_detail_from_modal()
            
            # 通过搜索结果点击卡片进入（避免直接访问 URL 被屏蔽）
            if keyword:
                click_success = await client.click_note_card(note_id, keyword=keyword)
                if click_success:
                    detail = await client.get_note_detail_from_modal()
                    return detail
                else:
                    print("通过搜索结果点击卡片失败")
                    return None
            else:
                # 尝试在当前页面找卡片
                click_success = await client.click_note_card(note_id)
                if click_success:
                    detail = await client.get_note_detail_from_modal()
                    return detail
                return None
        
        note = run_async(do_get_detail())
        
        if not note:
            return jsonify({"success": False, "message": "获取笔记详情失败，请先搜索关键词后再尝试"})
        
        # 生成总结
        summary = content_service.summarize_note(note)
        
        # 更新搜索结果中的总结
        search_service.update_note_summary(note_id, summary)
        
        return jsonify({
            "success": True,
            "data": {
                "note_id": note_id,
                "summary": summary
            }
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


# ==================== 互动 API ====================

@app.route('/api/action', methods=['POST'])
def perform_action():
    """执行互动操作"""
    try:
        note_id = request.json.get('note_id')
        actions = request.json.get('actions', {})
        
        if not note_id:
            return jsonify({"success": False, "message": "请指定笔记 ID"})
        
        config = load_config()
        client = get_client()
        action_service = ActionService(config)
        
        like = actions.get('like', False)
        collect = actions.get('collect', False)
        comment_text = actions.get('comment', '')
        
        async def do_action():
            global browser_started
            if not browser_started or client.browser is None:
                await client.start()
                browser_started = True
            
            # 检查登录状态
            is_logged_in = await client.check_login()
            if not is_logged_in:
                return None, "请先登录"
            
            results = await client.interact_with_note(
                note_id,
                like=like,
                collect=collect,
                comment=comment_text if comment_text else None
            )
            return results, None
        
        results, error = run_async(do_action())
        
        if error:
            return jsonify({"success": False, "message": error})
        
        # 记录操作日志
        if like:
            action_service.log_action(note_id, "like", results.get("like", False))
        if collect:
            action_service.log_action(note_id, "collect", results.get("collect", False))
        if comment_text:
            action_service.log_action(note_id, "comment", results.get("comment", False), {"content": comment_text})
        
        return jsonify({
            "success": True,
            "data": results
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/action/generate-comment', methods=['POST'])
def generate_comment():
    """生成评论"""
    try:
        note_id = request.json.get('note_id')
        
        if not note_id:
            return jsonify({"success": False, "message": "请指定笔记 ID"})
        
        config = load_config()
        content_service = ContentService(config)
        
        if not content_service.is_available():
            return jsonify({"success": False, "message": "请先配置 GLM API Key"})
        
        # 获取笔记详情
        client = get_client()
        
        async def do_get_detail():
            global browser_started
            if not browser_started or client.browser is None:
                await client.start()
                browser_started = True
            return await client.get_note_detail(note_id)
        
        note = run_async(do_get_detail())
        
        if not note:
            return jsonify({"success": False, "message": "获取笔记详情失败"})
        
        # 生成评论
        comment = content_service.generate_comment(note)
        
        return jsonify({
            "success": True,
            "data": {
                "note_id": note_id,
                "comment": comment
            }
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/action/auto', methods=['POST'])
def auto_interact():
    """自动互动（处理所有未处理的笔记）"""
    try:
        config = load_config()
        client = get_client()
        search_service = SearchService(config)
        action_service = ActionService(config)
        content_service = ContentService(config)
        
        # 获取未处理的笔记
        unprocessed = search_service.get_unprocessed_notes()
        
        if not unprocessed:
            return jsonify({"success": True, "message": "没有待处理的笔记", "data": {"processed": 0}})
        
        async def do_auto_interact():
            global browser_started
            if not browser_started or client.browser is None:
                await client.start()
                browser_started = True
            
            # 检查登录状态
            is_logged_in = await client.check_login()
            if not is_logged_in:
                return 0, "请先登录"
            
            processed_count = 0
            
            for note in unprocessed:
                note_id = note.get("id")
                if not note_id:
                    continue
                
                # 检查是否可以继续操作
                can_like = client.can_perform_action("like") and action_service.should_like()
                can_collect = client.can_perform_action("collect") and action_service.should_collect()
                can_comment = client.can_perform_action("comment") and action_service.should_comment()
                
                if not (can_like or can_collect or can_comment):
                    break
                
                # 生成评论
                comment_text = None
                if can_comment and content_service.is_available():
                    # 获取笔记详情
                    detail = await client.get_note_detail(note_id)
                    if detail:
                        comment_text = content_service.generate_comment(detail)
                
                # 执行互动
                results = await client.interact_with_note(
                    note_id,
                    like=can_like,
                    collect=can_collect,
                    comment=comment_text
                )
                
                # 记录操作
                if can_like:
                    action_service.log_action(note_id, "like", results.get("like", False))
                if can_collect:
                    action_service.log_action(note_id, "collect", results.get("collect", False))
                if comment_text:
                    action_service.log_action(note_id, "comment", results.get("comment", False), {"content": comment_text})
                
                # 标记为已处理
                search_service.mark_as_processed(note_id, results)
                processed_count += 1
                
                # 操作间隔
                await asyncio.sleep(5)
            
            return processed_count, None
        
        count, error = run_async(do_auto_interact())
        
        if error:
            return jsonify({"success": False, "message": error})
        
        return jsonify({
            "success": True,
            "message": f"已处理 {count} 篇笔记",
            "data": {"processed": count}
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


# ==================== 弹窗模式互动 API ====================

@app.route('/api/current/interact', methods=['POST'])
def interact_with_current_page():
    """与当前浏览器页面上的笔记进行互动（用户手动打开笔记后调用）"""
    global browser_started
    try:
        actions = request.json.get('actions', {})
        
        config = load_config()
        client = get_client()
        action_service = ActionService(config)
        
        async def do_interact():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 获取当前页面 URL 和 note_id
            current_url = client.page.url
            print(f"当前页面 URL: {current_url}")
            
            # 从 URL 中提取 note_id
            import re
            match = re.search(r'/explore/([a-f0-9]+)', current_url)
            if not match:
                return None, "当前页面不是笔记详情页，请先打开一个笔记"
            
            note_id = match.group(1)
            print(f"从当前页面提取 note_id: {note_id}")
            
            # 执行互动
            like = actions.get("like", False)
            collect = actions.get("collect", False)
            comment_text = actions.get("comment")
            
            result = await client.interact_with_note_in_modal(
                note_id,
                like=like,
                collect=collect,
                comment=comment_text,
                simulate_reading=True,
                keyword=None  # 不需要关键词，已经在详情页
            )
            
            return result, None
        
        result, error = run_async(do_interact())
        
        if error:
            return jsonify({"success": False, "message": error})
        
        # 记录操作日志
        like = actions.get("like", False)
        collect = actions.get("collect", False)
        comment_text = actions.get("comment")
        
        if like and result.get("like_success") and not result.get("already_liked"):
            action_service.log_action(result.get("note_id", ""), "like", True)
        if collect and result.get("collect_success") and not result.get("already_collected"):
            action_service.log_action(result.get("note_id", ""), "collect", True)
        if comment_text and result.get("comment"):
            action_service.log_action(result.get("note_id", ""), "comment", True, {"content": comment_text})
        
        return jsonify({
            "success": True,
            "data": result
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/search/interact', methods=['POST'])
def interact_in_modal():
    """单条笔记弹窗互动"""
    global browser_started
    try:
        note_id = request.json.get('note_id')
        actions = request.json.get('actions', {})
        keyword = request.json.get('keyword')  # 获取关键词
        
        if not note_id:
            return jsonify({"success": False, "message": "请指定笔记 ID"})
        
        config = load_config()
        client = get_client()
        action_service = ActionService(config)
        content_service = ContentService(config)
        
        like = actions.get('like', False)
        collect = actions.get('collect', False)
        comment_text = actions.get('comment', '')
        
        # 处理自动生成评论
        if comment_text == 'auto' and content_service.is_available():
            # 需要先获取笔记详情
            async def get_detail_first():
                global browser_started
                if not browser_started or client.context is None or client.page is None:
                    await client.start()
                    browser_started = True
                # 点击打开弹窗获取详情
                click_success = await client.click_note_card(note_id, keyword=keyword)
                if click_success:
                    detail = await client.get_note_detail_from_modal()
                    await client.close_modal()
                    return detail
                return None
            
            detail = run_async(get_detail_first())
            if detail:
                comment_text = content_service.generate_comment(detail)
            else:
                comment_text = None
        
        async def do_interact():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 调试：打印浏览器当前状态
            current_url = client.page.url
            print(f"[DEBUG] 浏览器当前 URL: {current_url}")
            print(f"[DEBUG] 请求参数: note_id={note_id}, keyword={keyword}")
            
            # 检查是否需要导航到搜索结果页
            # 只有当不在搜索结果页时才导航，避免刷新导致结果变化
            is_on_search_page = "search_result" in current_url and keyword and keyword in current_url
            is_on_detail_page = "/explore/" in current_url
            
            if keyword and not is_on_search_page:
                # 如果在详情页，说明是连续互动后的状态，直接在当前详情页互动
                if is_on_detail_page and note_id in current_url:
                    print(f"[DEBUG] 已在目标笔记详情页，直接互动")
                else:
                    # 需要导航到搜索结果页
                    search_url = f"https://www.xiaohongshu.com/search_result?keyword={keyword}&source=web_search_result_notes"
                    print(f"[DEBUG] 导航到搜索结果页: {search_url}")
                    await client.page.goto(search_url, wait_until="networkidle", timeout=60000)
                    import asyncio
                    await asyncio.sleep(5)
                    print(f"[DEBUG] 导航后 URL: {client.page.url}")
            
            # 检查登录状态
            is_logged_in = await client.check_login()
            if not is_logged_in:
                return None, "请先登录"
            
            # 执行弹窗互动
            result = await client.interact_with_note_in_modal(
                note_id,
                like=like,
                collect=collect,
                comment=comment_text if comment_text else None,
                keyword=keyword
            )
            return result, None
        
        result, error = run_async(do_interact())
        
        if error:
            return jsonify({"success": False, "message": error})
        
        # 记录操作日志
        if like and result.get("like_success") and not result.get("already_liked"):
            action_service.log_action(note_id, "like", True)
        if collect and result.get("collect_success") and not result.get("already_collected"):
            action_service.log_action(note_id, "collect", True)
        if comment_text and result.get("comment"):
            action_service.log_action(note_id, "comment", True, {"content": comment_text})
        
        # 保存互动状态到搜索结果
        search_service = SearchService(config)
        interaction_state = {
            "liked": result.get("already_liked") or result.get("like_success", False),
            "collected": result.get("already_collected") or result.get("collect_success", False),
            "commented": bool(result.get("comment")),
        }
        search_service.update_note_interaction(note_id, interaction_state)
        
        return jsonify({
            "success": True,
            "data": result
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/search/batch-interact', methods=['POST'])
def batch_interact_in_modal():
    """批量弹窗互动"""
    global browser_started
    try:
        config = load_config()
        client = get_client()
        search_service = SearchService(config)
        action_service = ActionService(config)
        content_service = ContentService(config)
        
        # 获取要处理的笔记
        note_ids = request.json.get('note_ids', [])
        actions = request.json.get('actions', {})
        delay_range = request.json.get('delay_range', [5, 15])
        
        # 如果没有指定笔记 ID，获取所有未处理的笔记
        if not note_ids:
            unprocessed = search_service.get_unprocessed_notes()
            notes = unprocessed
        else:
            # 从搜索结果中获取指定的笔记
            all_results = search_service.get_results()
            notes = [n for n in all_results if n.get('id') in note_ids]
        
        if not notes:
            return jsonify({"success": True, "message": "没有待处理的笔记", "data": {"processed": 0}})
        
        like = actions.get('like', False)
        collect = actions.get('collect', False)
        comment_mode = actions.get('comment', '')
        
        async def do_batch_interact():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 检查登录状态
            is_logged_in = await client.check_login()
            if not is_logged_in:
                return None, "请先登录"
            
            results = []
            processed = 0
            failed = 0
            
            for i, note in enumerate(notes):
                note_id = note.get('id')
                note_keyword = note.get('keyword')  # 从笔记获取关键词
                if not note_id:
                    continue
                
                print(f"\n处理笔记 {i+1}/{len(notes)}: {note_id}")
                
                # 检查是否可以继续操作
                can_like = like and client.can_perform_action("like") and action_service.should_like()
                can_collect = collect and client.can_perform_action("collect") and action_service.should_collect()
                can_comment = comment_mode and client.can_perform_action("comment") and action_service.should_comment()
                
                if not (can_like or can_collect or can_comment):
                    print("已达到每日操作限制")
                    break
                
                # 确定评论内容
                comment_text = None
                if can_comment:
                    if comment_mode == 'auto' and content_service.is_available():
                        # 先获取详情生成评论
                        click_success = await client.click_note_card(note_id, keyword=note_keyword)
                        if click_success:
                            detail = await client.get_note_detail_from_modal()
                            await client.close_modal()
                            if detail:
                                comment_text = content_service.generate_comment(detail)
                    else:
                        comment_text = comment_mode
                
                # 执行弹窗互动
                result = await client.interact_with_note_in_modal(
                    note_id,
                    like=can_like,
                    collect=can_collect,
                    comment=comment_text,
                    simulate_reading=True,
                    keyword=note_keyword
                )
                
                results.append(result)
                
                if result.get("click_success"):
                    processed += 1
                    # 记录操作日志
                    if can_like and result.get("like"):
                        action_service.log_action(note_id, "like", True)
                    if can_collect and result.get("collect"):
                        action_service.log_action(note_id, "collect", True)
                    if comment_text and result.get("comment"):
                        action_service.log_action(note_id, "comment", True, {"content": comment_text})
                    # 标记为已处理
                    search_service.mark_as_processed(note_id, result)
                else:
                    failed += 1
                
                # 操作间隔
                import random
                delay = random.uniform(delay_range[0], delay_range[1])
                await asyncio.sleep(delay)
            
            return {
                "total": len(notes),
                "processed": processed,
                "failed": failed,
                "results": results
            }, None
        
        batch_result, error = run_async(do_batch_interact())
        
        if error:
            return jsonify({"success": False, "message": error})
        
        return jsonify({
            "success": True,
            "message": f"已处理 {batch_result['processed']} 篇笔记",
            "data": batch_result
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


# ==================== 统计 API ====================

@app.route('/api/stats', methods=['GET'])
def get_stats():
    """获取今日操作统计"""
    config = load_config()
    client = get_client()
    action_service = ActionService(config)
    
    daily_stats = client.get_daily_stats()
    action_stats = action_service.get_today_stats()
    
    # 获取限制配置
    limits = config.get("human_behavior", {})
    
    return jsonify({
        "success": True,
        "data": {
            "daily": daily_stats,
            "actions": action_stats,
            "limits": {
                "like": limits.get("daily_like_limit", 30),
                "collect": limits.get("daily_collect_limit", 20),
                "comment": limits.get("daily_comment_limit", 10)
            }
        }
    })


@app.route('/api/stats/summary', methods=['GET'])
def get_stats_summary():
    """获取操作汇总"""
    config = load_config()
    action_service = ActionService(config)
    summary = action_service.get_action_summary()
    return jsonify({"success": True, "data": summary})


# ==================== 调试 API ====================

@app.route('/api/debug/clicklike', methods=['POST'])
def debug_click_like():
    """调试：点击点赞按钮并观察变化"""
    global browser_started
    try:
        client = get_client()
        
        async def do_click():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 获取点击前的状态
            before = await client.page.evaluate('''() => {
                const el = document.querySelector('.engage-bar .like-wrapper') || document.querySelector('.like-wrapper');
                if (!el) return null;
                const svg = el.querySelector('svg');
                const computedStyle = svg ? window.getComputedStyle(svg) : null;
                return {
                    className: el.className,
                    svgFill: computedStyle ? computedStyle.fill : ''
                };
            }''')
            
            # 点击点赞按钮 - 先滚动到按钮位置，再点击
            click_success = False
            
            # 先滚动到按钮位置
            try:
                await client.page.evaluate('''() => {
                    const el = document.querySelector('.engage-bar .like-wrapper') || document.querySelector('.like-wrapper');
                    if (el) {
                        el.scrollIntoView({ behavior: 'instant', block: 'center' });
                    }
                }''')
                await asyncio.sleep(0.5)
            except Exception as e:
                print(f"Scroll failed: {e}")
            
            # 方法1: Playwright locator 点击
            try:
                locator = client.page.locator('.engage-bar .like-wrapper, .like-wrapper').first
                await locator.click(timeout=5000, force=False)
                print("Playwright locator click executed")
                click_success = True
            except Exception as e:
                print(f"Playwright click failed: {e}")
            
            # 方法2: 如果 Playwright 点击失败，尝试鼠标坐标点击
            if not click_success:
                try:
                    box = await client.page.evaluate('''() => {
                        const el = document.querySelector('.engage-bar .like-wrapper') || document.querySelector('.like-wrapper');
                        if (el) {
                            const rect = el.getBoundingClientRect();
                            return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
                        }
                        return null;
                    }''')
                    if box:
                        await client.page.mouse.click(box['x'], box['y'])
                        print(f"Mouse click at ({box['x']}, {box['y']})")
                        click_success = True
                except Exception as e:
                    print(f"Mouse click failed: {e}")
            
            await asyncio.sleep(2)
            
            # 获取点击后的状态
            after = await client.page.evaluate('''() => {
                const el = document.querySelector('.engage-bar .like-wrapper') || document.querySelector('.like-wrapper');
                if (!el) return null;
                const svg = el.querySelector('svg');
                const computedStyle = svg ? window.getComputedStyle(svg) : null;
                return {
                    className: el.className,
                    svgFill: computedStyle ? computedStyle.fill : ''
                };
            }''')
            
            return {
                "url": client.page.url,
                "before": before,
                "after": after
            }
        
        result = run_async(do_click())
        return jsonify({"success": True, "data": result})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route('/api/debug/likebtn', methods=['GET'])
def debug_like_button():
    """调试：详细检查点赞按钮状态"""
    global browser_started
    try:
        client = get_client()
        
        async def do_debug():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            # 详细检查点赞按钮
            result = await client.page.evaluate('''() => {
                const selectors = [
                    '.engage-bar .like-wrapper',
                    '.like-wrapper'
                ];
                
                const results = [];
                
                for (const selector of selectors) {
                    const el = document.querySelector(selector);
                    if (el) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 0 && rect.height > 0) {
                            // 检查 SVG 图标的 fill 颜色
                            const svg = el.querySelector('svg');
                            const use = svg ? svg.querySelector('use') : null;
                            const href = use ? use.getAttribute('xlink:href') : '';
                            
                            // 检查是否有红色样式
                            const computedStyle = svg ? window.getComputedStyle(svg) : null;
                            const fill = computedStyle ? computedStyle.fill : '';
                            
                            // 检查 count 元素的颜色
                            const countEl = el.querySelector('.count');
                            const countStyle = countEl ? window.getComputedStyle(countEl) : null;
                            const countColor = countStyle ? countStyle.color : '';
                            
                            results.push({
                                selector: selector,
                                className: el.className,
                                classList: Array.from(el.classList),
                                hasLikeActive: el.classList.contains('like-active'),
                                hasActive: el.classList.contains('active'),
                                hasLiked: el.classList.contains('liked'),
                                svgHref: href,
                                svgFill: fill,
                                countColor: countColor,
                                rect: { x: Math.round(rect.x), y: Math.round(rect.y), width: Math.round(rect.width), height: Math.round(rect.height) },
                                innerHTML: el.innerHTML.substring(0, 500)
                            });
                        }
                    }
                }
                
                return {
                    url: window.location.href,
                    title: document.title,
                    likeButtons: results
                };
            }''')
            
            return result
        
        result = run_async(do_debug())
        return jsonify({"success": True, "data": result})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route('/api/debug/page', methods=['GET'])
def debug_current_page():
    """获取当前浏览器页面的信息"""
    global browser_started
    try:
        client = get_client()
        
        async def do_debug():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            url = client.page.url
            title = await client.page.title()
            
            # 检查是否有互动按钮
            buttons = await client.page.evaluate("""() => {
                const likeBtn = document.querySelector('.like-wrapper');
                const collectBtn = document.querySelector('.collect-wrapper');
                return {
                    hasLikeBtn: !!likeBtn,
                    hasCollectBtn: !!collectBtn,
                    likeBtnClasses: likeBtn ? Array.from(likeBtn.classList) : [],
                    collectBtnClasses: collectBtn ? Array.from(collectBtn.classList) : []
                };
            }""")
            
            return {
                "url": url,
                "title": title,
                "buttons": buttons
            }
        
        result = run_async(do_debug())
        return jsonify({"success": True, "data": result})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/debug/dom', methods=['POST'])
def debug_dom():
    """调试：获取页面上点赞/收藏按钮的 DOM 结构"""
    global browser_started
    try:
        req_json = request.json or {}
        note_id = req_json.get('note_id')
        keyword = req_json.get('keyword', '')
        
        client = get_client()
        
        async def do_debug():
            global browser_started
            if not browser_started or client.context is None or client.page is None:
                await client.start()
                browser_started = True
            
            result = {"steps": []}
            
            # 导航到搜索结果
            if keyword:
                search_url = f"https://www.xiaohongshu.com/search_result?keyword={keyword}&source=web_search_result_notes"
                try:
                    await client.page.goto(search_url, wait_until="networkidle", timeout=60000)
                    result["steps"].append(f"导航到: {search_url}")
                except Exception as e:
                    result["steps"].append(f"导航超时: {str(e)[:50]}")
                await asyncio.sleep(5)
            
            result["url_before_click"] = client.page.url
            
            # 检查页面状态
            page_status = await client.page.evaluate('''() => {
                // 检查是否需要登录
                const loginModal = document.querySelector('.login-container, [class*="login-modal"]');
                const loginText = document.body.innerText.includes('登录后查看');
                
                // 检查搜索结果区域
                const feedsPage = document.querySelector('.feeds-page, [class*="search-result"]');
                const sections = document.querySelectorAll('section');
                
                // 获取页面标题和主要内容
                const title = document.title;
                const bodyText = document.body.innerText.substring(0, 500);
                
                return {
                    hasLoginModal: !!loginModal,
                    hasLoginText: loginText,
                    hasFeedsPage: !!feedsPage,
                    sectionCount: sections.length,
                    title: title,
                    bodyTextSample: bodyText.substring(0, 200)
                };
            }''')
            result["page_status"] = page_status
            
            # 查找搜索结果卡片 - 使用多种选择器
            cards_info = await client.page.evaluate('''() => {
                const cards = [];
                
                // 方法1: section a 选择器
                const sections = document.querySelectorAll('section a');
                sections.forEach(s => {
                    const href = s.getAttribute('href') || '';
                    const rect = s.getBoundingClientRect();
                    if (rect.width > 50 && rect.height > 50 && cards.length < 20) {
                        cards.push({
                            href: href,
                            selector: 'section a',
                            rect: { x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height) }
                        });
                    }
                });
                
                // 方法2: 直接查找所有包含 /explore/ 的链接
                const exploreLinks = document.querySelectorAll('a[href*="/explore/"]');
                exploreLinks.forEach(s => {
                    const href = s.getAttribute('href') || '';
                    const rect = s.getBoundingClientRect();
                    if (rect.width > 20 && rect.height > 20 && cards.length < 40) {
                        // 避免重复
                        if (!cards.find(c => c.href === href)) {
                            cards.push({
                                href: href,
                                selector: 'a[href*="/explore/"]',
                                rect: { x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height) }
                            });
                        }
                    }
                });
                
                return cards;
            }''')
            result["cards_found"] = len(cards_info)
            result["cards_sample"] = cards_info[:5]
            
            # 检查目标卡片
            target_card = None
            for card in cards_info:
                if note_id and note_id in card.get('href', ''):
                    target_card = card
                    break
            result["target_card"] = target_card
            
            # 尝试点击卡片
            if target_card:
                result["steps"].append(f"目标卡片: {target_card['href']}")
                try:
                    locator = client.page.locator(f'a[href*="{note_id}"] >> visible=true').first
                    await locator.click(timeout=10000)
                    result["steps"].append("Playwright locator 点击成功")
                    await asyncio.sleep(3)
                except Exception as e:
                    result["steps"].append(f"Playwright 点击失败: {str(e)[:50]}")
            else:
                result["steps"].append(f"未找到包含 {(note_id or "")[:12]}... 的卡片")
            
            result["url_after_click"] = client.page.url
            
            # 获取页面上的互动按钮
            dom_info = await client.page.evaluate('''() => {
                function getBtnInfo(selector) {
                    const el = document.querySelector(selector);
                    if (!el) return null;
                    const rect = el.getBoundingClientRect();
                    return {
                        selector: selector,
                        className: el.className,
                        classList: Array.from(el.classList),
                        rect: { x: Math.round(rect.x), y: Math.round(rect.y), width: Math.round(rect.width), height: Math.round(rect.height) },
                        hasLikeActive: el.classList.contains('like-active'),
                        hasActive: el.classList.contains('active')
                    };
                }
                
                const likeSelectors = ['.engage-bar .like-wrapper', '.like-wrapper'];
                const collectSelectors = ['.engage-bar .collect-wrapper', '.collect-wrapper'];
                
                return {
                    likeButtons: likeSelectors.map(s => getBtnInfo(s)).filter(Boolean),
                    collectButtons: collectSelectors.map(s => getBtnInfo(s)).filter(Boolean)
                };
            }''')
            result["buttons"] = dom_info
            
            return result
        
        result = run_async(do_debug())
        return jsonify({"success": True, "data": result})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})
# ==================== 应用入口 ====================

if __name__ == '__main__':
    print("=" * 50)
    print("小红书 AI 助手")
    print("=" * 50)
    print("访问地址: http://localhost:5001")
    print("=" * 50)
    
    app.run(host='0.0.0.0', port=5001, debug=False, use_reloader=False)
