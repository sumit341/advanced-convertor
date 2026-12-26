from pathlib import Path

p = Path("backend/app/services/media_image.py")
s = p.read_text(encoding="utf-8")

old_import = "import os\nimport warnings\n"
new_import = "import io\nimport os\nimport warnings\n"

if s.count(old_import) != 1:
    raise SystemExit("Unexpected import section; no changes made.")

s = s.replace(old_import, new_import, 1)

old = '''            with Image.open(temp_path) as check:
                if check.format != image_format:
                    raise ImageConversionError(
                        "Output verification detected an unexpected format."
                    )
                if check.width * check.height > self.max_pixels:
                    raise ImageConversionError("Output pixel limit exceeded.")
                check.load()

            size = temp_path.stat().st_size
'''

new = '''            # Verify from memory so Pillow cannot retain a Windows file
            # handle on the temporary file during atomic publication.
            with temp_path.open("rb") as output_file:
                output_bytes = output_file.read()

            with Image.open(io.BytesIO(output_bytes)) as check:
                if check.format != image_format:
                    raise ImageConversionError(
                        "Output verification detected an unexpected format."
                    )
                if check.width * check.height > self.max_pixels:
                    raise ImageConversionError("Output pixel limit exceeded.")
                check.load()
                verified_size = check.width * check.height

            size = temp_path.stat().st_size
            if verified_size < 1:
                raise ImageConversionError("Output image dimensions are invalid.")
'''

if s.count(old) != 1:
    raise SystemExit("Expected TIFF verification block not found exactly once.")

s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8", newline="\\n")
print("Updated TIFF output verification to use an in-memory stream.")
