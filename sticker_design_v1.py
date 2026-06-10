"""
sticker_design_v2_zebra.py
══════════════════════════
Дизайн наліпки v2 — Zebra ZD-421 (термодрук без ріббона).

Формат:   148 × 104 мм (A6 landscape, max ширина друку 104 мм)
DPI:      300
Розмір:   1748 × 1228 px

Використання в bot.py / sticker_generator.py:
    from sticker_design_v2_zebra import StickerDesignV2Zebra
    design = StickerDesignV2Zebra(config)
    sticker_img = design.render(tire)   # повертає PIL.Image RGBA
"""

from __future__ import annotations

import os
from PIL import Image, ImageDraw, ImageFont

from sticker_generator import StickerConfig, Tire


# ══════════════════════════════════════════════════════════════
#  Конфіг Zebra (окремий або береться з StickerConfig)
# ══════════════════════════════════════════════════════════════

class ZebraConfig:
    """
    Розміри та параметри для Zebra ZD-421.
    148×104 мм @ 300 DPI = 1748×1228 px (landscape).
    """
    W: int   = 1748
    H: int   = 1228
    DPI: int = 300

    # Відступи
    PAD: int = 48          # загальний margin
    PAD_INNER: int = 36    # внутрішній між блоками

    # QR
    QR_SIZE: int = 480     # px — займає ліву колонку

    # Шрифти
    FONT_PRIORITY: list = [
        "/System/Library/Fonts/Supplemental/Impact.ttf",
        "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/ariblk.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]

    FONT_SIZE_ID:    int = 440   # великий ID
    FONT_SIZE_SIZE:  int = 230   # розмір шини (205/55 R16)
    FONT_SIZE_DOT:   int = 180   # DOT рік
    FONT_SIZE_LABEL: int = 90    # підписи "ID" / "DOT"
    FONT_SIZE_BRAND: int = 110   # марка + модель

    # Рамка
    BORDER: int = 6
    DIVIDER_W: int = 4
    DIVIDER_COLOR: str = "#AAAAAA"

    # Версія (для ідентифікації у файлах)
    VERSION: str = "v2"


# ══════════════════════════════════════════════════════════════
#  Клас дизайну
# ══════════════════════════════════════════════════════════════

class StickerDesignV2Zebra:
    """
    Рендерить наліпку для Zebra ZD-421.
    Повертає PIL.Image (RGBA).
    """

    def __init__(self, sticker_config: StickerConfig):
        self.sc  = sticker_config   # для bot_username (QR URL)
        self.cfg = ZebraConfig()
        self._fonts: dict[int, ImageFont.FreeTypeFont] = {}

    # ── Шрифт ─────────────────────────────────────────────────────────────
    def _font(self, size: int) -> ImageFont.FreeTypeFont:
        if size not in self._fonts:
            for path in ZebraConfig.FONT_PRIORITY:
                if os.path.exists(path):
                    self._fonts[size] = ImageFont.truetype(path, size)
                    break
            else:
                self._fonts[size] = ImageFont.load_default()
        return self._fonts[size]

    # ── QR ────────────────────────────────────────────────────────────────
    def _make_qr(self, tire: Tire) -> Image.Image:
        url = f"https://t.me/{self.sc.bot_username}?start=info_{tire.id_str}"
        sz  = self.cfg.QR_SIZE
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

    # ── Утиліта: ширина тексту ─────────────────────────────────────────────
    def _text_w(self, text: str, size: int) -> int:
        bb = self._font(size).getbbox(text)
        return bb[2] - bb[0]

    def _text_h(self, size: int) -> int:
        bb = self._font(size).getbbox("A")
        return bb[3] - bb[1]

    # ── Вставка тексту зі стретчем / скейлом ──────────────────────────────
    def _paste_text(
        self,
        canvas: Image.Image,
        text: str,
        size: int,
        x: int,
        y: int,
        scale_w: float = 1.0,
        stretch_h: float = 1.0,
        fill: str = "black",
    ) -> int:
        font = self._font(size)
        bb = font.getbbox(text)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        layer = Image.new("RGBA", (tw, th), (255, 255, 255, 0))
        ImageDraw.Draw(layer).text((-bb[0], -bb[1]), text, fill=fill, font=font)
        nw = max(1, int(tw * scale_w))
        nh = max(1, int(th * stretch_h))
        layer = layer.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas.paste(layer, (x, y), layer)
        return nw

    # ══════════════════════════════════════════════════════════
    #  ДИЗАЙН — міняй тільки цей метод
    # ══════════════════════════════════════════════════════════
    def render(self, tire: Tire) -> Image.Image:
        """
        Компонування (landscape 1748×1228):

        ┌─────────────────────────────────────────────┐
        │  ┌──────┐  │  039              205/55        │
        │  │  QR  │  │  ─────────────────────────      │
        │  │      │  │  R16                   DOT 21   │
        │  └──────┘  │  Michelin Primacy 4             │
        └─────────────────────────────────────────────┘
          ← QR col →│← info col →

        Вертикальний роздільник між QR і інфо-блоком.
        """
        cfg = self.cfg
        W, H = cfg.W, cfg.H

        img = Image.new("RGBA", (W, H), (255, 255, 255, 255))
        d   = ImageDraw.Draw(img)

        pad = cfg.PAD
        pi  = cfg.PAD_INNER

        # ── QR (ліворуч, вертикально відцентрований) ──────────────────────
        qr_img = self._make_qr(tire)
        qr_y   = (H - cfg.QR_SIZE) // 2
        img.paste(qr_img, (pad, qr_y))

        # Роздільник
        divider_x = pad + cfg.QR_SIZE + pi
        d.line(
            [(divider_x, pad * 2), (divider_x, H - pad * 2)],
            fill=cfg.DIVIDER_COLOR, width=cfg.DIVIDER_W,
        )

        # ── Права колонка ─────────────────────────────────────────────────
        col_x = divider_x + pi
        col_w = W - col_x - pad        # доступна ширина

        # --- ID (верхній лівий кут правої колонки) ---
        id_text  = str(tire.id).zfill(3)
        id_label = "ID"

        # маленький підпис "ID"
        d.text(
            (col_x, pad),
            id_label,
            fill="#888888",
            font=self._font(cfg.FONT_SIZE_LABEL),
        )
        label_h = self._text_h(cfg.FONT_SIZE_LABEL) + 10

        # великий номер
        id_y = pad + label_h
        self._paste_text(img, id_text, cfg.FONT_SIZE_ID,
                         x=col_x, y=id_y, stretch_h=1.15)
        id_block_h = id_y + int(self._text_h(cfg.FONT_SIZE_ID) * 1.15) + pi

        # --- Горизонтальна лінія під ID ---
        d.line(
            [(col_x, id_block_h), (W - pad, id_block_h)],
            fill="#CCCCCC", width=cfg.DIVIDER_W,
        )
        line_y = id_block_h + pi

        # --- Розмір шини ---
        # "205/55" зліва, "R16" впритул (gap зменшено на 75%)
        left_text  = tire.size_left     # "205/55"
        right_text = tire.size_right    # "R16"

        lw = self._paste_text(img, left_text, cfg.FONT_SIZE_SIZE,
                               x=col_x, y=line_y, scale_w=0.9)

        # gap між left і right — маленький (25% від природного пробілу)
        natural_gap = self._text_w(" ", cfg.FONT_SIZE_SIZE)
        small_gap   = max(8, int(natural_gap * 0.25))
        rx = col_x + lw + small_gap
        self._paste_text(img, right_text, cfg.FONT_SIZE_SIZE,
                         x=rx, y=line_y, scale_w=0.9)

        size_row_h = line_y + self._text_h(cfg.FONT_SIZE_SIZE) + pi // 2

        # --- DOT рядок (під розміром, правий край) ---
        dot_label = "DOT"
        dot_value = tire.dot_short

        dot_val_w  = self._text_w(dot_value,  cfg.FONT_SIZE_DOT)
        dot_lbl_w  = self._text_w(dot_label,  cfg.FONT_SIZE_LABEL)
        dot_gap    = 14

        dot_val_x  = W - pad - dot_val_w
        dot_lbl_x  = dot_val_x - dot_gap - dot_lbl_w

        lbl_offset = self._text_h(cfg.FONT_SIZE_DOT) - self._text_h(cfg.FONT_SIZE_LABEL) - 4
        d.text((dot_lbl_x, size_row_h + lbl_offset),
               dot_label, fill="#888888", font=self._font(cfg.FONT_SIZE_LABEL))
        d.text((dot_val_x, size_row_h),
               dot_value, fill="black", font=self._font(cfg.FONT_SIZE_DOT))

        # --- Марка + модель (знизу правої колонки) ---
        brand = f"{tire.marke} {tire.modell}".strip()
        if brand:
            brand_y = H - pad - self._text_h(cfg.FONT_SIZE_BRAND)
            d.text((col_x, brand_y), brand,
                   fill="#444444", font=self._font(cfg.FONT_SIZE_BRAND))

        # ── Рамка ─────────────────────────────────────────────────────────
        b = cfg.BORDER
        d.rectangle([b//2, b//2, W - b//2, H - b//2],
                    outline="black", width=b)

        # ── Підпис версії (мікро, правий нижній кут) ──────────────────────
        ver_font = self._font(60)
        ver_text = f"ZD-421 {cfg.VERSION}"
        vw = self._text_w(ver_text, 60)
        d.text((W - pad - vw, H - pad // 2 - 30),
               ver_text, fill="#CCCCCC", font=ver_font)

        return img
