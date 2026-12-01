"""
Interactive Visual Recorder (Trình ghi thao tác trực quan theo phong cách Tango / Scribe)
Cho phép người dùng mở trình duyệt thật và thao tác tự do (kể cả đăng nhập OpenID SSO, click bất kỳ đâu).
Hệ thống ngầm tự động ghi nhận mọi cú click, tọa độ bounding box và ảnh chụp màn hình tương ứng.
"""
import asyncio
import time
from pathlib import Path
from typing import Optional, List, Dict, Any
from playwright.async_api import async_playwright, Browser, Page, BrowserContext
from rich.console import Console

from config.settings import settings
from src.ai.schemas import RecordedAction, BoundingBox
from src.browser.base import launch_browser, safe_screenshot, sanitize_action_input

console = Console()


class InteractiveRecorder:
    """Smart recorder listening to real user interactions in a live browser"""

    def __init__(self):
        self.output_raw_dir = settings.output_dir / "raw_screenshots"
        self.output_raw_dir.mkdir(parents=True, exist_ok=True)
        self.recorded_actions: List[RecordedAction] = []
        self.is_recording = False
        self._step_counter = 0
        self._run_tag = ""

    async def _safe_screenshot(self, page: Page, path: str, max_retries: int = 4, delay: float = 0.8) -> bool:
        return await safe_screenshot(page, path, max_retries=max_retries, delay=delay)

    async def start_recording_session(
        self,
        initial_url: str = "https://learn.pythaverse.space",
        run_tag: str = "",
    ) -> List[RecordedAction]:
        """
        Mở cửa sổ trình duyệt thực tế để người dùng thao tác tự do.
        Tự động ghi lại từng cú click và thay đổi ô nhập mà không cần cấu hình kỹ thuật.
        """
        self.recorded_actions = []
        self._step_counter = 0
        self._run_tag = run_tag or f"rec_{int(time.time())}"
        self.is_recording = True

        console.print("\n[bold magenta]🎥 [Interactive Recorder][/bold magenta] Đang mở trình duyệt tương tác...")
        console.print("[dim]Hãy thao tác bình thường trên trang web. Hệ thống sẽ tự động ghi lại từng bước.[/dim]\n")

        async with async_playwright() as p:
            # Kiểm tra GUI & mở trình duyệt có giao diện (headless=False)
            browser = await launch_browser(p, headless=False)

            context = await browser.new_context(
                viewport={"width": settings.viewport_width, "height": settings.viewport_height}
            )

            # Đăng ký hàm nhận sự kiện từ JavaScript trên trang web
            async def on_user_interaction(source, event_data):
                if not self.is_recording:
                    return
                await self._handle_client_event(source["page"], event_data)

            await context.expose_binding("recordGuideAction", on_user_interaction)

            # Inject script ghi nhận sự kiện trên mọi trang (kể cả redirect OpenID)
            inject_js = """
            (() => {
                let lastClickTime = 0;
                document.addEventListener('click', (e) => {
                    const now = Date.now();
                    if (now - lastClickTime < 500) return; // Debounce
                    lastClickTime = now;

                    const target = e.target.closest('button, a, input, select, textarea, [role="button"]') || e.target;
                    const rect = target.getBoundingClientRect();
                    const text = (target.innerText || target.value || target.placeholder || target.getAttribute('aria-label') || '').trim();

                    let sel = target.tagName.toLowerCase();
                    if (target.id) sel += '#' + target.id;
                    else if (target.className && typeof target.className === 'string') {
                        const c = target.className.trim().split(/\\s+/)[0];
                        if (c && !c.includes(':')) sel += '.' + c;
                    }

                    window.recordGuideAction({
                        action_type: 'click',
                        text: text.substring(0, 100),
                        selector: sel,
                        bounding_box: {
                            x: Math.round(rect.left),
                            y: Math.round(rect.top),
                            w: Math.round(rect.width),
                            h: Math.round(rect.height)
                        }
                    });
                }, true);

                document.addEventListener('change', (e) => {
                    const target = e.target;
                    if (target.tagName.toLowerCase() === 'input' || target.tagName.toLowerCase() === 'textarea') {
                        const rect = target.getBoundingClientRect();
                        const val = target.type === 'password' ? '••••••••' : target.value;
                        const label = target.placeholder || target.name || target.id || 'ô nhập';

                        window.recordGuideAction({
                            action_type: 'fill',
                            text: label,
                            value: val,
                            selector: target.tagName.toLowerCase() + (target.id ? '#' + target.id : ''),
                            bounding_box: {
                                x: Math.round(rect.left),
                                y: Math.round(rect.top),
                                w: Math.round(rect.width),
                                h: Math.round(rect.height)
                            }
                        });
                    }
                }, true);
            })();
            """
            await context.add_init_script(inject_js)

            page = await context.new_page()

            # Chụp bước đầu tiên: Mở URL
            self._step_counter += 1
            await page.goto(initial_url, wait_until="domcontentloaded")
            await asyncio.sleep(1.0)

            raw_path_init = str(self.output_raw_dir / f"{self._run_tag}_step_{self._step_counter:02d}_raw.png")
            await self._safe_screenshot(page, raw_path_init)
            self.recorded_actions.append(
                RecordedAction(
                    step_number=self._step_counter,
                    action_type="navigate",
                    selector=initial_url,
                    input_value=initial_url,
                    element_text=f"Truy cập {await page.title() or initial_url}",
                    bounding_box=None,
                    raw_screenshot_path=raw_path_init,
                    timestamp=time.time(),
                    page_title=await page.title() or "",
                    page_url=page.url,
                    step_role="navigate",
                )
            )
            console.print(f"✔️ Đã ghi nhận Bước 1: Mở {initial_url}")

            # Giữ phiên ghi cho đến khi người dùng đóng trình duyệt
            console.print("[yellow]💡 Gợi ý: Hãy thao tác trên trình duyệt. Khi hoàn thành, chỉ cần ĐÓNG CỬA SỔ TRÌNH DUYỆT lại.[/yellow]")
            while browser.is_connected() and len(context.pages) > 0:
                await asyncio.sleep(0.5)

            console.print(f"\n[green]✅ Đã hoàn tất phiên ghi thao tác. Thu thập được {len(self.recorded_actions)} bước.[/green]")

        return self.recorded_actions

    async def _handle_client_event(self, page: Page, event_data: Dict[str, Any]):
        """Xử lý sự kiện gửi từ client trong lúc người dùng thao tác"""
        self._step_counter += 1
        bbox_data = event_data.get("bounding_box")
        bbox = BoundingBox(
            x=bbox_data["x"],
            y=bbox_data["y"],
            w=bbox_data["w"],
            h=bbox_data["h"]
        ) if bbox_data else None

        raw_path = str(self.output_raw_dir / f"{self._run_tag}_step_{self._step_counter:02d}_raw.png")
        await self._safe_screenshot(page, raw_path)

        act_type = event_data.get("action_type", "click")
        sel = event_data.get("selector")
        txt = event_data.get("text") or sel or "Phần tử"
        sanitized_val, detected_role = sanitize_action_input(
            action_type=act_type,
            selector=sel,
            label_or_text=txt,
            value=event_data.get("value"),
            page_url=page.url,
        )

        action_rec = RecordedAction(
            step_number=self._step_counter,
            action_type=act_type,
            selector=sel,
            input_value=sanitized_val,
            element_text=txt,
            bounding_box=bbox,
            raw_screenshot_path=raw_path,
            timestamp=time.time(),
            page_title=await page.title() or "",
            page_url=page.url,
            step_role=detected_role,  # type: ignore
        )
        self.recorded_actions.append(action_rec)
        console.print(f"  📸 Đã tự động ghi nhận Bước {self._step_counter}: [{action_rec.action_type.upper()}] {action_rec.element_text}")
