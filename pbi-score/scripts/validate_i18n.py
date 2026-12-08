"""Validate i18n translation files — checks key parity across all locale files."""
import json
import sys
from pathlib import Path

locales_dir = Path(__file__).parent.parent / "static" / "locales"
files = sorted(locales_dir.glob("*.json"))

if len(files) < 2:
    print("ERROR: Need at least 2 locale files")
    sys.exit(1)

data = {}
for f in files:
    with open(f, encoding="utf-8") as fh:
        data[f.stem] = set(json.load(fh).keys())

reference = "en"
errors = 0

for locale, keys in data.items():
    if locale == reference:
        continue
    missing = data[reference] - keys
    extra = keys - data[reference]
    if missing:
        print(f"MISSING in {locale}: {len(missing)} keys")
        for k in sorted(missing)[:10]:
            print(f"  - {k}")
        if len(missing) > 10:
            print(f"  ... and {len(missing) - 10} more")
        errors += len(missing)
    if extra:
        print(f"EXTRA in {locale}: {len(extra)} keys")
        for k in sorted(extra)[:10]:
            print(f"  - {k}")
        if len(extra) > 10:
            print(f"  ... and {len(extra) - 10} more")
        errors += len(extra)

if errors:
    print(f"\nFAILED: {errors} issues found")
    sys.exit(1)
else:
    print(f"OK: {len(files)} locale files, {len(data[reference])} keys each, all match")
