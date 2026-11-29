"""The public GitHub issues transport. Run in a child to bound wall-clock time."""

import http.client
import re
import ssl
import sys


HOST = "api.github.com"
MAX_DOCUMENT = 512 * 1024
TIMEOUT = 10


def issue_request(repository, number):
    owner, separator, name = repository.partition("/")
    if (not separator or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", owner)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) or name in (".", "..")):
        raise ValueError("Use a GitHub repository in OWNER/REPO form")
    if not isinstance(number, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", number) or int(number) > 2**31 - 1:
        raise ValueError("Use a positive GitHub issue number up to 2147483647")
    return f"/repos/{owner}/{name}/issues/{number}"


def get(repository, number):
    path = issue_request(repository, number)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    connection = http.client.HTTPSConnection(HOST, timeout=TIMEOUT / 2, context=context)
    try:
        connection.request("GET", path, headers={"Accept": "application/vnd.github+json",
                                                  "X-GitHub-Api-Version": "2022-11-28",
                                                  "User-Agent": "Orchestration-Issue-Intake"})
        with connection.getresponse() as response:
            if response.status != 200:
                # Reporting the status avoids relaying server-provided markup or secrets.
                raise ValueError(f"GitHub returned HTTP {response.status} for the public issue")
            if response.length is not None and response.length > MAX_DOCUMENT:
                raise ValueError("GitHub issue response exceeds 512 KiB")
            remaining = response.length
            raw = response.read(MAX_DOCUMENT + 1)
            if len(raw) > MAX_DOCUMENT:
                raise ValueError("GitHub issue response exceeds 512 KiB")
            if remaining is not None and len(raw) != remaining:
                raise ValueError("GitHub returned an incomplete issue response")
            return raw
    except (OSError, http.client.HTTPException) as error:
        raise ValueError("Could not read the public GitHub issue over HTTPS") from error
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(get(*sys.argv[1:]))
    except ValueError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
