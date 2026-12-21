"""7번 ③ 기관 리포트 바로가기. (이름, 주소, 메모). 2026-12-21에 사용자 PC의 Chrome에서 하나씩 열어 확인함.
주소가 바뀌면 여기만 고치면 됩니다."""
CHECKED = "2026-12-21"

LINKS = {
    "증권사": [
        ("삼성증권 · 오늘의 투자정보", "https://www.samsungpop.com/v2/today-invest", ""),
        ("미래에셋증권 · 리서치 리포트", "https://securities.miraeasset.com/bbs/board/message/list.do?categoryId=1521", ""),
        ("한국투자증권 · 리서치", "https://securities.koreainvestment.com/main/research/research/Search.jsp", ""),
        ("DS투자증권 · 투자전략/경제분석", "https://www.ds-sec.co.kr/bbs/board.php?bo_table=sub03_03", ""),
        ("유안타증권 · 리서치", "https://www.myasset.com/myasset/research/RS_0000000_M.cmd", ""),
    ],
    "공공 정책기관": [
        ("한국은행 · 일일 금융외환시장 동향", "https://www.bok.or.kr/portal/singl/newsData/list.do?menuNo=201109",
         "예전 주소는 '준비 중' 화면이라 새 주소로 바꿈"),
        ("국제금융센터(KCIF) · 국제금융속보", "https://www.kcif.or.kr/annual/newsflashList", ""),
        ("자본시장연구원(KCMI) · 최신보고서", "https://www.kcmi.re.kr/report/report_list", "예전 주소는 403 오류라 새 주소로 바꿈"),
    ],
    "민간 연구소": [
        ("KB경영연구소 · 연구보고서", "https://www.kbfg.com/kbresearch/report/reportList.do", ""),
        ("LG경영연구원 · 분석 보고서", "https://www.lgbr.co.kr/business/list.do", ""),
        ("우리금융경영연구소 · 연구보고서", "https://www.wfri.re.kr/ko/web/research_report/research_report.php", "첫 화면 대신 보고서 목록으로 바꿈"),
        ("현대경제연구원 · 연구보고서", "https://www.hri.co.kr/kor/report", "하나금융연구소 사이트가 접속되지 않아 대신 넣음"),
    ],
    "포털 / 해외": [
        ("네이버 금융 · 리서치", "https://finance.naver.com/research/", "점검 도구로 열 수 없어 확인하지 못함"),
        ("야후파이낸스", "https://finance.yahoo.com", ""),
        ("Axios Markets", "https://www.axios.com/newsletters/axios-markets", ""),
        ("Morning Brew · All Stories", "https://www.morningbrew.com/stories", "예전 주소는 구독 화면으로 넘어가 기사 목록으로 바꿈"),
        ("Seeking Alpha · Wall Street Breakfast", "https://seekingalpha.com/market-news/wall-street-breakfast", ""),
        ("The Daily Upside", "https://www.thedailyupside.com", ""),
    ],
}

# 예전 목록에 있었지만 뺀 곳
REMOVED = [("하나금융연구소", "https://www.hanaif.re.kr/", "사용자 PC에서도 접속 시간 초과(사이트 응답 없음)")]
