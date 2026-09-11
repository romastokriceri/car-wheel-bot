"""
sticker_generator.py
════════════════════
Генерує PNG-наліпку А6 × 4 на аркуші А4.

Дизайн одного стікера — у sticker_design.py.
Цей файл відповідає за: А4-компоновку, збереження файлу, Telegram send.

Встановлення:
    pip install pillow qrcode

Тест:
    python sticker_generator.py
"""

import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Optional

from PIL import Image, ImageDraw


# ╔══════════════════════════════════════════════════════════╗
# ║                      МОДЕЛЬ ШИНИ                        ║
# ╚══════════════════════════════════════════════════════════╝

@dataclass
class Tire:
    id:     int
    grosse: str          # "205/55R16"
    dot:    str          # "2023" або "23"
    marke:  str = ""
    modell: str = ""
    saison: str = ""
    preis:  str = ""

    @property
    def id_str(self) -> str:
        return str(self.id).zfill(4)   # 4 знаки: 0054, 0001, …

    @property
    def dot_short(self) -> str:
        return str(self.dot)[-2:]

    @property
    def size_left(self) -> str:
        """195/60  (до R)"""
        idx = self.grosse.upper().find("R")
        return self.grosse[:idx] if idx != -1 else self.grosse

    @property
    def size_right(self) -> str:
        """R17  (від R включно)"""
        idx = self.grosse.upper().find("R")
        return self.grosse[idx:] if idx != -1 else ""

    @classmethod
    def from_dict(cls, d: dict) -> "Tire":
        def _get(*keys, default=""):
            for k in keys:
                v = d.get(k)
                if v is not None and str(v).strip() != "":
                    return str(v).strip()
            return default

        raw_id   = _get("id", "ID", default="0")
        clean_id = "".join(c for c in raw_id if c.isdigit()) or "0"

        size = _get("grosse", "Größe", "groesse")
        felgentyp = _get("felgentyp", "Felgentyp")
        if felgentyp and felgentyp.upper() not in size.upper():
            size = f"{size} {felgentyp}".strip()
        if size and not re.search(r"R\s*\d{2}", size, re.IGNORECASE):
            zoll = _get("zoll", "Zoll")
            if zoll:
                zoll_n = "".join(c for c in zoll if c.isdigit())
                if zoll_n:
                    size = f"{size} R{zoll_n}".strip()

        return cls(
            id     = int(clean_id),
            grosse = size,
            dot    = _get("dot",    "DOT"),
            marke  = _get("marke",  "Marke"),
            modell = _get("modell", "Modell"),
            saison = _get("saison", "Saison"),
            preis  = _get("preis",  "Preis"),
        )


# ╔══════════════════════════════════════════════════════════╗
# ║                   КОНФІГУРАЦІЯ ДИЗАЙНУ                  ║
# ╚══════════════════════════════════════════════════════════╝

