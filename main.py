"""
Main CLI Entrypoint for Guide Document Creator
Automated User-Guide Content Factory (Docs, Slides, Videos)
"""
import os
import sys
import json
import time
import asyncio
from pathlib import Path
from typing import Optional, List

# Khắc phục lỗi ConnectionResetError [WinError 10054] do ProactorEventLoop trên Windows khi client đóng tab/kết nối đột ngột
if sys.platform == "win32":
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except Exception:
        pass
import typer
from rich.console import Console
from rich.panel import Panel

from config.settings import settings
from src.pipeline.orchestrator import GuidePipeline

app = typer.Typer(
    name="guide-creator",
    help="Hệ thống tự động hóa khảo sát website và sản xuất tài liệu hướng dẫn người dùng (DOCX, Slides 16:9, Video MP4).",
    add_completion=False,
)
console = Console()


@app.command("run-scenario")
def run_scenario(
    scenario: Path = typer.Option(..., "--scenario", "-s", help="Đường dẫn tới file kịch bản JSON"),
    lang: str = typer.Option("both", "--lang", "-l", help="Ngôn ngữ xuất: 'vi', 'en', hoặc 'both'"),
    video: bool = typer.Option(True, "--video/--no-video", help="Bật/tắt việc tạo video thuyết minh MP4"),
    headless: bool = typer.Option(True, "--headless/--no-headless", help="Chạy trình duyệt ngầm (headless) hoặc hiện giao diện"),
    cleanup: bool = typer.Option(False, "--cleanup", help="Tự động dọn dẹp các tệp âm thanh trung gian sau khi hoàn tất"),
):
    """Thực thi một kịch bản thao tác có sẵn từ file JSON và sản xuất trọn bộ tài liệu."""
    if not scenario.exists():
        console.print(f"[bold red]❌ File kịch bản không tồn tại: {scenario}[/bold red]")
        raise typer.Exit(1)

    try:
        with open(scenario, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        console.print(f"[bold red]❌ Lỗi đọc file JSON: {e}[/bold red]")
        raise typer.Exit(1)

    # Xử lý ngôn ngữ
    if lang.lower() == "vi":
        languages = ["vi"]
    elif lang.lower() == "en":
        languages = ["en"]
    else:
        languages = ["vi", "en"]

    pipeline = GuidePipeline(headless=headless)
    asyncio.run(
        pipeline.run_scenario_pipeline(
            scenario_data=data,
            languages=languages,
            generate_video=video,
            cleanup_temp=cleanup,
        )
    )


@app.command("auto-guide")
def auto_guide(
    url: str = typer.Option(..., "--url", "-u", help="URL website cần tạo hướng dẫn"),
    goal: str = typer.Option(..., "--goal", "-g", help="Mục tiêu hướng dẫn (ví dụ: 'Đăng nhập và tìm kiếm sản phẩm')"),
    notes: Optional[str] = typer.Option(None, "--notes", "-n", help="Ghi chú / chỉ đạo nghiệp vụ chi tiết"),
    user: Optional[str] = typer.Option(None, "--user", help="Tài khoản đăng nhập (nếu có)"),
    password: Optional[str] = typer.Option(None, "--password", help="Mật khẩu đăng nhập (nếu có)"),
    lang: str = typer.Option("both", "--lang", "-l", help="Ngôn ngữ xuất: 'vi', 'en', hoặc 'both'"),
    video: bool = typer.Option(True, "--video/--no-video", help="Bật/tắt việc tạo video thuyết minh MP4"),
    two_pass: bool = typer.Option(True, "--two-pass/--single-pass", help="Sử dụng kiến trúc AI 2 lượt (Scout -> Producer)"),
    headless: bool = typer.Option(True, "--headless/--no-headless", help="Chạy trình duyệt ngầm (headless)"),
):
    """Khảo sát thực tế website -> AI tự lập kế hoạch -> Thực thi và sản xuất tài liệu."""
    languages = ["vi"] if lang == "vi" else (["en"] if lang == "en" else ["vi", "en"])
    creds = {"username": user, "password": password} if (user or password) else None

    pipeline = GuidePipeline(headless=headless)
    if two_pass:
        asyncio.run(
            pipeline.run_autonomous_flow(
                url=url,
                goal=goal,
                credentials=creds,
                languages=languages,
                generate_video=video,
                user_notes=notes,
                enable_two_pass=True,
            )
        )
    else:
        asyncio.run(
            pipeline.run_autonomous_guide(
                url=url,
                user_goal=goal,
                credentials=creds,
                languages=languages,
                generate_video=video,
            )
        )


@app.command("survey")
def survey_only(
    url: str = typer.Option(..., "--url", "-u", help="URL website cần khảo sát"),
    user: Optional[str] = typer.Option(None, "--user", help="Tài khoản đăng nhập"),
    password: Optional[str] = typer.Option(None, "--password", help="Mật khẩu đăng nhập"),
    headless: bool = typer.Option(True, "--headless/--no-headless", help="Chạy trình duyệt ngầm"),
):
    """Chỉ thực hiện khảo sát địa hình giao diện thực tế (UI Reconnaissance) và xuất báo cáo."""
    from src.browser.crawler import UIReconnaissance

    crawler = UIReconnaissance(headless=headless)
    creds = {"username": user, "password": password} if (user or password) else None

    async def _do_survey():
        report = await crawler.survey_url(url, login_credentials=creds)
        report_file = settings.output_dir / "recon" / "recon_report.json"
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(report.model_dump_json(indent=2))
        console.print(f"\n[bold green]✅ Báo cáo khảo sát đã được lưu vào:[/bold green] {report_file}")

    asyncio.run(_do_survey())


@app.command("demo")
def run_demo(
    video: bool = typer.Option(True, "--video/--no-video", help="Bật/tắt việc tạo video thuyết minh MP4"),
    lang: str = typer.Option("both", "--lang", "-l", help="Ngôn ngữ xuất: 'vi', 'en', hoặc 'both'"),
):
    """Chạy ngay một kịch bản demo hoàn chỉnh không cần kết nối mạng bên ngoài."""
    demo_html = Path(__file__).resolve().parent / "examples" / "demo_app.html"
    scenario_path = Path(__file__).resolve().parent / "examples" / "demo_scenario.json"

    with open(scenario_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Sử dụng file URI chuẩn cho browser
    data["url"] = demo_html.as_uri()

    languages = ["vi"] if lang == "vi" else (["en"] if lang == "en" else ["vi", "en"])
    pipeline = GuidePipeline(headless=True)
    asyncio.run(
        pipeline.run_scenario_pipeline(
            scenario_data=data,
            languages=languages,
            generate_video=video,
            cleanup_temp=False,
        )
    )


def _free_port_if_in_use(port: int = 8000):
    """Tự động kiểm tra và giải phóng cổng trên Windows nếu có tiến trình cũ đang chiếm dụng"""
    if sys.platform != "win32":
        return
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        in_use = s.connect_ex(("127.0.0.1", port)) == 0
    if in_use:
        try:
            import subprocess
            res = subprocess.run(f"netstat -ano | findstr :{port}", shell=True, capture_output=True, text=True)
            for line in res.stdout.strip().splitlines():
                if "LISTENING" in line:
                    parts = line.strip().split()
                    pid = parts[-1]
                    if pid.isdigit() and int(pid) != os.getpid():
                        console.print(f"[yellow]⚠️ Cổng {port} đang bị chiếm bởi PID {pid}. Đang tự động giải phóng...[/yellow]")
                        subprocess.run(f"taskkill /F /PID {pid}", shell=True, capture_output=True)
        except Exception:
            pass


@app.command("web")
def run_web(
    host: str = typer.Option("127.0.0.1", "--host", "-h", help="Host lắng nghe của Web Server"),
    port: int = typer.Option(8000, "--port", "-p", help="Cổng lắng nghe của Web Server"),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="Tự động mở trình duyệt"),
):
    """Khởi chạy giao diện Web trực quan (Studio Dashboard) trên trình duyệt."""
    import uvicorn
    import webbrowser

    # Tự động giải phóng cổng 8000 nếu có tiến trình cũ bị treo ngầm
    _free_port_if_in_use(port)

    console.print(Panel.fit(
        f"[bold green]🚀 GUIDE CREATOR STUDIO ĐANG CHẠY[/bold green]\n\n"
        f"🌐 Truy cập giao diện trực quan tại: [bold underline cyan]http://{host}:{port}[/bold underline cyan]\n"
        f"✨ Thao tác kéo thả, tạo kịch bản, khảo sát địa hình DOM và xuất Word/Slide/Video trực quan.",
        border_style="green"
    ))

    if open_browser:
        import threading
        browse_host = "127.0.0.1" if host == "0.0.0.0" else host

        def _delayed_open():
            time.sleep(1.2)
            webbrowser.open(f"http://{browse_host}:{port}")

        threading.Thread(target=_delayed_open, daemon=True).start()

    uvicorn.run("src.web.app:app", host=host, port=port, reload=False)


@app.command("ui")
def run_ui(
    host: str = typer.Option("127.0.0.1", "--host", "-h", help="Host"),
    port: int = typer.Option(8000, "--port", "-p", help="Port"),
):
    """Bí danh (alias) của lệnh 'web'."""
    run_web(host=host, port=port, open_browser=True)


if __name__ == "__main__":
    app()
