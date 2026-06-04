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
    "config.py",
]

# Файли відносно кореня проєкту (на рівень вище)
INCLUDE_ROOT = [
    "requirements.txt",
]

MAX_LINES = 500

output = ["# PROJECT CONTEXT — carwheel-bot\n"]

for rel_path in INCLUDE_APP:
    path = Path(rel_path)
    if not path.exists():
        print(f"[skip] {rel_path}")
        continue
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"\n... [{len(lines) - MAX_LINES} lines truncated]"]
    output.append(f"\n## app/{rel_path}\n```python\n" + "\n".join(lines) + "\n```\n")

for rel_path in INCLUDE_ROOT:
    path = Path("..") / rel_path
    if not path.exists():
        print(f"[skip] {rel_path}")
        continue
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"\n... [{len(lines) - MAX_LINES} lines truncated]"]
    output.append(f"\n## {rel_path}\n```\n" + "\n".join(lines) + "\n```\n")

out_file = Path("context_dump.md")
out_file.write_text("\n".join(output), encoding="utf-8")
print(f"Done: {out_file} ({out_file.stat().st_size // 1024}KB)")
