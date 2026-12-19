import re
from collections import Counter
from pathlib import Path

CSS = Path(__file__).resolve().parents[2] / "src" / "styles.css"


def test_page_overlay_classes_are_not_redefined_elsewhere():
    """Regression: the Selector's person chips once reused `.face`, which painted opaque boxes over every face in the page editor.
    Plain single-class selectors that style the editor canvas must be defined exactly once."""
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    heads = Counter(m.group(1) for m in re.finditer(r"(?:^|\})\s*\.([a-z][\w-]*)\s*\{", css))
    for name in ("face", "safe", "fold", "cell"):
        assert heads.get(name, 0) <= 1, f".{name} is styled {heads[name]} times - rename the newer one"
