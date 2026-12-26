import ast
from pathlib import Path

patch_file = Path("apply_phase10a_image_patch.py")
module_file = Path("backend/app/services/media_image.py")
temporary_file = module_file.with_suffix(".py.recovery.tmp")

tree = ast.parse(patch_file.read_text(encoding="utf-8-sig"))

image_source = None
for node in tree.body:
    if isinstance(node, ast.Assign):
        if any(
            isinstance(target, ast.Name) and target.id == "image_adapter"
            for target in node.targets
        ):
            image_source = ast.literal_eval(node.value)
            break

if not image_source:
    raise SystemExit("Could not recover original image adapter source.")

if "class ImageConversionError" not in image_source:
    raise SystemExit("Recovered source is incomplete.")

if "class PillowImageAdapter" not in image_source:
    raise SystemExit("Pillow adapter class missing.")

image_source = image_source.replace(
    "import os\nimport warnings\n",
    "import io\nimport os\nimport warnings\n",
    1,
)

old_verification = '''            with Image.open(temp_path) as check:
                if check.format != image_format:
                    raise ImageConversionError(
                        "Output verification detected an unexpected format."
                    )
                if check.width * check.height > self.max_pixels:
                    raise ImageConversionError("Output pixel limit exceeded.")
                check.load()

            size = temp_path.stat().st_size
'''

new_verification = '''            # Verify from memory to avoid Windows file-handle locks.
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

if image_source.count(old_verification) != 1:
    raise SystemExit("Expected original verification block not found exactly once.")

image_source = image_source.replace(old_verification, new_verification, 1)

compile(image_source, str(module_file), "exec")

temporary_file.write_text(image_source, encoding="utf-8")
temporary_file.replace(module_file)

print("RECOVERY SUCCESS")
print("Restored module bytes:", module_file.stat().st_size)
print("Pillow adapter and error class:", "verified")
print("Windows-compatible in-memory output verification: verified")
