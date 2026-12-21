# 코드 작성 내용 요약

개인용 투자 정보 플랫폼(Streamlit)의 구조, 자료원, 설정, 알려진 한계, 고치고 늘리는 방법을 정리한 문서입니다.
(2026-12-20 기준 · 앱: https://invest-platform.streamlit.app/)

---

## 1. 한눈에 보기

- **목적:** 무료 공개 자료로 블룸버그 핵심 기능을 대신하는 개인용 대시보드.
- **구성:** 10개 카테고리 탭 + 자료 연결 점검 화면. 파이썬 약 5,700줄.
- **기술:** Streamlit(화면), Altair(차트), Plotly(시장 지도), pandas, requests, yfinance, lxml(위키백과 표). Streamlit Community Cloud에서 실행.
- **공통 표시 규칙 (모든 탭)**
  - 마이너스 숫자는 붉은 글씨 (카드·표·메모 문장).
  - 코드 대신 알아보기 쉬운 이름 (진단 표에만 원래 코드 병기).
  - 차트에 마우스를 올리면 값이 팝업으로 뜸.
  - 화면마다 출처 표기, 맨 아래 진단 표(받은 곳·오류·걸린 시간).
  - 자동 메모(🔴 경고 · 🟠 주의 · 🔵 참고)와 "메모 기준 보기".

---

## 2. 10개 탭

| 번호 | 탭 | 파일 | 주요 내용 | 자료원 |
|---|---|---|---|---|
| 1 | 거시지표 | `views/macro.py` | 물가·고용·성장·소비/생산/교역(미국·한국), 자동 메모 | FRED, OECD |
| 2 | 금리·채권 | `views/rates.py` | 수익률 곡선, 장단기 금리차, 한미 10년 금리, 정책금리, 신용 스프레드·실질금리 | FRED, ECOS(키 있으면 한국 국고채 곡선) |
| 3 | 경제 캘린더 | `views/calendar.py` | FOMC·금통위, 미국·한국 주요 지표 발표일(한국시간), 최근 결과 | `config/calendar_events.py`(공식 일정 직접 입력), FRED 발표 일정 |
| 4 | 실적·컨센서스 | `views/earnings.py` | 실적 발표일, 가이던스·컨센서스·실적 비교(매출·매출총이익·EPS), EPS 서프라이즈, 예상치 변화, 애널리스트 의견(3개월·1개월·1주·하루 전) | Yahoo(yfinance), 한투(국내 투자의견·추정실적), `config/guidance.py` |
| 5 | 밸류에이션 | `views/valuation.py` | 시가총액/GDP·토빈 Q 장기 위치, 이익수익률 vs 금리, 관심 종목 PER·PBR·PEG·52주 위치 | FRED, Yahoo, 한투 |
| 6 | 기관 보유 | `views/holdings.py` | 대표 기관 13F 분기 변화(보류), 관심 종목 기관 보유(Yahoo), 국내 외국인 보유·수급 | SEC EDGAR(차단), Yahoo, 한투 |
| 7 | 뉴스·브리핑 | `views/briefing.py` (하위 메뉴), `views/news.py` (②) | ① 오늘의 종합 브리핑: 지수·환율·금리 한 줄, 핵심 이슈 3~5개(API 키 있으면 Claude 요약, 없으면 주제별 규칙 요약), 관심 종목 뉴스 ② 헤드라인 뉴스: 주제별 헤드라인 수, 출처별 최신 헤드라인, 관심 종목 뉴스 ③ 기관 리포트 바로가기: 증권사·공공기관·민간 연구소·포털/해외 4열 | 언론사 RSS, Google 뉴스 RSS, yfinance, 한투 뉴스 제목, Claude(선택), `config/briefing_links.py` |
| 8 | 관심종목 | `views/watch.py` | 기간별 등락표, 등락 지도, 지수 대비 수익률, 종목 하나 자세히(4~7번 핵심 수치) | Yahoo 일별 가격, 한투(국내 현재가) |
| 9 | 미국 시장 지도 | `views/market_map.py` (`render_us`) | Finviz Map 형식: GICS 섹터 → 세부업종 → 종목 상자, 크기=시가총액, 색=1일/52주 등락, 마우스 팝업(현재가·시가총액·PER·PBR·52주·애널리스트·배당), 섹터 요약, 많이 오른/내린 종목 | Yahoo 종목 검색(yfinance screen), 위키백과 S&P 500 구성 |
| 10 | 한국 시장 지도 | `views/market_map.py` (`render_kr`) | 코스피·코스닥 섹터 → 종목 상자, 한글 이름, 팝업에 PER·PBR·52주(한투) | Yahoo 종목 검색·검색(한국어), 한투(관심 종목·상위 40개) |
| 전체 | AI 대화창 | `views/chat.py`, `core/context.py` | 모든 탭 오른쪽. 탭을 옮겨도 대화 유지, 질문 때 현재 화면의 수치·표·헤드라인을 함께 넘김(카드·표·메모가 그려질 때 자동 수집), 필요하면 웹 검색, 모델 선택(Haiku·Sonnet 기본·Opus 5.5)과 질문당 예상 요금, 키 없음·잔액 부족이면 '충전된 금액이 소진되어 답변드릴 수 없습니다' | Claude(`ANTHROPIC_API_KEY` 필요) |
| 설정 | 자료 연결 점검 | `views/connections.py` | 키가 들어 있는지, 실제로 응답하는지 확인(키 값은 보이지 않음) | 전체 |

관심 종목은 4번에서 바꾸면 같은 접속 안에서 5~8번이 그 목록을 이어받습니다. 기본값은 `config/watchlist.py`.

---

## 3. 폴더·파일 구조

```
app.py                     메뉴(8개 탭 + 설정), 홈 화면, 바뀐 모듈 다시 읽기(_reload_changed_modules)
requirements.txt           streamlit, pandas, requests, altair, tzdata, yfinance, plotly, lxml, anthropic
.streamlit/config.toml     화면 설정

core/                      모든 탭이 같이 쓰는 부분
  ui.py                    수치 카드, 선·막대 차트(마우스 팝업), 표(마이너스 빨강), 메모 상자, 색상
  context.py               AI 대화창에 넘길 현재 화면 자료 모음
  http.py                  접속 (requests 실패 시 curl로 재시도)
  secrets.py               Secrets 읽기, 오류 문장에서 키 값 가리기(scrub)

sources/                   자료원별 접속 코드 (화면 코드는 없음)
  fred.py  oecd.py  ecos.py  kosis.py  krx.py  dart.py
  kis.py                   한국투자증권 Open API (조회 주소만 허용, 초당 호출 한도 조절·재시도)
  yahoo.py                 yfinance: 실적·예상치·의견·목표가·요약 정보·기관 보유·일별 가격
  sec.py                   SEC EDGAR 13F
  news.py                  RSS 읽기(RSS 2.0·Atom), Yahoo 종목 뉴스, 한투 뉴스 제목
  sp500.py                 위키백과 S&P 500 구성 종목과 GICS 섹터·세부업종
  ai.py                    Claude(Anthropic API) 호출: 모델 3종·단가표(기본 Sonnet 5.5), 자동 사고, 거절 시 다른 모델로 이어 받기(Haiku 제외), 웹 검색, 요금 계산, 잔액 부족 안내

config/                    바꿀 일이 있는 목록·설정 (코드를 몰라도 여기만 고치면 됨)
  watchlist.py             관심 종목 기본값과 한글 이름
  macro_indicators.py      1번 지표 목록
  rates_series.py          2번 금리 시리즈 코드
  calendar_events.py       3번 일정표 (매년 갱신, 확인 출처 기록)
  guidance.py              4번 회사 가이던스 (실적 발표 뒤 직접 입력)
  institutions.py          6번 대표 기관(CIK)과 종목 CUSIP
  news_feeds.py            7번 RSS 주소, 주제 낱말, 주의 낱말
  benchmarks.py            8번 비교 지수
  market_map.py            9·10번 섹터 한글 이름, 색 범위, 종목 수·시가총액 하한
  briefing_links.py        7번 ③ 기관 리포트 주소 (2026-12-21 점검 결과 포함)

views/                     탭 화면 (탭 하나 = 파일 하나, render() 함수)
  macro.py rates.py calendar.py earnings.py valuation.py holdings.py news.py watch.py
  market_map.py            9·10번 시장 지도 (render_us, render_kr)
  briefing.py              7번 뉴스·브리핑 하위 메뉴
  chat.py                  앱 전체 오른쪽 AI 대화창
  connections.py           자료 연결 점검
  placeholder.py           준비 중 탭 자리 (지금은 안 씀)

scripts/fetch_13f.py       13F를 받아 data/13f/<CIK>.json으로 저장 (--push로 GitHub에 올림)
.github/workflows/fetch-13f.yml   위 스크립트를 GitHub Actions에서 수동 실행 (SEC 차단으로 자동 실행은 꺼 둠)
data/13f/                  저장된 13F 파일 (있으면 6번이 먼저 읽음)
```

---

## 4. 자료원과 Secrets

Secrets는 Streamlit Cloud → 앱 → Settings → Secrets에 넣습니다. **키 값은 이 저장소·화면·기록 어디에도 쓰지 않습니다.**

| Secrets 이름 | 자료원 | 쓰는 곳 | 없을 때 |
|---|---|---|---|
| `FRED_API_KEY` | FRED (미국 연준 세인트루이스) | 1·2·3·5번 | 키 없는 공개 주소로 받음 |
| `ECOS_API_KEY` | 한국은행 ECOS | 2번 한국 국고채 곡선 | 한국 금리는 OECD 월평균만 |
| `KIS_APP_KEY`, `KIS_APP_SECRET` | 한국투자증권 Open API | 4·5·6·7·8번 국내 종목 | 국내 종목은 Yahoo만 |
| `DART_API_KEY` | OpenDART | 4번 국내 실적(해외 서버에서 막힘) | 영향 없음 |
| `KOSIS_API_KEY` | 통계청 KOSIS | 연결 점검만 | 영향 없음 |
| `KRX_API_KEY` | KRX Open API | 연결 점검만 (키 없음) | 영향 없음 |
| `SEC_USER_AGENT` | SEC EDGAR 요청 머리글(이름·연락처) | 6번 13F | SEC가 거절 |
| `APP_PASSWORD` | (앱 자체) | 접속 비밀번호 | 비밀번호 없이 열림 |
| `ANTHROPIC_API_KEY` | Anthropic API (Claude) | 7번 종합 브리핑 요약, AI 대화창 (쓴 만큼 요금) | 브리핑은 규칙 기반 요약, 대화창은 '충전된 금액이 소진되어…' 답변 |

키가 필요 없는 자료원: Yahoo(yfinance), OECD, SEC EDGAR, 언론사·Google 뉴스 RSS, 위키백과.

**한국투자증권 사용 범위:** 조회 전용. `sources/kis.py`가 `/uapi/domestic-stock/v1/quotations/`와 `/finance/` 주소만 허용하고 주문·계좌 API는 부르지 않습니다.
쓰는 조회: 현재가(FHKST01010100), 투자자별 매매(FHKST01010900), 투자의견(FHKST663300C0), 추정실적(HHKST668300C0), 뉴스 제목(FHKST01011800), 손익계산서(FHKST66430200, 현재 거절됨).

---

## 5. 알려진 한계

| 항목 | 상태 | 영향과 대신 쓰는 것 |
|---|---|---|
| SEC 13F (6번 ①) | **보류.** Streamlit Cloud와 GitHub Actions 모두 SEC가 403으로 거절(클라우드 서버 차단) | Yahoo 상위 보유 기관 변화로 대신 표시. 개인 PC에서 `python scripts/fetch_13f.py --push`로 받아 올리면 앱이 그 파일을 읽음 |
| DART | 해외 서버(Streamlit Cloud)에서 막힘 | 국내 실적은 Yahoo 분기 손익과 한투 추정실적 사용 |
| ECOS | 최근 점검에서는 연결됨(12-18 기준금리 3.25% 받음). 해외 서버라 막힐 때가 있음 | 막히면 한국 금리는 OECD 월평균 |
| KRX | 키를 받지 못해 연결 안 됨 | 국내 가격은 한투·Yahoo |
| 한투 손익계산서 | "호출 전처리 오류"(OPSQ0001)로 거절 | 부르지 않음. Yahoo 분기 손익 사용 |
| 한투 현재가 vs 거래소 종가 | 장 마감 뒤 몇백~천 원 차이 (예: 12-18 삼성전자 177,800원 vs 178,100원). 원인 미확인 | 8번 표 아래 안내. 30% 넘게 다르면 Yahoo만 씀 |
| 한투 호출 한도 | 초당 한도를 넘으면 거절 | 0.3초 간격, 재시도, 실패 시 5분만 저장 |
| 한국경제 RSS | 클라우드 서버에 403 | Google 뉴스(site:hankyung.com)로 받음 |
| Yahoo | 가끔 빈 자료를 오류 없이 줌 | 빈 결과는 10분만 저장하고 다시 시도 |
| 뉴스 주제 분류 | 제목 낱말로만 나눔(본문 안 읽음). 관용구가 잘못 걸릴 수 있음 | `config/news_feeds.py`에서 낱말 조정 |
| 미국 가격 | 실시간 아님(최근 거래일 종가) | - |
| 기관 리포트 링크 | 하나금융연구소 사이트 접속 안 됨, 네이버 금융은 점검 도구로 확인 못 함 | 하나는 빼고 현대경제연구원으로 대체 |
| 시장 지도 시세 | Yahoo 시세는 15~20분 늦을 수 있음 | 장이 닫히면 마지막 종가 |
| 시장 지도 시가총액 | Yahoo는 주식 종류가 여럿이면 회사 전체 시가총액을 각 종류에 붙임 | 국내 우선주 제외, 미국 GOOGL·GOOG 같은 경우 하나만 표시 |
| 한국 지도 PER·PBR·52주 | Yahoo가 국내 종목에는 묶음으로 주지 않음 | 관심 종목과 시가총액 상위 40개만 한투에서 받아 팝업에 표시(직전 결산 연도 PER) |
| 한국 지도 배당수익률 | Yahoo가 특별배당을 연간으로 늘려 잡음(예: 삼성전자 10.58%) | 표시하지 않음 |

---

## 6. 저장(캐시) 시간

| 자료 | 저장 시간 | 실패하거나 비었을 때 |
|---|---|---|
| 실적·예상치·의견(Yahoo) | 6시간 | 10분 |
| 한투 국내 자료 | 6시간 | 5분 |
| 밸류에이션 요약 정보 | 6시간 | 10분 |
| 13F | 12시간 | 10분 |
| 뉴스, 일별 가격 | 15분 | 5분 |
| 시장 지도 시세(Yahoo 종목 검색) | 10분 | 5분 |
| S&P 500 구성 | 24시간 | 5분 |
| 국내 한글 이름(Yahoo 검색) | 7일 | 30분 |
| 국내 PER·PBR·52주(한투) | 6시간 | 30분 |

---

## 7. 고치고 늘리는 방법

- **관심 종목 기본값:** `config/watchlist.py`의 `DEFAULT`에 (Yahoo 코드, 한글 이름) 추가. 국내는 `005930.KS`, `035720.KQ` 형식.
- **지표·금리 시리즈:** `config/macro_indicators.py`, `config/rates_series.py`에 FRED 코드와 이름 추가.
- **경제 일정:** 매년 `config/calendar_events.py`에 새 일정 입력. 끝나기 60일 전부터 화면에 "갱신 필요" 메모가 뜸.
- **가이던스:** 실적 발표 뒤 `config/guidance.py`에 회사 발표값 입력.
- **뉴스 출처·주제:** `config/news_feeds.py`의 `FEEDS`(구분, 이름, 주소), `TOPICS`, `ALERT_WORDS` 수정. 안 되는 출처는 7번 진단 표에 이유가 나옴.
- **비교 지수:** `config/benchmarks.py`.
- **기관 리포트 링크:** `config/briefing_links.py` (주소가 바뀌면 여기만).
- **시장 지도:** 색 범위(±3%, ±50%), 국내 종목 수·시가총액 하한은 `config/market_map.py`.
- **대표 기관(13F):** `config/institutions.py`에 이름과 SEC CIK 추가.
- **새 탭 추가:**
  1. `views/새파일.py`에 `render()` 함수 작성 (공통 화면 조각은 `core/ui.py`의 `card`, `line_chart`, `show_table`, `memo_box`).
  2. 자료 접속은 `sources/`에, 바꿀 목록은 `config/`에.
  3. `app.py`의 `CATEGORIES`에 한 줄 추가.
- **시험:** 자료원을 가짜 함수로 바꿔 `streamlit.testing.v1.AppTest`로 화면을 돌려 봄 (오류 없음, 마이너스 빨강, 실패한 자료원이 있을 때 진단 표).
- **배포:** `main` 브랜치에 올리면 Streamlit Cloud가 자동으로 다시 실행. `app.py`가 바뀐 모듈만 다시 읽음.

## 8. 실행

- **로컬:** `pip install -r requirements.txt` 후 `streamlit run app.py`. 키는 `.streamlit/secrets.toml`에 (이 파일은 `.gitignore`로 올리지 않음).
- **클라우드:** share.streamlit.io → Create app → 이 저장소, Branch `main`, Main file `app.py`.
