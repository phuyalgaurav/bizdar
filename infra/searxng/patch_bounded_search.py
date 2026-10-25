"""Fail-closed patches for the exact upstream sources in the pinned image."""

import ast
import inspect
from pathlib import Path

import curl_cffi.requests.utils

ROOT = Path("/usr/local/searxng/searx")


def replace(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise SystemExit(f"Pinned bounded-search patch target differs: {path.name}")
    path.write_text(source.replace(old, new))
    for cached in (path.parent / "__pycache__").glob(path.stem + ".*.pyc"):
        cached.unlink()


def wrap_method(path, name, prefix, suffix):
    source = path.read_text()
    tree = ast.parse(source)
    methods = [
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    if len(methods) != 1:
        raise SystemExit("Pinned online search method differs")
    method = methods[0]
    lines = source.splitlines(keepends=True)
    first = method.body[0].lineno - 1
    last = method.end_lineno
    body = "".join(lines[first:last])
    indent = " " * method.body[0].col_offset
    wrapped = (
        prefix.format(indent=indent)
        + "".join("    " + line if line.strip() else line for line in lines[first:last])
        + suffix.format(indent=indent)
    )
    replace(path, body, wrapped)


utils = Path(inspect.getfile(curl_cffi.requests.utils))
replace(utils, "    header_buffer = BytesIO()", "    header_buffer = HeaderBuffer()")
replace(utils, "        buffer = BytesIO()", "        buffer = BoundedBuffer()")
with utils.open("a") as stream:
    stream.write(
        "\nfrom searx.bizdar_bounded import BoundedBuffer, HeaderBuffer\n"
        'BIZDAR_SEARCH_PROFILE = "bounded-search-response-v1"\n'
    )

client = ROOT / "network/client.py"
replace(
    client,
    "    return AsyncClient(**kwargs)",
    "    from searx.bizdar_bounded import curl_options\n"
    "    kwargs['curl_options'] = curl_options(kwargs.get('curl_options'))\n"
    "    return AsyncClient(**kwargs)",
)
with client.open("a") as stream:
    stream.write('\nBIZDAR_SEARCH_PROFILE = "bounded-search-response-v1"\n')

network = ROOT / "network/__init__.py"
replace(
    network,
    '    """same as requests/requests/api.py request(...)"""',
    '    """same as requests/requests/api.py request(...)"""\n'
    "    from searx.bizdar_bounded import consume_request\n    consume_request()",
)
replace(
    network,
    '    """send multiple HTTP requests in parallel. Wait for all requests to finish."""',
    '    """send multiple HTTP requests in parallel. Wait for all requests to finish."""\n'
    '    raise ValueError("parallel per-engine requests are outside the bounded search profile")',
)
replace(
    network,
    "    generator = _stream_generator(method, url, **kwargs)",
    '    raise ValueError("streamed subrequests are outside the bounded search profile")\n'
    "    generator = _stream_generator(method, url, **kwargs)",
)
with network.open("a") as stream:
    stream.write('\nBIZDAR_SEARCH_PROFILE = "bounded-search-response-v1"\n')

transport = ROOT / "network/network.py"
source = transport.read_text()
first = source.index("    async def call_client(")
last = source.index("    async def request(", first)
old = source[first:last]
if "was_disconnected" not in old or "client.request(method, url" not in old:
    raise SystemExit("Pinned retry implementation differs")
new = """    async def call_client(
        self, stream: bool, method: str, url: str, **kwargs: t.Any
    ) -> SXNG_Response:
        if stream:
            raise ValueError("streaming is outside the bounded search profile")
        do_raise = Network.extract_do_raise_for_httperror(kwargs)
        client = await self.get_client(**Network.extract_kwargs_clients(kwargs))
        kwargs["allow_redirects"] = False
        response = await client.request(method.upper(), url, **kwargs)
        if 300 <= response.status_code < 400:
            raise RequestException("bounded search does not follow provider redirects")
        return self.patch_response(response, do_raise)

"""
replace(transport, old, new)
with transport.open("a") as stream:
    stream.write('\nBIZDAR_SEARCH_PROFILE = "bounded-search-response-v1"\n')

online = ROOT / "search/processors/online.py"
wrap_method(
    online,
    "_search_basic",
    "{indent}from searx.bizdar_bounded import begin_engine, end_engine\n"
    "{indent}begin_engine()\n{indent}try:\n",
    "{indent}finally:\n{indent}    end_engine()\n",
)
# The upstream tracker plugin downloads a rules list during app startup, outside
# any metered engine query. Keep provider URLs intact instead of starting that
# unbudgeted request. Inactive plugins are still initialized by this pinned build.
replace(
    ROOT / "plugins/tracker_url_remover.py",
    "        TRACKER_PATTERNS.init()\n        return True",
    "        return False  # No unmetered startup downloads in the search-only image.",
)
webapp = ROOT / "webapp.py"
replace(
    webapp,
    'if __name__ == "__main__":',
    "from searx.bizdar_bounded import install as install_bizdar_bounded\n"
    'install_bizdar_bounded(app, search)\n\nif __name__ == "__main__":',
)