@dataclass
class StickerConfig:
    bot_username: str = ""

    # Розмір полотна А6 @ 300 DPI
    sticker_w: int = 1748
    sticker_h: int = 1240

    # Шрифти
    font_priority: list = field(default_factory=lambda: [
        "/System/Library/Fonts/Supplemental/Impact.ttf",
        "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/ariblk.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ])
    font_size_id:   int = 650
    font_size_text: int = 270

    # ID
    id_stretch_h: float = 1.3
    id_y:         int   = 90

    # Нижній рядок
    bottom_y:        int   = 880
    size_scale_w:    float = 0.60
    r_scale_w:       float = 0.75
    gap_r_year:      int   = 60

    # Відступи
    margin_left:  int = 90
    margin_right: int = 90

    # QR
    qr_x:        int = 90
    qr_y:        int = 160
    qr_size:     int = 390
    # URL, який кодується в QR-код.
    # cleanUrls=true у vercel.json → tire.html доступний як чистий /tire
    # ⚠️ НЕ корінь "/" — там лежить index.html (каталог), який не вміє
    #    читати 4-значний хеш товару і просто ігнорує його.
    # Формат: https://wheel-ads.vercel.app/tire#0080
    # sticker_design.py викликає  config.qr_url_for(tire)  щоб отримати рядок.
    qr_base_url: str = "https://wheel-ads.vercel.app/tire"

    def qr_url_for(self, tire: "Tire") -> str:
        """Telegram deeplink — склад сканує QR і одразу бачить лот у боті."""
        if self.bot_username:
            user = self.bot_username.lstrip("@")
            return f"https://t.me/{user}?start=info_{tire.id_str}"
        return f"{self.qr_base_url.rstrip('/')}#{tire.id_str}"

    # Рамка та лінії
    border_width: int = 8
    border_color: str = "black"
    cut_color:    str = "#E0E0E0"
    cut_width:    int = 4


# ╔══════════════════════════════════════════════════════════╗
# ║                    ГЕНЕРАТОР СТІКЕРІВ                   ║
# ╚══════════════════════════════════════════════════════════╝

class StickerGenerator:
    """
    Відповідає за А4-компоновку, збереження файлу і Telegram send.
    Дизайн стікера делегує StickerDesign із sticker_design.py.
    """

    def __init__(self, config: StickerConfig):
        self.cfg = config
        # Імпорт тут, щоб не створювати циклічну залежність
        from sticker_design import StickerDesign
        from sticker_design_v1 import StickerDesignV2Zebra
        self._design = StickerDesignV2Zebra(config)
        self._sheet_design = StickerDesign(config)

    # ── Один стікер (делегуємо дизайну) ──────────────────────────────────
    def build_sticker(self, tire: Tire) -> Image.Image:
        return self._design.render(tire)

    # ── А4 з 4 стікерами ─────────────────────────────────────────────────
    def build_a4(self, tire: Tire) -> Image.Image:
        sticker = self._sheet_design.render(tire)
        rotated = sticker.transpose(Image.ROTATE_270)
        rw, rh  = rotated.size

        a4 = Image.new("RGB", (2480, 3508), "white")
        for ox, oy in [(0, 0), (rw, 0), (0, rh), (rw, rh)]:
            a4.paste(rotated, (ox, oy), rotated)

        d = ImageDraw.Draw(a4)
        d.line([(rw, 0),  (rw, 3508)], fill=self.cfg.cut_color, width=self.cfg.cut_width)
        d.line([(0,  rh), (2480, rh)], fill=self.cfg.cut_color, width=self.cfg.cut_width)
        return a4

    # ── Зберегти файл ─────────────────────────────────────────────────────
    def save(self, tire: Tire, out_dir: Optional[str] = None, roll: bool = True) -> str:
        img = self.build_sticker(tire) if roll else self.build_a4(tire)
        out_dir = out_dir or os.getcwd()
        os.makedirs(out_dir, exist_ok=True)
        suffix = "roll" if roll else "a4"
        path = os.path.join(out_dir, f"sticker_{tire.id_str}_{suffix}.png")
        img.save(path, "PNG", dpi=(300, 300))
        return path

    # ── generate() — аліас save() для сумісності з bot.py ────────────────
    def generate(self, tire: Tire, out_dir: Optional[str] = None) -> str:
        return self.save(tire, out_dir=out_dir or tempfile.gettempdir())

    # ── Відправити в Telegram ─────────────────────────────────────────────
    async def send(self, bot, chat_id: int, tire: Tire) -> None:
        path = self.save(tire, out_dir=tempfile.gettempdir())
        try:
            with open(path, "rb") as f:
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=f,
                    caption=(
                        f"🏷 #{tire.id_str} · {tire.grosse} · DOT {tire.dot_short}"
                        + (f"\n{tire.marke} {tire.modell}".strip() if tire.marke else "")
                        + (f"\n💶 {tire.preis}" if tire.preis else "")
                    ),
                )
        finally:
            if os.path.exists(path):
                os.unlink(path)


# ╔══════════════════════════════════════════════════════════╗
# ║                         ТЕСТ                            ║
# ╚══════════════════════════════════════════════════════════╝

if __name__ == "__main__":
    import subprocess, platform

    cfg  = StickerConfig(bot_username="MyTyreBot")
    tire = Tire(id=54, grosse="205/55R16", dot="2021", marke="Michelin", modell="Primacy 4", preis="89,90 €")
    gen  = StickerGenerator(cfg)
    path = gen.save(tire, out_dir="/tmp/stickers")
    print(f"✅  #{tire.id_str}  {tire.grosse}  DOT {tire.dot_short}  →  {path}")
    print(f"🔗  QR URL: {cfg.qr_url_for(tire)}")

    if platform.system() == "Darwin":    subprocess.run(["open", path])
    elif platform.system() == "Linux":   subprocess.run(["xdg-open", path])
    elif platform.system() == "Windows": os.startfile(path)
