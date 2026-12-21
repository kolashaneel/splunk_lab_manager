import re
import subprocess
import sys
import time

ENTERPRISE_PAGES = [
    "https://www.splunk.com/en_us/download/splunk-enterprise.html",
    "https://www.splunk.com/en_us/download/previous-releases.html",
]

UF_PAGES = [
    "https://www.splunk.com/en_us/download/universal-forwarder.html",
    "https://www.splunk.com/en_us/download/previous-releases-universal-forwarder.html",
]

ENTERPRISE_URL_PATTERN = re.compile(
    r"https://download\.splunk\.com/products/splunk/releases/"
    r"(?P<version>\d+\.\d+(?:\.\d+)*)/linux/[^\s\"'<>]+\.(?:tgz|tar\.gz)(?=[\"'&\s<>]|$)"
)

UF_URL_PATTERN = re.compile(
    r"https://download\.splunk\.com/products/universalforwarder/releases/"
    r"(?P<version>\d+\.\d+(?:\.\d+)*)/linux/[^\s\"'<>]+\.(?:tgz|tar\.gz)(?=[\"'&\s<>]|$)"
)


def parse_version(ver: str) -> tuple[int, ...]:
    return tuple(int(p) for p in ver.split("."))


def fetch_html(url: str, retries: int = 3) -> str:
    cmd = [
        "curl",
        "-4",                   # Force IPv4 to avoid IPv6 connect hangs
        "--http1.1",            # Avoid intermittent HTTP/2 stalls behind Akamai
        "-fsSL",
        "--connect-timeout", "5",
        "--max-time", "15",
        url,
    ]

    last_error = ""
    for attempt in range(1, retries + 1):
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=20,     # Hard Python-side ceiling if curl/DNS hangs
            )
            if result.returncode == 0:
                return result.stdout
            last_error = f"exit {result.returncode}: {result.stderr.strip()}"
        except subprocess.TimeoutExpired:
            last_error = "subprocess timed out after 20s"

        if attempt < retries:
            time.sleep(1.5 * attempt)

    raise RuntimeError(
        f"Failed to fetch {url} after {retries} attempts ({last_error})")


def _get_versions(
    pages: list[str],
    pattern: re.Pattern[str],
    arch_filters: tuple[str, ...] = ("amd64", "x86_64"),
) -> dict[str, str]:
    versions: dict[str, str] = {}

    for page in pages:
        html = fetch_html(page)
        for match in pattern.finditer(html):
            url = match.group(0)
            ver = match.group("version")
            if any(a in url.lower() for a in arch_filters):
                versions[ver] = url

    return dict(
        sorted(versions.items(), key=lambda item: parse_version(
            item[0]), reverse=True)
    )


def get_all_splunk_versions(
    arch_filters: tuple[str, ...] = ("amd64", "x86_64"),
) -> dict[str, str]:
    return _get_versions(ENTERPRISE_PAGES, ENTERPRISE_URL_PATTERN, arch_filters)


def get_all_uf_versions(
    arch_filters: tuple[str, ...] = ("amd64", "x86_64"),
) -> dict[str, str]:
    return _get_versions(UF_PAGES, UF_URL_PATTERN, arch_filters)


if __name__ == "__main__":
    try:
        mode = sys.argv[1].lower() if len(sys.argv) > 1 else "enterprise"
        all_versions = (
            get_all_uf_versions() if mode == "uf" else get_all_splunk_versions()
        )
        for ver, url in all_versions.items():
            print(f"{ver:<12} -> {url}")
    except KeyboardInterrupt:
        print("\nCancelled by user.", file=sys.stderr)
        sys.exit(130)