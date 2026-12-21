"""공통 HTTP: requests 실패 시 curl로 한 번 더 시도 (일부 PC는 파이썬 requests가 막힘)."""
import subprocess
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/csv,application/json,text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ko;q=0.8",
}


def http_get(url, params=None, timeout=10):
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return r.text
    except requests.HTTPError:
        raise
    except Exception as first:
        full = requests.Request("GET", url, params=params).prepare().url
        try:
            out = subprocess.run(
                ["curl", "-s", "-L", "--fail", "--max-time", str(timeout), "-A", UA, full],
                capture_output=True, text=True, timeout=timeout + 3,
            )
        except Exception:
            raise first
        if out.returncode != 0 or not out.stdout:
            raise first
        return out.stdout
