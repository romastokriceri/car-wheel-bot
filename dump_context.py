# dump_context.py — кидай в /Users/roman/Desktop/carwheel-bot/app/
from pathlib import Path

# Файли відносно папки app/ (звідси запускаємо)
INCLUDE_APP = [
    "bot.py",
    "vision.py",
    "sheets.py",
    "photos_sheet.py",
    "cloudinary_handler.py",
    "post_generator.py",
    "wheel_database.py",
    "image_processor.py",
    "sticker_generator.py",
    "config.py",
    "voice_handler.py",
]

# Файли відносно кореня проєкту (на рівень вище)
INCLUDE_ROOT = [
    "requirements.txt",
]

# Ліміт рядків на файл (0 = без ліміту)
MAX_LINES = 0

output = ["# PROJECT CONTEXT — carwheel-bot\n"]

for rel_path in INCLUDE_APP:
    path = Path(rel_path)
    if not path.exists():
        print(f"[skip] {rel_path}")
        continue
    lines = path.read_text(encoding="utf-8").splitlines()
    if MAX_LINES and len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"\n... [{len(lines) - MAX_LINES} lines truncated]"]
    output.append(f"\n## app/{rel_path}\n```python\n" + "\n".join(lines) + "\n```\n")
    print(f"[ok] {rel_path} ({len(lines)} lines)")

for rel_path in INCLUDE_ROOT:
    path = Path("..") / rel_path
    if not path.exists():
        print(f"[skip] {rel_path}")
        continue
    lines = path.read_text(encoding="utf-8").splitlines()
    output.append(f"\n## {rel_path}\n```\n" + "\n".join(lines) + "\n```\n")
    print(f"[ok] {rel_path} ({len(lines)} lines)")

out_file = Path("context_dump.md")
out_file.write_text("\n".join(output), encoding="utf-8")
print(f"\nDone: {out_file} ({out_file.stat().st_size // 1024}KB)")
