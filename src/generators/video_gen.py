"""
Video Explainer Generator (OpenMontage & VieNeu-TTS / Edge-TTS)
Sản xuất video hướng dẫn người dùng chuyên nghiệp (MP4) 100% tự động:
1. Sinh giọng đọc thuyết minh AI bằng VieNeu-TTS hoặc Microsoft Edge-TTS (tiếng Việt & tiếng Anh).
2. Khớp thời lượng chính xác giữa giọng đọc và ảnh chụp màn hình highlight.
3. Thiết kế khung hình chuẩn OpenMontage với Font Unicode đa nền tảng (Windows + Linux/Docker):
   - Lower-third banner hiển thị số bước đúng ngôn ngữ (BƯỚC X / STEP X) + tiêu đề tự ngắt dòng
   - Thanh tiến trình (Step Progress Bar) sinh động
   - Intro title card và Outro card mượt mà
4. Xuất video MP4 tối ưu tốc độ cao (-preset veryfast -tune stillimage -pix_fmt yuv420p -movflags +faststart).
"""
import shutil
import asyncio
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Callable
import numpy as np
from PIL import Image, ImageDraw
import edge_tts
from moviepy import ImageClip, AudioFileClip, concatenate_videoclips
from rich.console import Console

from config.settings import settings
from src.ai.schemas import GuideBook
from src.visual.fonts import load_unicode_font, wrap_text_lines

console = Console()


class VieNeuTTSProvider:
    """VieNeu-TTS Provider (pnnbao97/VieNeu-TTS: Vietnamese on-device neural TTS)"""
    _engine = None
    _init_attempted = False

    @classmethod
    def get_engine(cls):
        if not cls._init_attempted:
            cls._init_attempted = True
            try:
                import sys
                from vieneu import Vieneu
                mode = getattr(settings, "vieneu_mode", "v3nano")
                console.print(f"[cyan]🦜 Đang khởi tạo mô hình VieNeu-TTS ({mode})...[/cyan]")

                class _SilentHFStderr:
                    def __init__(self, orig):
                        self.orig = orig
                    def write(self, s):
                        if "HF_TOKEN" in s or "unauthenticated requests" in s:
                            return
                        self.orig.write(s)
                    def flush(self):
                        self.orig.flush()

                old_stderr = sys.stderr
                try:
                    sys.stderr = _SilentHFStderr(old_stderr)
                    cls._engine = Vieneu(mode=mode)
                finally:
                    sys.stderr = old_stderr

                console.print("[green]✨ VieNeu-TTS đã khởi tạo thành công![/green]")
            except Exception as e:
                console.print(f"[yellow]⚠️ Chưa thể nạp VieNeu-TTS cục bộ ({e}). Tự động dùng Edge-TTS dự phòng.[/yellow]")
                cls._engine = None
        return cls._engine

    @classmethod
    def generate_audio(cls, text: str, output_path: str, voice: Optional[str] = None) -> bool:
        engine = cls.get_engine()
        if not engine:
            return False
        try:
            out_p = Path(output_path)
            wav_tmp = out_p.with_suffix(".wav")

            chosen_voice = voice or getattr(settings, "vieneu_voice", "Ái Hân")
            available_voices = list(engine._preset_voices.keys()) if hasattr(engine, "_preset_voices") else []
            if available_voices and chosen_voice not in available_voices:
                chosen_voice = "Ái Hân" if "Ái Hân" in available_voices else available_voices[0]

            audio = engine.infer(text=text, voice=chosen_voice)
            engine.save(audio, str(wav_tmp))

            if out_p.suffix.lower() == ".mp3":
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(wav_tmp), "-b:a", "192k", str(out_p)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                )
                try:
                    wav_tmp.unlink()
                except Exception:
                    pass
            elif str(wav_tmp) != str(out_p):
                wav_tmp.rename(out_p)
            return True
        except Exception as e:
            console.print(f"[yellow]⚠️ VieNeu-TTS gặp trục trặc ({e}), tự động chuyển sang Edge-TTS...[/yellow]")
            return False


