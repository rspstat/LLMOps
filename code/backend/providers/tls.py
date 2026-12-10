"""One TLS context for every HTTP client the providers make.

A provider makes a client for each call, and httpx builds a new context for every client that is
not given one: it reads the whole certificate bundle, synchronously, on the event loop (about
200 ms on Windows and 5 ms in the container, measured 2026-12-10). The context is the one httpx
would have built itself (`SSL_CERT_FILE` / `SSL_CERT_DIR`, otherwise certifi).
"""

import functools
import ssl

import httpx


@functools.cache
def ssl_context() -> ssl.SSLContext:
    return httpx.create_ssl_context()
