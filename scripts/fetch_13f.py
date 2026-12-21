"""내 PC에서 분기마다 한 번:  python scripts/fetch_13f.py --push
(GitHub Actions에서도 실행 가능하지만 2026-12 현재 SEC가 GitHub 서버를 막음)
 대표 기관 13F(최근 2개 분기)를 SEC에서 받아 data/13f/<CIK>.json으로 저장.
SEC는 클라우드 서버를 막아서, 받은 파일을 저장소에 넣고 앱은 그 파일을 읽습니다.
SEC 연락처는 환경변수 SEC_USER_AGENT 또는 .streamlit/secrets.toml에서 읽습니다(파일·기록에 남기지 않음)."""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config.institutions import INSTITUTIONS  # noqa: E402
from sources import sec  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "13f")


def _local_secret():
    """내 PC에서 실행할 때: .streamlit/secrets.toml의 SEC_USER_AGENT를 읽음 (저장소에는 올라가지 않는 파일)."""
    path = os.path.join(os.path.dirname(OUT), "..", ".streamlit", "secrets.toml")
    try:
        import tomllib
        with open(path, "rb") as f:
            return tomllib.load(f).get("SEC_USER_AGENT")
    except Exception:
        return None


def push_changes():
    import subprocess
    root = os.path.dirname(os.path.dirname(OUT))
    subprocess.run(["git", "add", "data/13f"], cwd=root, check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=root).returncode == 0:
        print("바뀐 13F 없음 - 올릴 것 없음")
        return
    subprocess.run(["git", "commit", "-m", "13F 자료 갱신"], cwd=root, check=True)
    subprocess.run(["git", "push"], cwd=root, check=True)
    print("저장소에 올렸습니다. 몇 분 뒤 앱에 반영됩니다.")


def main():
    if not os.environ.get("SEC_USER_AGENT") and _local_secret():
        os.environ["SEC_USER_AGENT"] = _local_secret()
    if not os.environ.get("SEC_USER_AGENT"):
        print("SEC_USER_AGENT가 비어 있습니다. 저장소 Settings → Secrets and variables → Actions에 넣어 주세요.")
        return 1
    print("연락처 값 모양:", sec.ua_shape())
    os.makedirs(OUT, exist_ok=True)
    ok, fail = 0, 0
    for cik, ko, _ in INSTITUTIONS:
        path = os.path.join(OUT, f"{cik}.json")
        try:
            name, fl = sec.filings_13f(cik, 2)
            if not fl:
                raise sec.SecError("13F 없음")
            old = {}
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    old = json.load(f)
            if [x["acc"] for x in old.get("filings", [])] == [x["acc"] for x in fl]:
                print(f"{ko}: 바뀐 공시 없음 ({fl[0]['period']})")
                ok += 1
                continue
            cur = sec.holdings(cik, fl[0]["acc"])
            prev = sec.holdings(cik, fl[1]["acc"]) if len(fl) > 1 else {}
            data = {"cik": cik, "sec_name": name, "filings": fl, "cur": cur, "prev": prev,
                    "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            print(f"{ko}: {fl[0]['period']} 분기 {len(cur)}종목 저장")
            ok += 1
        except Exception as e:
            print(f"{ko}: 실패 - {type(e).__name__}: {str(e)[:200]}")
            fail += 1
    print(f"완료: 성공 {ok}, 실패 {fail}")
    if ok and "--push" in sys.argv:
        push_changes()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
