"""
Chrome Cookie 提取器
从 Chrome 浏览器的 Cookies 数据库中提取指定域名的 Cookies
"""
import os
import sqlite3
import shutil
import tempfile
import json
from typing import List, Dict, Optional
from datetime import datetime

# macOS 上需要解密 Cookies
try:
    from Crypto.Cipher import AES
    from Crypto.Protocol.KDF import PBKDF2
    import keyring
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False


class ChromeCookieExtractor:
    """Chrome Cookie 提取器"""
    
    def __init__(self):
        """初始化"""
        self.chrome_cookie_path = os.path.expanduser(
            "~/Library/Application Support/Google/Chrome/Default/Cookies"
        )
        self.encryption_key = None
    
    def _get_encryption_key(self) -> Optional[bytes]:
        """获取 Chrome 的加密密钥（macOS）"""
        if not HAS_CRYPTO:
            return None
        
        try:
            # 从 Keychain 获取 Chrome 的加密密钥
            password = keyring.get_password("Chrome Safe Storage", "Chrome")
            if password:
                # 使用 PBKDF2 派生密钥
                self.encryption_key = PBKDF2(
                    password.encode('utf-8'),
                    b'saltysalt',
                    dkLen=16,
                    count=1003
                )
                return self.encryption_key
        except Exception as e:
            print(f"获取加密密钥失败: {e}")
        
        return None
    
    def _decrypt_cookie_value(self, encrypted_value: bytes) -> str:
        """解密 Cookie 值"""
        if not encrypted_value:
            return ""
        
        # 检查是否是加密的值（以 'v10' 或 'v11' 开头）
        if encrypted_value[:3] == b'v10' or encrypted_value[:3] == b'v11':
            if not self.encryption_key:
                self._get_encryption_key()
            
            if self.encryption_key:
                try:
                    # 去掉 'v10' 或 'v11' 前缀
                    encrypted_value = encrypted_value[3:]
                    
                    # 使用 AES-CBC 解密
                    iv = b' ' * 16
                    cipher = AES.new(self.encryption_key, AES.MODE_CBC, iv)
                    decrypted = cipher.decrypt(encrypted_value)
                    
                    # 去掉 PKCS7 填充
                    padding_len = decrypted[-1]
                    if isinstance(padding_len, int) and padding_len <= 16:
                        decrypted = decrypted[:-padding_len]
                    
                    # 解码并清理控制字符
                    result = decrypted.decode('utf-8', errors='ignore')
                    # 移除控制字符（ASCII 0-31，除了常见的空白字符）
                    result = ''.join(c for c in result if ord(c) >= 32 or c in '\t\n\r')
                    return result
                except Exception as e:
                    print(f"解密失败: {e}")
                    return ""
        
        # 如果不是加密的，直接返回
        try:
            result = encrypted_value.decode('utf-8', errors='ignore')
            # 移除控制字符
            result = ''.join(c for c in result if ord(c) >= 32 or c in '\t\n\r')
            return result
        except Exception:
            return ""
    
    def extract_cookies(self, domain: str = ".xiaohongshu.com") -> List[Dict]:
        """
        提取指定域名的 Cookies
        
        Args:
            domain: 域名（如 .xiaohongshu.com）
            
        Returns:
            Cookie 列表
        """
        cookies = []
        
        if not os.path.exists(self.chrome_cookie_path):
            print(f"Chrome Cookies 文件不存在: {self.chrome_cookie_path}")
            return cookies
        
        # 复制数据库文件（因为 Chrome 可能正在使用它）
        temp_dir = tempfile.mkdtemp()
        temp_db_path = os.path.join(temp_dir, "Cookies")
        
        try:
            shutil.copy2(self.chrome_cookie_path, temp_db_path)
            
            # 连接数据库
            conn = sqlite3.connect(temp_db_path)
            cursor = conn.cursor()
            
            # 查询 Cookies
            # Chrome 的 Cookies 表结构
            query = """
                SELECT host_key, name, value, encrypted_value, path, 
                       expires_utc, is_secure, is_httponly, samesite
                FROM cookies 
                WHERE host_key LIKE ?
            """
            
            cursor.execute(query, (f"%{domain}%",))
            rows = cursor.fetchall()
            
            for row in rows:
                host_key, name, value, encrypted_value, path, expires_utc, is_secure, is_httponly, samesite = row
                
                # 尝试解密值
                cookie_value = value
                if not cookie_value and encrypted_value:
                    cookie_value = self._decrypt_cookie_value(encrypted_value)
                
                if cookie_value:
                    cookies.append({
                        "name": name,
                        "value": cookie_value,
                        "domain": host_key,
                        "path": path or "/",
                        "secure": bool(is_secure),
                        "httpOnly": bool(is_httponly),
                        "sameSite": "Lax" if samesite == 1 else ("Strict" if samesite == 2 else "None")
                    })
            
            conn.close()
            
        except Exception as e:
            print(f"提取 Cookies 失败: {e}")
        finally:
            # 清理临时文件
            try:
                shutil.rmtree(temp_dir)
            except Exception:
                pass
        
        print(f"从 Chrome 提取到 {len(cookies)} 个 {domain} 的 Cookies")
        return cookies
    
    def save_cookies_as_storage_state(self, cookies: List[Dict], output_path: str) -> bool:
        """
        将 Cookies 保存为 Playwright storage_state 格式
        
        Args:
            cookies: Cookie 列表
            output_path: 输出文件路径
            
        Returns:
            是否成功
        """
        try:
            # 清理和验证 cookies
            valid_cookies = []
            for cookie in cookies:
                # 确保必要字段存在且有效
                if not cookie.get("name") or not cookie.get("value"):
                    continue
                
                # 清理 value 中的控制字符
                value = cookie.get("value", "")
                value = ''.join(c for c in value if ord(c) >= 32 or c in '\t\n\r')
                
                if not value:
                    continue
                
                # 构建有效的 cookie
                secure = cookie.get("secure", False)
                same_site = cookie.get("sameSite", "Lax")
                
                # sameSite 必须是有效值
                if same_site not in ["Strict", "Lax", "None"]:
                    same_site = "Lax"
                
                # sameSite=None 必须配合 secure=true
                if same_site == "None" and not secure:
                    same_site = "Lax"
                
                valid_cookie = {
                    "name": cookie["name"],
                    "value": value,
                    "domain": cookie.get("domain", ".xiaohongshu.com"),
                    "path": cookie.get("path", "/"),
                    "secure": secure,
                    "httpOnly": cookie.get("httpOnly", False),
                    "sameSite": same_site
                }
                
                valid_cookies.append(valid_cookie)
            
            storage_state = {
                "cookies": valid_cookies,
                "origins": []
            }
            
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(storage_state, f, ensure_ascii=False, indent=2)
            
            print(f"Cookies 已保存到: {output_path} ({len(valid_cookies)} 个有效 Cookie)")
            return True
            
        except Exception as e:
            print(f"保存 Cookies 失败: {e}")
            return False
    
    def extract_and_save(self, domain: str = ".xiaohongshu.com", output_path: str = None) -> Optional[str]:
        """
        提取并保存 Cookies
        
        Args:
            domain: 域名
            output_path: 输出路径（可选）
            
        Returns:
            保存的文件路径，失败返回 None
        """
        cookies = self.extract_cookies(domain)
        
        if not cookies:
            print("未找到任何 Cookies")
            return None
        
        if not output_path:
            # 默认保存到项目目录
            output_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "xhs_storage_state.json"
            )
        
        if self.save_cookies_as_storage_state(cookies, output_path):
            return output_path
        
        return None


def extract_xhs_cookies() -> Optional[str]:
    """
    提取小红书 Cookies 的便捷函数
    
    Returns:
        保存的文件路径
    """
    extractor = ChromeCookieExtractor()
    return extractor.extract_and_save()


if __name__ == "__main__":
    # 测试
    result = extract_xhs_cookies()
    if result:
        print(f"成功提取 Cookies 到: {result}")
    else:
        print("提取 Cookies 失败")