class VideoGenerator:
    """Generates explainer video walkthroughs using VieNeu-TTS / Edge-TTS and MoviePy"""

    def __init__(self):
        self.output_dir = settings.output_dir / "videos"
        self.audio_dir = settings.output_dir / "audio"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)

    async def generate_speech_for_steps(
        self,
        guidebook: GuideBook,
        lang: str = "vi",
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> List[str]:
        """Tạo file mp3 thuyết minh cho từng bước bằng VieNeu-TTS (cho tiếng Việt) hoặc Edge-TTS"""
        engine_vi = getattr(settings, "tts_engine_vi", "vieneu")
        engine_label = f"VieNeu-TTS ({getattr(settings, 'vieneu_mode', 'v3nano')})" if (lang == "vi" and engine_vi == "vieneu") else "Edge-TTS"
        total = len(guidebook.steps)
        console.print(f"[cyan]🎙️ Đang tạo giọng đọc thuyết minh [{engine_label}] cho {total} bước...[/cyan]")

        audio_files: List[str] = []
        for step in guidebook.steps:
            raw_script = (
                step.ai_content.voiceover_script.vi
                if lang == "vi"
                else step.ai_content.voiceover_script.en
            )
            fallback_title = step.ai_content.title.vi if lang == "vi" else step.ai_content.title.en
            script_text = (raw_script or fallback_title or f"Step {step.step_number}").strip()

            filename = f"{guidebook.guide_id}_step_{step.step_number:02d}_{lang}.mp3"
            out_path = self.audio_dir / filename

            if on_progress:
                on_progress(f"Đang lồng tiếng AI ({lang.upper()}) bước {step.step_number}/{total}...")

            success = False
            if lang == "vi" and engine_vi == "vieneu":
                console.print(f"  [cyan]🦜 Đang tổng hợp giọng nói VieNeu-TTS bước {step.step_number}...[/cyan]")
                try:
                    success = await asyncio.to_thread(
                        VieNeuTTSProvider.generate_audio,
                        script_text,
                        str(out_path),
                    )
                    if success:
                        console.print(f"  [green]✔️ Đã lưu audio VieNeu-TTS bước {step.step_number}[/green]")
                except Exception as e:
                    console.print(f"  [yellow]⚠️ VieNeu-TTS lỗi: {e}, chuyển sang Edge-TTS[/yellow]")

            if not success:
                voice = settings.tts_voice_vi if lang == "vi" else settings.tts_voice_en
                console.print(f"  [cyan]🔊 Đang tổng hợp giọng nói Edge-TTS ({voice}) bước {step.step_number}...[/cyan]")
                for attempt in range(2):
                    try:
                        comm = edge_tts.Communicate(script_text, voice)
                        await comm.save(str(out_path))
                        success = True
                        console.print(f"  [green]✔️ Đã lưu audio Edge-TTS bước {step.step_number}[/green]")
                        break
                    except Exception as e:
                        if attempt == 0:
                            await asyncio.sleep(1.0)
                        else:
                            console.print(f"[red]❌ Lỗi tạo audio bước {step.step_number}: {e}[/red]")

            if success and out_path.exists() and out_path.stat().st_size > 100:
                audio_files.append(str(out_path))
                dur = 3.0
                aclip = None
                try:
                    aclip = AudioFileClip(str(out_path))
                    dur = float(aclip.duration)
                except Exception:
                    pass
                finally:
                    if aclip is not None:
                        try:
                            aclip.close()
                        except Exception:
                            pass

                if lang == "vi":
                    step.audio_path_vi = str(out_path)
                    step.audio_duration_vi = dur
                else:
                    step.audio_path_en = str(out_path)
                    step.audio_duration_en = dur
            else:
                audio_files.append("")

        console.print(f"[green]✅ Đã hoàn tất toàn bộ {len(audio_files)} file âm thanh thuyết minh.[/green]")
        return audio_files

    def generate_video(self, guidebook: GuideBook, lang: str = "vi") -> str:
        """Dựng và kết xuất video MP4 hoàn chỉnh (tối ưu tốc độ nén cho ảnh tĩnh và hỗ trợ streaming faststart)"""
        console.print(f"[bold magenta]🎬 [Video Generator][/bold magenta] Bắt đầu dựng video hướng dẫn ({lang.upper()})...")

        clips = []
        opened_audio_clips = []
        final_video = None
        target_w, target_h = settings.video_width, settings.video_height
        total_steps = len(guidebook.steps)

        gid = getattr(guidebook, "guide_id", None) or datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = f"guide_{lang}_{gid}.mp4"
        out_video_path = self.output_dir / output_filename

        try:
            # 1. INTRO CARD (2.5s)
            intro_frame = self._render_title_card(
                title=guidebook.title.vi if lang == "vi" else guidebook.title.en,
                subtitle="HƯỚNG DẪN THỰC HÀNH TỪ A ĐẾN Z" if lang == "vi" else "STEP-BY-STEP USER GUIDE",
                width=target_w,
                height=target_h,
            )
            clips.append(ImageClip(intro_frame).with_duration(2.5))

            # 2. CÁC BƯỚC THAO TÁC
            for step in guidebook.steps:
                audio_path = step.audio_path_vi if lang == "vi" else step.audio_path_en
                step_title = step.ai_content.title.vi if lang == "vi" else step.ai_content.title.en
                img_path = step.annotated_screenshot_path

                frame_np = self._compose_video_frame(
                    image_path=img_path,
                    step_num=step.step_number,
                    total_steps=total_steps,
                    step_title=step_title,
                    target_w=target_w,
                    target_h=target_h,
                    lang=lang,
                )

                if audio_path and Path(audio_path).exists():
                    audio_clip = AudioFileClip(audio_path)
                    opened_audio_clips.append(audio_clip)
                    duration = audio_clip.duration + settings.audio_pause_after_step
                    step_clip = ImageClip(frame_np).with_duration(duration).with_audio(audio_clip)
                else:
                    step_clip = ImageClip(frame_np).with_duration(4.0)

                clips.append(step_clip)

            # 3. OUTRO CARD (2.5s)
            outro_frame = self._render_title_card(
                title="HOÀN THÀNH HƯỚNG DẪN!" if lang == "vi" else "GUIDE COMPLETE!",
                subtitle=f"Hệ thống: {guidebook.target_url}" if lang == "vi" else f"System: {guidebook.target_url}",
                width=target_w,
                height=target_h,
            )
            clips.append(ImageClip(outro_frame).with_duration(2.5))

            final_video = concatenate_videoclips(clips, method="compose")

            console.print(f"📦 Đang kết xuất video ra [bold]{out_video_path}[/bold]...")
            final_video.write_videofile(
                str(out_video_path),
                fps=settings.video_fps,
                codec="libx264",
                audio_codec="aac",
                preset="veryfast",
                ffmpeg_params=["-pix_fmt", "yuv420p", "-tune", "stillimage", "-movflags", "+faststart"],
                threads=settings.video_threads,
                logger=None,
            )

            latest_path = self.output_dir / f"guide_{lang}.mp4"
            try:
                shutil.copyfile(str(out_video_path), str(latest_path))
            except Exception:
                pass
        finally:
            if final_video is not None:
                try:
                    final_video.close()
                except Exception:
                    pass
            for c in clips:
                try:
                    c.close()
                except Exception:
                    pass
            for ac in opened_audio_clips:
                try:
                    ac.close()
                except Exception:
                    pass

        console.print(f"[bold green]🎉 Video {lang.upper()} đã hoàn thành:[/bold green] [underline]{out_video_path}[/underline]")
        return str(out_video_path)

    def _compose_video_frame(
        self,
        image_path: str,
        step_num: int,
        total_steps: int,
        step_title: str,
        target_w: int,
        target_h: int,
        lang: str = "vi",
    ) -> np.ndarray:
        """Tạo khung hình video có ảnh screenshot căn giữa và lower-third banner sắc nét"""
        canvas = Image.new("RGB", (target_w, target_h), color=(15, 23, 42))

        norm_path = Path(str(image_path).replace("\\", "/")) if image_path else None
        if norm_path and not norm_path.exists():
            alt_path = settings.output_dir / "annotated_images" / norm_path.name
            if alt_path.exists():
                norm_path = alt_path

        if norm_path and norm_path.exists():
            with Image.open(norm_path) as raw_im:
                screenshot = raw_im.convert("RGB")
                avail_h = target_h - 130
                avail_w = target_w - 40
                orig_w, orig_h = screenshot.size
                scale = min(avail_w / max(1, orig_w), avail_h / max(1, orig_h))
                new_w = max(1, int(orig_w * scale))
                new_h = max(1, int(orig_h * scale))

                resized = screenshot.resize((new_w, new_h), Image.Resampling.LANCZOS)
                paste_x = (target_w - new_w) // 2
                paste_y = (avail_h - new_h) // 2 + 10
                canvas.paste(resized, (paste_x, paste_y))

        draw = ImageDraw.Draw(canvas, "RGBA")
        banner_h = 110
        banner_y = target_h - banner_h

        # Nền banner tối tinh tế + đường viền mảnh
        draw.rectangle([(0, banner_y), (target_w, target_h)], fill=(10, 15, 30, 242))
        draw.line([(0, banner_y), (target_w, banner_y)], fill=(51, 65, 85, 255), width=1)

        # Thanh tiến trình
        progress_ratio = step_num / max(1, total_steps)
        progress_w = int(target_w * progress_ratio)
        draw.rectangle([(0, banner_y), (progress_w, banner_y + 4)], fill=(235, 35, 35, 255))

        # Badge số bước đúng ngôn ngữ (BƯỚC X hoặc STEP X)
        badge_w, badge_h = 136, 46
        badge_x, badge_y = 48, banner_y + 32
        draw.rounded_rectangle(
            [(badge_x, badge_y), (badge_x + badge_w, badge_y + badge_h)],
            radius=8,
            fill=(235, 35, 35, 255),
        )

        font_badge = load_unicode_font(19, bold=True)
        font_title = load_unicode_font(25, bold=True)

        b_text = f"BƯỚC {step_num}" if lang == "vi" else f"STEP {step_num}"
        b_box = draw.textbbox((0, 0), b_text, font=font_badge)
        bw = b_box[2] - b_box[0]
        bh = b_box[3] - b_box[1]
        draw.text(
            (badge_x + (badge_w - bw) / 2 - b_box[0], badge_y + (badge_h - bh) / 2 - b_box[1]),
            b_text,
            fill=(255, 255, 255),
            font=font_badge,
        )

        # Tiêu đề bước tự động co dòng gọn gàng nếu quá dài
        title_x = badge_x + badge_w + 28
        max_title_w = target_w - title_x - 48
        lines = wrap_text_lines(draw, step_title, font_title, max_width=max_title_w, max_lines=2)
        if len(lines) == 1:
            t_box = draw.textbbox((0, 0), lines[0], font=font_title)
            th = t_box[3] - t_box[1]
            draw.text((title_x, badge_y + (badge_h - th) / 2 - t_box[1]), lines[0], fill=(255, 255, 255), font=font_title)
        else:
            font_title_sm = load_unicode_font(21, bold=True)
            lines_sm = wrap_text_lines(draw, step_title, font_title_sm, max_width=max_title_w, max_lines=2)
            for li, line_txt in enumerate(lines_sm):
                draw.text((title_x, banner_y + 24 + li * 30), line_txt, fill=(255, 255, 255), font=font_title_sm)

        return np.array(canvas)

    def _render_title_card(
        self,
        title: str,
        subtitle: str,
        width: int,
        height: int,
    ) -> np.ndarray:
        """Tạo card mở đầu hoặc kết thúc video với bố cục tự động căn giữa nhiều dòng"""
        canvas = Image.new("RGB", (width, height), color=(15, 23, 42))
        draw = ImageDraw.Draw(canvas, "RGBA")

        accent_y = height // 2 - 140
        draw.rectangle([(width // 2 - 80, accent_y), (width // 2 + 80, accent_y + 6)], fill=(235, 35, 35, 255))

        font_sub = load_unicode_font(22, bold=True)
        font_title = load_unicode_font(42, bold=True)

        sub_lines = wrap_text_lines(draw, subtitle, font_sub, max_width=width - 240, max_lines=1)
        sub_box = draw.textbbox((0, 0), sub_lines[0], font=font_sub)
        sw = sub_box[2] - sub_box[0]
        draw.text((width // 2 - sw // 2 - sub_box[0], accent_y + 32), sub_lines[0], fill=(235, 35, 35), font=font_sub)

        title_lines = wrap_text_lines(draw, title, font_title, max_width=width - 240, max_lines=3)
        y_cursor = accent_y + 88
        for line in title_lines:
            t_box = draw.textbbox((0, 0), line, font=font_title)
            tw = t_box[2] - t_box[0]
            draw.text((width // 2 - tw // 2 - t_box[0], y_cursor), line, fill=(255, 255, 255), font=font_title)
            y_cursor += 56

        return np.array(canvas)
