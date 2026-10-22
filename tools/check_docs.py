"""Check repository documentation links and fences without contacting external sites."""

import re
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r'!?\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+"[^"]*")?\s*\)')


def prose(path):
    lines = []
    fence = None
    for line in path.read_text().splitlines():
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            value = marker[1]
            if fence is None:
                fence = value
            elif value[0] == fence[0] and len(value) >= len(fence):
                fence = None
        elif fence is None:
            lines.append(line)
    return "\n".join(lines), fence is not None


def anchors(path):
    counts = Counter()
    result = set()
    text, _ = prose(path)
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", text, re.M):
        slug = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        number = counts[slug]
        result.add(f"{slug}-{number}" if number else slug)
        counts[slug] += 1
    result.update(re.findall(r'\bid=["\']([^"\']+)["\']', text))
    return result


def main():
    files = sorted(
        set(ROOT.glob("*.md"))
        | set((ROOT / "docs").rglob("*.md"))
        | set((ROOT / "contracts").rglob("*.md"))
    )
    errors = []
    checked = 0
    for path in files:
        text, unclosed = prose(path)
        label = path.relative_to(ROOT)
        if unclosed:
            errors.append(f"{label}: unclosed code fence")
        for match in LINK.finditer(text):
            target = match[1] or match[2]
            parsed = urlsplit(target)
            if parsed.scheme or parsed.netloc:
                continue
            resolved = (path.parent / unquote(parsed.path)).resolve() if parsed.path else path
            checked += 1
            if not resolved.exists():
                errors.append(f"{label}: missing link target {target}")
            elif parsed.fragment and resolved.suffix == ".md":
                if unquote(parsed.fragment) not in anchors(resolved):
                    errors.append(f"{label}: missing heading {target}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Documentation: {len(files)} files, {checked} local links, no broken links or fences")


if __name__ == "__main__":
    main()
