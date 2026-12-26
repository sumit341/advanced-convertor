from pathlib import Path

path = Path("backend/app/services/storage.py")
text = path.read_text(encoding="utf-8")

old = '            raise StorageSpaceError("Unable to inspect available storage space.") from exc\n'
new = (
    '            raise StorageSpaceError(\n'
    '                "Unable to inspect available storage space."\n'
    '            ) from exc\n'
)

if text.count(old) != 1:
    raise SystemExit("Expected storage.py line not found exactly once.")

path.write_text(text.replace(old, new, 1), encoding="utf-8")
print("storage.py line-length issue fixed.")
