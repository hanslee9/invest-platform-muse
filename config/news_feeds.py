"""7번 헤드라인 뉴스에서 읽는 RSS 주소. 제목·출처·시각·링크만 보여 주고 기사 본문은 가져오지 않음.
안 되는 주소는 화면 맨 아래 진단 표에 이유가 나오니, 여기서 빼거나 바꾸면 됩니다."""
from urllib.parse import quote

_CNBC = "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id="


def gnews(q, lang="ko"):
    if lang == "ko":
        return f"https://news.google.com/rss/search?q={quote(q)}+when:2d&hl=ko&gl=KR&ceid=KR:ko"
    return f"https://news.google.com/rss/search?q={quote(q)}+when:2d&hl=en-US&gl=US&ceid=US:en"


# (구분, 출처 이름, 주소)
FEEDS = [
    ("해외", "CNBC 주요 뉴스", _CNBC + "100003114"),
    ("해외", "CNBC 경제", _CNBC + "20910258"),
    ("해외", "CNBC 시장", _CNBC + "15839069"),
    ("해외", "MarketWatch 주요 뉴스", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("해외", "WSJ 시장", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
    ("해외", "BBC 경제", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("해외", "미국 연준 보도자료", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("해외", "Google 뉴스(영문 경제)", gnews("stock market OR economy OR Fed", "en")),
    ("국내", "연합뉴스 경제", "https://www.yna.co.kr/rss/economy.xml"),
    ("국내", "연합뉴스 마켓", "https://www.yna.co.kr/rss/market.xml"),
    ("국내", "한국경제(Google 뉴스 경유)", gnews("site:hankyung.com 경제 OR 증시 OR 금리")),   # 한경 RSS는 클라우드 서버를 막음(403)
    ("국내", "매일경제 경제", "https://www.mk.co.kr/rss/30100041/"),
    ("국내", "매일경제 증권", "https://www.mk.co.kr/rss/50200011/"),
    ("국내", "Google 뉴스(국내 경제)", gnews("증시 OR 코스피 OR 금리 OR 환율")),
]

# 주제별 낱말 (영문은 대소문자 무시, 단어 단위로 찾음)
TOPICS = {
    "금리·채권": ["금리", "국채", "채권", "rate", "rates", "yield", "yields", "Treasury", "Treasuries", "bond", "bonds"],
    "연준·한은": ["연준", "파월", "한은", "한국은행", "금통위", "FOMC", "Fed", "Powell", "central bank"],
    "물가": ["물가", "인플레", "inflation", "CPI", "PCE", "prices"],
    "고용": ["고용", "실업", "취업", "jobs", "payrolls", "unemployment", "jobless", "labor"],
    "관세·무역": ["관세", "무역", "수출", "수입", "tariff", "tariffs", "trade", "exports", "imports"],
    "환율·달러": ["환율", "달러", "원화", "엔화", "dollar", "yen", "currency", "FX"],
    "AI·반도체": ["AI", "반도체", "HBM", "엔비디아", "chip", "chips", "semiconductor", "semiconductors", "Nvidia"],
    "유가·에너지": ["유가", "원유", "석유", "OPEC", "oil", "crude", "gas"],
    "실적": ["실적", "영업이익", "순이익", "매출", "earnings", "revenue", "profit", "guidance"],
    "중국": ["중국", "China", "Chinese", "Beijing"],
    "경기 둔화": ["침체", "둔화", "경기 하강", "recession", "slowdown", "downturn"],
    "부동산": ["부동산", "집값", "아파트", "주택", "housing", "home sales", "mortgage"],
}

# 관심 종목 뉴스에서 주의 표시할 낱말
ALERT_WORDS = ["하향", "급락", "폭락", "소송", "리콜", "조사", "제재", "적자", "감산", "손실",
               "downgrade", "downgrades", "plunge", "plunges", "tumble", "tumbles", "lawsuit", "probe",
               "recall", "investigation", "sanction", "loss", "slump", "slumps", "sink", "sinks"]
