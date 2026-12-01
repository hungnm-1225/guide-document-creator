"""
Shared Browser Lifecycle, Screenshot & Credential Sanitization Utilities
Tập trung toàn bộ logic khởi tạo trình duyệt đa nền tảng, chụp ảnh chống đứt gãy và làm sạch dữ liệu nhạy cảm.
"""
import asyncio
import os
import shutil
import sys
from typing import Optional, List, Tuple
from playwright.async_api import Browser, Page
from rich.console import Console

console = Console()

CHROMIUM_HARDENED_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-blink-features=AutomationControlled",
]

PASSWORD_KEYWORDS = ("pass", "pwd", "mật khẩu", "mat khau", "secret", "token", "api_key", "apikey", "otp", "pin")
USERNAME_KEYWORDS = ("username", "user_name", "userid", "tài khoản", "tai khoan", "tendangnhap", "login", "signin", "sign-in")


def has_display_environment() -> bool:
    """Kiểm tra hệ thống hiện tại có môi trường màn hình đồ họa (GUI Display) hay không"""
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _preferred_channels() -> List[Optional[str]]:
    """
    Xác định thứ tự kênh trình duyệt tối ưu theo hệ điều hành:
    - Trên Linux/Docker không có Chrome/Edge cài rời: dùng thẳng bundled Chromium (None) để tránh tốn thời gian lỗi.
    - Trên Windows/macOS: thử msedge -> chrome -> bundled Chromium.
    """
    explicit = os.environ.get("BROWSER_CHANNEL", "").strip()
    if explicit:
        return [explicit, None]

    if sys.platform.startswith("linux"):
        channels: List[Optional[str]] = []
        if shutil.which("microsoft-edge") or shutil.which("microsoft-edge-stable"):
            channels.append("msedge")
        if shutil.which("google-chrome") or shutil.which("google-chrome-stable"):
            channels.append("chrome")
        channels.append(None)
        return channels

    return ["msedge", "chrome", None]


async def launch_browser(p, headless: bool = True) -> Browser:
    """Khởi chạy trình duyệt Playwright tương thích tối đa cả Windows Desktop và Linux Docker"""
    if not headless and not has_display_environment():
        raise RuntimeError(
            "Máy chủ hiện tại chạy ở chế độ không màn hình (Headless Linux/Docker) nên không thể mở cửa sổ "
            "Trợ Lý Ghi Hình trực tiếp. Vui lòng dùng tab 'AI Tự Động Hóa 100%' hoặc chạy Recorder trên máy cá nhân."
        )

    last_error: Optional[Exception] = None
    for ch in _preferred_channels():
        try:
            kwargs = {
                "headless": headless,
                "args": list(CHROMIUM_HARDENED_ARGS),
            }
            if ch:
                kwargs["channel"] = ch
            return await p.chromium.launch(**kwargs)
        except Exception as e:
            last_error = e
            continue

    raise RuntimeError(f"Không thể khởi động trình duyệt: {last_error}")


async def safe_screenshot(page: Page, path: str, max_retries: int = 4, delay: float = 0.8) -> bool:
    """Chụp ảnh màn hình an toàn với cơ chế thử lại khi trang đang redirect / render"""
    for attempt in range(max_retries):
        try:
            if page.is_closed():
                return False
            await page.screenshot(path=path, timeout=6000)
            return True
        except Exception:
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=4000)
            except Exception:
                pass
            await asyncio.sleep(delay * (attempt + 1))

    console.print(f"[red]⚠️ Không chụp được ảnh màn hình: {path}[/red]")
    return False


def sanitize_action_input(
    action_type: str,
    selector: Optional[str],
    label_or_text: Optional[str],
    value: Optional[str],
    page_url: str = "",
) -> Tuple[Optional[str], Optional[str]]:
    """
    Sanitization by Default:
    Tự động che dấu mật khẩu & tài khoản đăng nhập trước khi lưu vào JSON hoặc gửi sang AI.
    Trả về (sanitized_value, detected_step_role).
    """
    if action_type == "navigate":
        return value, "navigate"

    haystack = f"{selector or ''} {label_or_text or ''}".lower()
    url_low = (page_url or "").lower()
    is_auth_page = any(k in url_low for k in ("login", "signin", "sign-in", "auth", "sso", "oidc", "eid."))

    if action_type == "fill" and value:
        if value == "••••••••" or value.startswith("[REDACTED"):
            role = "auth"
            return ("[REDACTED_PASSWORD]" if value == "••••••••" else value), role

        if any(k in haystack for k in PASSWORD_KEYWORDS):
            return "[REDACTED_PASSWORD]", "auth"

        if any(k in haystack for k in USERNAME_KEYWORDS) or (is_auth_page and "email" in haystack):
            return "[REDACTED_USERNAME]", "auth"

    if action_type == "click":
        if is_auth_page and any(k in haystack for k in ("submit", "login", "log in", "sign in", "đăng nhập", "tiếp tục", "next")):
            return value, "auth"

    return value, None
