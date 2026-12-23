"""Send one OpenAI request inside the worker's bounded subprocess."""

import json
import signal
import sys
from enum import IntEnum
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from app.profiles.extractor import MAX_OUTPUT_BYTES

ENDPOINT = "https://api.openai.com/v1/responses"


class RequestExit(IntEnum):
    UNAVAILABLE = 1
    CONFIGURATION = 2
    INVALID_OUTPUT = 3


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main() -> int:
    payload = json.load(sys.stdin.buffer)
    request = Request(
        ENDPOINT,
        data=json.dumps(payload["body"], ensure_ascii=False).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {payload['key']}",
            "Content-Type": "application/json",
        },
    )
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(request) as response:
            raw = response.read(MAX_OUTPUT_BYTES + 1)
    except HTTPError as error:
        error.close()
        if error.code in {408, 429} or error.code >= 500:
            return RequestExit.UNAVAILABLE
        return RequestExit.CONFIGURATION
    except ValueError:
        # Header validation errors may contain the credential. Never print them.
        return RequestExit.CONFIGURATION
    except (OSError, HTTPException):
        return RequestExit.UNAVAILABLE

    if len(raw) > MAX_OUTPUT_BYTES:
        return RequestExit.INVALID_OUTPUT
    sys.stdout.buffer.write(raw)
    return 0


if __name__ == "__main__":
    # The request still has a deadline if its supervising worker exits.
    signal.setitimer(signal.ITIMER_REAL, float(sys.argv[1]))
    raise SystemExit(main())
