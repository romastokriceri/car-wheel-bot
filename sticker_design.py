"""
sticker_design.py
═════════════════
Дизайн та рендеринг наліпки.
Відповідає тільки за те, ЯК виглядає наліпка.
Логіка генерації файлів — у sticker_generator.py.
"""

from __future__ import annotations

import os
from PIL import Image, ImageDraw, ImageFont

from sticker_generator import StickerConfig, Tire


# ══════════════════════════════════════════════════════════════
#  Рендер одного стікера
# ══════════════════════════════════════════════════════════════

class StickerDesign:
    """
    Відповідає лише за малювання одного стікера А6.
    Не знає нічого про А4, файли, Telegram або bot.py.
    """

    def __init__(self, config: StickerConfig):
        self.cfg = config
        self._font_id   = self._load_font(config.font_size_id)
        self._font_text = self._load_font(config.font_size_text)

    # ── Шрифт ─────────────────────────────────────────────────────────────
    def _load_font(self, size: int) -> ImageFont.FreeTypeFont:
        for path in self.cfg.font_priority:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()

    # ── QR ────────────────────────────────────────────────────────────────
    def _make_qr(self, tire: Tire) -> Image.Image:
        url = f"https://t.me/{self.cfg.bot_username}?start=info_{tire.id_str}"
        sz  = self.cfg.qr_size
        try:
            import qrcode as qrc
            qr = qrc.QRCode(
                version=3,
                error_correction=qrc.constants.ERROR_CORRECT_H,
                box_size=10, border=2,
            )
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
            return img.resize((sz, sz), Image.NEAREST)
        except ImportError:
            img = Image.new("RGB", (sz, sz), "white")
            d = ImageDraw.Draw(img)
            bw = max(4, sz // 50)
            d.rectangle([0, 0, sz-1, sz-1], outline="black", width=bw)
            inner = sz // 3
            ix = (sz - inner) // 2
            d.rectangle([ix, ix, ix+inner-1, ix+inner-1], outline="black", width=bw)
            d.rectangle([ix+bw*2, ix+bw*2, ix+inner-bw*2-1, ix+inner-bw*2-1], fill="black")
            return img

    # ── Вставка тексту з масштабуванням ───────────────────────────────────
    def _paste_text(
        self,
        canvas: Image.Image,
        text: str,
        font: ImageFont.FreeTypeFont,
        x: int,
        y: int,
        stretch_h: float = 1.0,
        scale_w: float = 1.0,
    ) -> int:
        bbox = font.getbbox(text)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        layer = Image.new("RGBA", (tw, th), (255, 255, 255, 0))
        ImageDraw.Draw(layer).text((-bbox[0], -bbox[1]), text, fill="black", font=font)
        new_w = max(1, int(tw * scale_w))
        new_h = max(1, int(th * stretch_h))
        layer = layer.resize((new_w, new_h), Image.Resampling.LANCZOS)
        canvas.paste(layer, (x, y), layer)
        return new_w

    # ── ДИЗАЙН стікера ────────────────────────────────────────────────────
    def render(self, tire: Tire) -> Image.Image:
        """
        Малює та повертає один стікер А6 (RGBA).
        Змінюй тільки цей метод, щоб змінити зовнішній вигляд.
        """
        cfg = self.cfg
        W, H = cfg.sticker_w, cfg.sticker_h

        sticker = Image.new("RGBA", (W, H), (255, 255, 255, 255))
        d = ImageDraw.Draw(sticker)

        # ── QR (лівий верхній кут) ────────────────────────────────────────
        qr_img = self._make_qr(tire)
        sticker.paste(qr_img, (cfg.qr_x, cfg.qr_y))

        # ── ID — правий верхній кут, 3 знаки, витягнутий по висоті ────────
        id_text = str(tire.id).zfill(3)          # ← 3 знаки (не 4)
        id_bbox = self._font_id.getbbox(id_text)
        id_w    = id_bbox[2] - id_bbox[0]
        id_x    = W - cfg.margin_right - id_w
        self._paste_text(
            sticker, id_text, self._font_id,
            x=id_x, y=cfg.id_y,
            stretch_h=cfg.id_stretch_h,
        )

        # ── Нижній рядок ──────────────────────────────────────────────────
        #   [165/60] [R17]  ........  [23]
        #   gap між size_left і size_right зменшено на 75 %

        # Рік (DOT) — правий край
        year_w = self._font_text.getbbox(tire.dot_short)[2] - \
                 self._font_text.getbbox(tire.dot_short)[0]
        year_x = W - cfg.margin_right - year_w
        d.text((year_x, cfg.bottom_y), tire.dot_short,
               fill="black", font=self._font_text)

        # R17 — зліва від року
        r_orig_w   = self._font_text.getbbox(tire.size_right)[2] - \
                     self._font_text.getbbox(tire.size_right)[0]
        r_scaled_w = int(r_orig_w * cfg.r_scale_w)
        r_x        = year_x - cfg.gap_r_year - r_scaled_w
        self._paste_text(
            sticker, tire.size_right, self._font_text,
            x=r_x, y=cfg.bottom_y,
            scale_w=cfg.r_scale_w,
        )

        # 195/60 — від лівого краю
        left_w = self._paste_text(
            sticker, tire.size_left, self._font_text,
            x=cfg.margin_left, y=cfg.bottom_y,
            scale_w=cfg.size_scale_w,
        )

        # gap між 195/60 та R17: оригінальна відстань між правим краєм
        # size_left і лівим краєм size_right; зменшуємо на 75 %
        original_gap = r_x - (cfg.margin_left + left_w)
        reduced_gap  = int(original_gap * 0.25)          # ← -75 %
        new_r_x      = cfg.margin_left + left_w + reduced_gap
        # Перемалюємо R17 на новій позиції (попередній вже намальований — замазуємо)
        d.rectangle(
            [r_x, cfg.bottom_y, r_x + r_scaled_w + 10, cfg.bottom_y + 300],
            fill="white",
        )
        self._paste_text(
            sticker, tire.size_right, self._font_text,
            x=new_r_x, y=cfg.bottom_y,
            scale_w=cfg.r_scale_w,
        )

        # ── Рамка ─────────────────────────────────────────────────────────
        d.rectangle(
            [cfg.border_width // 2, cfg.border_width // 2,
             W - cfg.border_width // 2, H - cfg.border_width // 2],
            outline=cfg.border_color,
            width=cfg.border_width,
        )

        return sticker
