"""
Pipeline Orchestrator
Điều phối toàn bộ quy trình từ Khảo sát địa hình -> Thực thi kịch bản -> Phân tích AI -> Highlight ảnh -> Sản xuất tài liệu & video.
Hoàn toàn bất đồng bộ (non-blocking) trên Event Loop và hỗ trợ cập nhật tiến độ thời gian thực (on_progress).
"""
import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any, Callable
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from config.settings import settings
from src.ai.schemas import (
    GuideBook,
    ProcessedStep,
    RecordedAction,
    BilingualText,
    ReconReport,
)
from src.browser.crawler import UIReconnaissance
from src.browser.executor import BrowserExecutor
from src.browser.autonomous import AutonomousFlowAgent
from src.browser.recorder import InteractiveRecorder
from src.ai.gemini_client import GeminiAnalyzer
from src.visual.annotator import VisualAnnotator
from src.generators.docx_gen import DocumentGenerator
from src.generators.pptx_gen import SlideGenerator
from src.generators.video_gen import VideoGenerator

console = Console()


class GuidePipeline:
    """Master Pipeline orchestrating the automated creation of user guides"""

    def __init__(
        self,
        headless: Optional[bool] = None,
        on_progress: Optional[Callable[[str], None]] = None,
    ):
        settings.ensure_directories()
        self.headless = settings.headless if headless is None else headless
        self.on_progress = on_progress
        self.crawler = UIReconnaissance(headless=self.headless)
        self.executor = BrowserExecutor(headless=self.headless)
        self.auto_agent = AutonomousFlowAgent(headless=self.headless)
        self.recorder = InteractiveRecorder()
        self.analyzer = GeminiAnalyzer()
        self.annotator = VisualAnnotator()
        self.doc_gen = DocumentGenerator()
        self.slide_gen = SlideGenerator()
        self.video_gen = VideoGenerator()

    def _emit(self, msg: str):
        if self.on_progress:
            try:
                self.on_progress(msg)
            except Exception:
                pass

    async def run_scenario_pipeline(
        self,
        scenario_data: Dict[str, Any],
        languages: Optional[List[str]] = None,
        generate_video: bool = True,
        cleanup_temp: bool = False,
    ) -> Dict[str, Any]:
        """
        Quy trình chuẩn thực hiện kịch bản JSON:
        1. Khảo sát địa hình trang web mục tiêu
        2. Tự động tương tác và ghi nhận log + screenshot + bounding box (ẩn thông tin nhạy cảm)
        3. Hợp nhất qua _process_actions_to_artifacts để phân tích AI, vẽ Spotlight & xuất DOCX, PPTX, MP4
        """
        languages = languages or ["vi", "en"]
        start_time = time.time()
        gid = f"guide_{int(start_time)}"

        title_vi = scenario_data.get("title_vi") or scenario_data.get("title", "Hướng dẫn sử dụng hệ thống")
        title_en = scenario_data.get("title_en", "System User Guide")
        summary_vi = scenario_data.get("summary_vi") or scenario_data.get("summary", "Tài liệu hướng dẫn thao tác chi tiết.")
        summary_en = scenario_data.get("summary_en", "Step-by-step practical guide.")
        target_url = scenario_data.get("url") or scenario_data.get("initial_url", "")
        steps_cfg = scenario_data.get("steps", [])

        console.print(Panel.fit(
            f"[bold yellow]🎯 BẮT ĐẦU QUY TRÌNH TẠO HƯỚNG DẪN KỊCH BẢN[/bold yellow]\n"
            f"[bold]Mã phiên:[/bold] {gid}\n"
            f"[bold]Tiêu đề:[/bold] {title_vi} / {title_en}\n"
            f"[bold]URL:[/bold] {target_url}\n"
            f"[bold]Số bước cấu hình:[/bold] {len(steps_cfg)}\n"
            f"[bold]Ngôn ngữ xuất:[/bold] {', '.join(languages).upper()}\n"
            f"[bold]Tạo video thuyết minh:[/bold] {'Có' if generate_video else 'Không'}",
            border_style="cyan"
        ))

        recon_report: Optional[ReconReport] = None
        if target_url:
            self._emit(f"Giai đoạn 1: Đang khảo sát địa hình giao diện {target_url}...")
            console.print("\n[bold cyan]📍 Giai đoạn 1: Khảo sát địa hình giao diện thực tế...[/bold cyan]")
            try:
                recon_report = await self.crawler.survey_url(
                    url=target_url,
                    login_credentials=scenario_data.get("credentials")
                )
            except Exception as e:
                console.print(f"[yellow]⚠️ Khảo sát gặp lỗi (sẽ tiếp tục thực thi kịch bản): {e}[/yellow]")

        self._emit(f"Giai đoạn 2: Đang tự động thao tác {len(steps_cfg)} bước kịch bản trên trình duyệt...")
        console.print("\n[bold cyan]📍 Giai đoạn 2: Tự động thao tác trên trình duyệt và ghi nhận tọa độ...[/bold cyan]")
        recorded_actions = await self.executor.execute_scenario(
            scenario_steps=steps_cfg,
            initial_url=target_url,
            run_tag=gid,
        )

        if not recorded_actions:
            raise RuntimeError("Không có hành động nào được ghi nhận thành công từ trình duyệt.")

        result = await self._process_actions_to_artifacts(
            recorded_actions=recorded_actions,
            title_vi=title_vi,
            title_en=title_en,
            summary_vi=summary_vi,
            summary_en=summary_en,
            target_url=target_url or "Web Application",
            languages=languages,
            generate_video=generate_video,
            start_time=start_time,
            goal=title_vi,
            gid=gid,
            recon_report=recon_report,
        )

        if cleanup_temp:
            self._cleanup_temp_assets(gid=gid)

        return result

    async def run_autonomous_guide(
        self,
        url: str,
        user_goal: str,
        credentials: Optional[Dict[str, str]] = None,
        languages: Optional[List[str]] = None,
        generate_video: bool = True
    ) -> Dict[str, Any]:
        """
        Quy trình CLI tự động theo Mục tiêu:
        Khảo sát địa hình -> Gemini lập kế hoạch thực tế -> Chạy kịch bản
        """
        languages = languages or ["vi", "en"]
        self._emit(f"Đang khảo sát địa hình website {url}...")
        console.print(f"[bold cyan]🔍 Bắt đầu khảo sát địa hình website:[/bold cyan] {url}")
        recon = await self.crawler.survey_url(url, login_credentials=credentials)

        self._emit(f"Gemini đang lập kế hoạch thao tác cho mục tiêu: '{user_goal}'...")
        console.print(f"[bold cyan]🤖 Gemini đang lên kế hoạch thao tác cho mục tiêu:[/bold cyan] '{user_goal}'")
        planned_steps = await self.analyzer.aplan_steps_from_recon(recon, user_goal)

        console.print(f"📋 Kế hoạch gồm {len(planned_steps)} bước thao tác thực tế:")
        for idx, s in enumerate(planned_steps, start=1):
            console.print(f"   {idx}. [{s.get('action')}] {s.get('target')} - {s.get('label')}")

        scenario_data = {
            "title_vi": f"Hướng dẫn: {user_goal}",
            "title_en": f"Guide: {user_goal}",
            "summary_vi": f"Tài liệu hướng dẫn tự động thực hiện: {user_goal} trên {url}.",
            "summary_en": f"Automated walk-through guide for: {user_goal} on {url}.",
            "url": url,
            "credentials": credentials,
            "steps": planned_steps
        }

        return await self.run_scenario_pipeline(
            scenario_data=scenario_data,
            languages=languages,
            generate_video=generate_video
        )

    async def run_autonomous_flow(
        self,
        url: str,
        goal: str = "Đăng nhập hệ thống và xem tổng quan",
        credentials: Optional[Dict[str, str]] = None,
        languages: Optional[List[str]] = None,
        generate_video: bool = True,
        user_notes: Optional[str] = None,
        enable_two_pass: bool = True,
    ) -> Dict[str, Any]:
        """
        Quy trình AI Tự Động Hóa (Kiến trúc 2 lượt):
        Lượt 1 (Trinh Sát): đăng nhập, đi thực tế từng chức năng, đọc nội dung, chắp nối với
                            Mục tiêu + Ghi chú để AI lập Kịch bản.
        Lượt 2 (Viết Hướng Dẫn): bám Kịch bản để ghi hình, mỗi bước mang theo nội dung trang +
                            mục đích + ý cần thuyết minh để AI viết đầy đủ.
        """
        languages = languages or ["vi", "en"]
        start_time = time.time()
        gid = f"guide_{int(start_time)}"

        console.print(Panel.fit(
            f"[bold green]🌟 AI TỰ ĐỘNG HÓA 2 LƯỢT (Trinh Sát ➔ Viết Hướng Dẫn)[/bold green]\n"
            f"[bold]Mã phiên:[/bold] {gid}\n"
            f"[bold]Mục tiêu:[/bold] {goal}\n"
            f"[bold]URL ban đầu:[/bold] {url}\n"
            f"[bold]Ghi chú người dùng:[/bold] {user_notes or 'Không có'}\n"
            f"[bold]Ngôn ngữ:[/bold] {', '.join(languages).upper()}",
            border_style="green"
        ))

        k_map = None
        if enable_two_pass:
            try:
                k_map = await self.auto_agent.pioneer_scout(
                    url=url,
                    credentials=credentials,
                    goal=goal,
                    user_notes=user_notes,
                    run_tag=gid,
                    analyzer=self.analyzer,
                    on_progress=self._emit,
                )
            except Exception as e:
                console.print(f"[yellow]⚠️ Lượt 1 (Trinh Sát) gặp lỗi, Lượt 2 sẽ tự trinh sát: {e}[/yellow]")
                self._emit(f"Lượt 1 gặp cảnh báo ({e}), chuyển sang Lượt 2 tự trinh sát...")

        recorded_actions = await self.auto_agent.execute_autonomous_guide(
            url=url,
            goal=goal,
            credentials=credentials,
            user_notes=user_notes,
            knowledge_map=k_map,
            run_tag=gid,
            analyzer=self.analyzer,
            on_progress=self._emit,
        )

        if not recorded_actions:
            raise RuntimeError("Không thu thập được bước thao tác nào từ phiên ghi hình tự động.")

        plan = k_map.flow_plan if k_map else None
        title = plan.guide_title if plan and plan.guide_title else None
        overview = plan.overview if plan and plan.overview else None

        return await self._process_actions_to_artifacts(
            recorded_actions=recorded_actions,
            title_vi=title.vi if title else f"Hướng Dẫn {goal}",
            title_en=title.en if title else f"User Guide: {goal}",
            summary_vi=overview.vi if overview else f"Tài liệu hướng dẫn: {goal}.",
            summary_en=overview.en if overview else f"User guide: {goal}.",
            target_url=url,
            languages=languages,
            generate_video=generate_video,
            start_time=start_time,
            user_notes=user_notes,
            goal=goal,
            gid=gid,
            flow_plan=plan,
        )

    async def run_recorder_flow(
        self,
        initial_url: str = "https://learn.pythaverse.space",
        title_vi: str = "Hướng Dẫn Thao Tác Hệ Thống",
        title_en: str = "System Walkthrough Guide",
        languages: Optional[List[str]] = None,
        generate_video: bool = True
    ) -> Dict[str, Any]:
        """
        Quy trình Trợ Lý Ghi Hình Trực Quan (Tango / Scribe Style):
        Mở trình duyệt thật để người dùng click tự do, sau đó tự sinh DOCX, PPTX, Video.
        """
        languages = languages or ["vi", "en"]
        start_time = time.time()
        gid = f"guide_{int(start_time)}"
        self._emit(f"Đang mở trình duyệt tương tác tại {initial_url}. Hãy thao tác và đóng cửa sổ khi xong...")
        recorded_actions = await self.recorder.start_recording_session(initial_url, run_tag=gid)
        if not recorded_actions:
            raise RuntimeError("Không có thao tác nào được ghi nhận.")

        return await self._process_actions_to_artifacts(
            recorded_actions=recorded_actions,
            title_vi=title_vi,
            title_en=title_en,
            summary_vi=f"Tài liệu hướng dẫn thao tác ghi lại trên {initial_url}.",
            summary_en=f"Interactive recorded guide for {initial_url}.",
            target_url=initial_url,
            languages=languages,
            generate_video=generate_video,
            start_time=start_time,
            gid=gid,
        )

    async def _process_actions_to_artifacts(
        self,
        recorded_actions: List[RecordedAction],
        title_vi: str,
        title_en: str,
        summary_vi: str,
        summary_en: str,
        target_url: str,
        languages: List[str],
        generate_video: bool,
        start_time: float,
        user_notes: Optional[str] = None,
        goal: Optional[str] = None,
        gid: Optional[str] = None,
        flow_plan=None,
        recon_report: Optional[ReconReport] = None,
    ) -> Dict[str, Any]:
        """Quy trình hợp nhất biến RecordedAction -> ProcessedStep -> DOCX, PPTX, Video (non-blocking)"""
        gid = gid or f"guide_{int(time.time())}"
        total_steps = len(recorded_actions)
        processed_steps: List[ProcessedStep] = []
        fallback_steps: List[int] = []

        console.print("\n[bold cyan]📍 Đang viết nội dung từng bước (AI) & phủ hiệu ứng Spotlight...[/bold cyan]")
        prev_title: Optional[str] = None
        for i, action in enumerate(recorded_actions):
            nxt = recorded_actions[i + 1] if i + 1 < total_steps else None
            next_hint = f"{nxt.step_role or nxt.action_type}: {nxt.element_text}" if nxt else None
            step_label = action.element_text or action.selector or f"Bước {action.step_number}"
            console.print(f"  ⚡ Bước {action.step_number}/{total_steps}: [dim]{step_label}[/dim]")
            self._emit(f"AI đang phân tích & phủ Spotlight bước {action.step_number}/{total_steps}: {step_label}...")

            step_ai = await self.analyzer.aanalyze_step(
                action=action,
                total_steps=total_steps,
                guide_context=f"{title_vi} ({target_url})",
                user_notes=user_notes,
                goal=goal,
                prev_step_title=prev_title,
                next_step_hint=next_hint,
            )
            prev_title = step_ai.title.vi
            if step_ai.is_fallback:
                fallback_steps.append(action.step_number)

            annotated_img_path = await asyncio.to_thread(
                self.annotator.annotate_screenshot,
                raw_image_path=action.raw_screenshot_path,
                bounding_box=action.bounding_box,
                step_number=action.step_number,
                output_filename=f"{gid}_step_{action.step_number:02d}_highlighted.png",
                draw_spotlight=True,
                draw_badge=True,
                draw_cursor=action.step_role not in ("view", "expand", "navigate"),
            )

            processed_steps.append(ProcessedStep(
                step_number=action.step_number,
                raw_action=action,
                ai_content=step_ai,
                annotated_screenshot_path=annotated_img_path,
            ))

        if fallback_steps:
            warn_msg = (
                f"⚠️ {len(fallback_steps)}/{total_steps} bước dùng nội dung dự phòng "
                f"(bước: {fallback_steps}). Lỗi cuối: {self.analyzer.last_error}"
            )
            console.print(f"[bold red]{warn_msg}[/bold red]")
            self._emit(warn_msg)

        guidebook = GuideBook(
            guide_id=gid,
            title=BilingualText(vi=title_vi, en=title_en),
            summary=BilingualText(vi=summary_vi, en=summary_en),
            target_url=target_url,
            created_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
            user_goal=goal or title_vi,
            user_notes=user_notes,
            steps=processed_steps,
            recon_report=recon_report,
            languages=languages,
            ai_fallback_steps=fallback_steps,
            flow_plan=flow_plan,
        )

        console.print("\n[bold cyan]📍 Đang xuất bản tài liệu Word, Slide 16:9 & Video thuyết minh AI...[/bold cyan]")
        artifacts: Dict[str, str] = {}
        for lang in languages:
            self._emit(f"Đang xuất bản tài liệu Word (.docx), Markdown & Slide 16:9 (.pptx) [{lang.upper()}]...")
            artifacts[f"docx_{lang}"] = await asyncio.to_thread(self.doc_gen.generate_docx, guidebook, lang)
            artifacts[f"md_{lang}"] = await asyncio.to_thread(self.doc_gen.generate_markdown, guidebook, lang)
            artifacts[f"pptx_{lang}"] = await asyncio.to_thread(self.slide_gen.generate_pptx, guidebook, lang)

        if generate_video:
            for lang in languages:
                self._emit(f"Đang tổng hợp giọng đọc AI ({lang.upper()}) cho {total_steps} bước...")
                await self.video_gen.generate_speech_for_steps(guidebook, lang=lang, on_progress=self._emit)
                self._emit(f"Đang kết xuất Video MP4 Full HD ({lang.upper()})...")
                artifacts[f"video_{lang}"] = await asyncio.to_thread(self.video_gen.generate_video, guidebook, lang)

        guidebook.artifacts = artifacts

        # Lưu manifest JSON của Guide để giao diện Thư viện Thành phẩm hiển thị chi tiết ngữ cảnh
        try:
            guide_file = settings.output_dir / "guides" / f"{gid}.json"
            guide_file.parent.mkdir(parents=True, exist_ok=True)
            guide_file.write_text(guidebook.model_dump_json(indent=2), encoding="utf-8")
        except Exception as e:
            console.print(f"[yellow]⚠️ Lưu guide manifest: {e}[/yellow]")

        elapsed = time.time() - start_time
        console.print(f"\n[bold green]✨ HOÀN TẤT TRONG {elapsed:.1f} GIÂY![/bold green]")
        self._print_summary_table(artifacts)
        return {"guidebook": guidebook, "artifacts": artifacts, "elapsed_seconds": elapsed}

    def _cleanup_temp_assets(self, gid: Optional[str] = None):
        """Xóa các file audio tạm thời của phiên chỉ định (không ảnh hưởng tới các phiên hướng dẫn khác)"""
        console.print("[dim]🧹 Đang dọn dẹp tài nguyên âm thanh trung gian...[/dim]")
        pattern = f"{gid}_*.mp3" if gid else "*.mp3"
        for audio_file in (settings.output_dir / "audio").glob(pattern):
            try:
                audio_file.unlink()
            except Exception:
                pass

    def _print_summary_table(self, artifacts: Dict[str, str]):
        """In bảng thống kê các file thành phẩm đã được tạo"""
        table = Table(title="📁 DANH SÁCH FILE THÀNH PHẨM ĐÃ XUẤT", show_lines=True)
        table.add_column("Loại tài liệu", style="cyan", no_wrap=True)
        table.add_column("Đường dẫn file", style="green")

        for key, path_str in artifacts.items():
            table.add_row(key.upper(), path_str)

        console.print(table)
