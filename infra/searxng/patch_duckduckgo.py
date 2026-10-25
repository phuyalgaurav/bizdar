"""Guard a non-result tile in the pinned upstream HTML parser.

Upstream indexes h2/a/@href without checking whether a web-result contains an
anchor. A no-results tile can therefore discard a complete provider response.
This only skips tiles that contain no result URL; transport/captcha errors retain
upstream behavior. The expected snippet check fails a changed upstream build.
"""

from pathlib import Path

path = Path("/usr/local/searxng/searx/engines/duckduckgo.py")
source = path.read_text()
old = '        _title = eval_xpath(div_result, ".//h2/a")\n'
new = (
    '        if not eval_xpath(div_result, ".//h2/a/@href"):\n'
    '            continue\n'
    + old
)
if source.count(old) != 1:
    raise SystemExit("Pinned DuckDuckGo parser differs; review the compatibility patch")
path.write_text(source.replace(old, new))
# The image ships unchecked hash bytecode; source edits alone are ignored.
for cached in (path.parent / "__pycache__").glob("duckduckgo.*.pyc"):
    cached.unlink()
