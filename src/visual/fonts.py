"""
Cross-platform Unicode Font Loader & Text Layout Utilities
Đảm bảo hiển thị tiếng Việt Unicode sắc nét trên cả Windows, Linux/Docker (Ubuntu) và macOS.
"""
import sys
from functools import lru_cache
from pathlib import Path
from typing import List, Union
from PIL import ImageDraw, ImageFont


def _candidate_font_paths(bold: bool = False) -> List[str]:
    """Danh sách đường dẫn font ưu tiên hỗ trợ đầy đủ tiếng Việt Unicode theo từng hệ điều hành"""
    if sys.platform == "win32":
        return [
            "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/tahomabd.ttf" if bold else "C:/Windows/Fonts/tahoma.ttf",
        ]

    if sys.platform == "darwin":
        return [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]

    # Linux / Ubuntu / Docker Container (DejaVu Sans & Noto Sans hỗ trợ đầy đủ dấu tiếng Việt)
    linux_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    return linux_candidates


@lru_cache(maxsize=64)
def load_unicode_font(size: int = 20, bold: bool = False) -> Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]:
    """
    Tải font chữ Unicode đa nền tảng có bộ nhớ đệm (LRU Cache).
    Tự động dò tìm trong thư mục font hệ thống nếu các đường dẫn mặc định không khớp.
    """
    for fp in _candidate_font_paths(bold=bold):
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue

    # Quét động trong /usr/share/fonts trên Linux nếu đường dẫn gói distro khác biệt
    fonts_root = Path("/usr/share/fonts")
    if fonts_root.exists():
        preferred_keywords = ("dejavusans", "notosans", "liberationsans", "freesans")
        all_ttfs = list(fonts_root.rglob("*.ttf"))
        for kw in preferred_keywords:
            for ttf in all_ttfs:
                name_low = ttf.name.lower()
                if kw in name_low and ((bold and "bold" in name_low) or (not bold and "bold" not in name_low)):
                    try:
                        return ImageFont.truetype(str(ttf), size)
                    except Exception:
                        continue
        for ttf in all_ttfs:
            if any(kw in ttf.name.lower() for kw in preferred_keywords):
                try:
                    return ImageFont.truetype(str(ttf), size)
                except Exception:
                    continue

    # Dự phòng cuối cùng: Pillow 10+ hỗ trợ truyền size cho load_default
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def wrap_text_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont],
    max_width: int,
    max_lines: int = 2,
) -> List[str]:
    """Tự động ngắt dòng văn bản theo độ rộng pixel tối đa và thêm '...' nếu vượt quá số dòng"""
    clean = " ".join((text or "").split())
    if not clean:
        return [""]

    words = clean.split(" ")
    lines: List[str] = []
    current = ""

    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        bbox = draw.textbbox((0, 0), candidate, font=font)
        w = bbox[2] - bbox[0]
        if w <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break

    if len(lines) < max_lines and current:
        lines.append(current)
    elif len(lines) >= max_lines and current:
        # Cắt gọn dòng cuối và thêm dấu ba chấm
        last = lines[-1]
        while last:
            test_str = last.rstrip(" .,;:-") + "…"
            bbox = draw.textbbox((0, 0), test_str, font=font)
            if (bbox[2] - bbox[0]) <= max_width or len(last) <= 6:
                lines[-1] = test_str
                break
            last = last[:-1]

    return lines or [clean[:60]]
