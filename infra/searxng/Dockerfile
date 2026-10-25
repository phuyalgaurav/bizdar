FROM docker.io/searxng/searxng@sha256:5ed0323b5f5f8701264ef65e239a2bd83cb57098f2b971fa30bf79c06eeae271
COPY patch_duckduckgo.py /tmp/patch_duckduckgo.py
RUN /usr/local/searxng/.venv/bin/python /tmp/patch_duckduckgo.py && rm /tmp/patch_duckduckgo.py
COPY bounded_search.py /usr/local/searxng/searx/bizdar_bounded.py
COPY patch_bounded_search.py /tmp/patch_bounded_search.py
RUN /usr/local/searxng/.venv/bin/python /tmp/patch_bounded_search.py && rm /tmp/patch_bounded_search.py
