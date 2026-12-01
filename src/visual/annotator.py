"""
Visual Annotator Module (Open-Design & OpenMontage Inspired)
Chịu trách nhiệm vẽ các lớp phủ thị giác chuyên nghiệp lên ảnh chụp màn hình:
1. Spotlight Effect: Làm tối nhẹ phần xung quanh, giữ sáng nổi bật phần tử cần thao tác.
2. Bounding Box: Khung viền đỏ bo tròn hiện đại, độ tương phản cao trên mọi nền.
3. Step Badge: Huy hiệu tròn ghi số bước ở góc phần tử (sử dụng font Unicode đa nền tảng).
4. Cursor Pointer & Click Ripple: Biểu tượng trỏ chuột / click chân thực.
"""
from pathlib import Path
from typing import Optional
import numpy as np
from PIL import Image, ImageDraw

from config.settings import settings, VisualTheme
from src.ai.schemas import BoundingBox
from src.visual.fonts import load_unicode_font


class VisualAnnotator:
    """Renders professional overlays, spotlights and indicators onto screenshots"""

    def __init__(self, theme: Optional[VisualTheme] = None):
        self.theme = theme or settings.theme
        self.output_dir = settings.output_dir / "annotated_images"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def annotate_screenshot(
        self,
        raw_image_path: str,
        bounding_box: Optional[BoundingBox],
        step_number: int,
        output_filename: Optional[str] = None,
        draw_spotlight: bool = True,
        draw_badge: bool = True,
        draw_cursor: bool = True,
    ) -> str:
        """
        Vẽ highlight lên ảnh màn hình raw và lưu thành file mới (an toàn Unicode path 100% trên cả Windows & Linux).
        """
        raw_path = Path(raw_image_path)
        if not raw_path.exists():
            raise FileNotFoundError(f"Không tìm thấy file ảnh gốc: {raw_image_path}")

        if output_filename is None:
            output_filename = f"step_{step_number:02d}_highlighted.png"
        out_path = self.output_dir / output_filename

        # Đọc ảnh bằng Pillow (hỗ trợ đầy đủ đường dẫn tiếng Việt Unicode trên mọi OS)
        with Image.open(raw_path) as src_im:
            img_rgb = np.array(src_im.convert("RGB"))

        h_img, w_img = img_rgb.shape[:2]

        # Nếu không có bounding box (ví dụ bước navigate / view toàn trang) -> lưu nguyên bản sắc nét
        if not bounding_box or bounding_box.w <= 2 or bounding_box.h <= 2:
            Image.fromarray(img_rgb).save(str(out_path), optimize=True)
            return str(out_path)

        # Tính toán tọa độ giới hạn hợp lệ trong kích thước ảnh
        pad = self.theme.box_padding
        x1 = max(0, int(bounding_box.x - pad))
        y1 = max(0, int(bounding_box.y - pad))
        x2 = min(w_img - 1, int(bounding_box.x + bounding_box.w + pad))
        y2 = min(h_img - 1, int(bounding_box.y + bounding_box.h + pad))

        if x2 <= x1 + 4 or y2 <= y1 + 4:
            Image.fromarray(img_rgb).save(str(out_path), optimize=True)
            return str(out_path)

        # 1. Hiệu ứng Spotlight (Làm tối nền xung quanh, tập trung thị giác vào vùng mục tiêu)
        if draw_spotlight:
            img_rgb = self._apply_spotlight(img_rgb, x1, y1, x2, y2)

        pil_canvas = Image.fromarray(img_rgb)
        draw = ImageDraw.Draw(pil_canvas, "RGBA")

        # 2. Khung viền đỏ bo góc (Rounded Bounding Box)
        r_col, g_col, b_col = self.theme.box_border_color
        border_col = (r_col, g_col, b_col, 255)
        border_thick = self.theme.box_border_thickness
        radius = min(self.theme.box_corner_radius, (x2 - x1) // 2, (y2 - y1) // 2)

        # Vẽ viền ngoài tương phản trắng
        draw.rounded_rectangle(
            [max(0, x1 - 1), max(0, y1 - 1), min(w_img - 1, x2 + 1), min(h_img - 1, y2 + 1)],
            radius=radius + 1,
            outline=(255, 255, 255, 210),
            width=border_thick + 2,
        )
        # Vẽ viền đỏ chính
        draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=radius,
            outline=border_col,
            width=border_thick,
        )

        # 3. Huy hiệu số bước (Step Number Badge)
        if draw_badge:
            self._draw_step_badge(draw, x1, y1, step_number)

        # 4. Con trỏ chuột (Mouse Cursor pointer)
        if draw_cursor:
            center_x = (x1 + x2) // 2
            center_y = (y1 + y2) // 2
            self._draw_mouse_cursor(draw, center_x, center_y)

        pil_canvas.save(str(out_path), optimize=True)
        return str(out_path)

    def _apply_spotlight(
        self, img_rgb: np.ndarray, x1: int, y1: int, x2: int, y2: int
    ) -> np.ndarray:
        """Làm tối nền xung quanh ngoại trừ ô mục tiêu"""
        factor = max(0.15, min(1.0, 1.0 - self.theme.spotlight_opacity))
        dark_dim = (img_rgb.astype(np.float32) * factor).astype(np.uint8)
        dark_dim[y1:y2, x1:x2] = img_rgb[y1:y2, x1:x2]
        return dark_dim

    def _draw_step_badge(self, draw: ImageDraw.ImageDraw, x1: int, y1: int, step_num: int):
        """Vẽ hình tròn màu đỏ chứa số bước căn giữa chính xác bằng font Unicode"""
        r = self.theme.badge_radius
        cx = max(r + 4, x1 - 4)
        cy = max(r + 4, y1 - 4)

        # Bóng đổ nhẹ
        draw.ellipse([cx - r + 2, cy - r + 3, cx + r + 2, cy + r + 3], fill=(0, 0, 0, 110))
        # Viền trắng bên ngoài
        draw.ellipse([cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2], fill=(255, 255, 255, 255))
        # Nền đỏ chính
        bg_r, bg_g, bg_b = self.theme.badge_bg_color
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(bg_r, bg_g, bg_b, 255))

        text = str(step_num)
        font_size = 19 if step_num < 100 else 15
        font = load_unicode_font(size=font_size, bold=True)

        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = cx - tw / 2 - bbox[0]
        ty = cy - th / 2 - bbox[1]
        draw.text((tx, ty), text, fill=(255, 255, 255, 255), font=font)

    def _draw_mouse_cursor(self, draw: ImageDraw.ImageDraw, cx: int, cy: int):
        """Vẽ biểu tượng con trỏ chuột trỏ trực tiếp vào tâm nút thao tác"""
        cursor_points = [
            (cx, cy),
            (cx, cy + 24),
            (cx + 6, cy + 18),
            (cx + 12, cy + 26),
            (cx + 16, cy + 23),
            (cx + 10, cy + 15),
            (cx + 18, cy + 15),
        ]
        draw.polygon(cursor_points, fill=(255, 255, 255, 255), outline=(0, 0, 0, 255))
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], outline=(235, 35, 35, 220), width=2)
