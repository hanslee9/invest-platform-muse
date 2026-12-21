"""회사 가이던스(실적 발표 때 회사가 직접 내놓는 다음 분기 전망).

무료 API로는 받을 수 없어 회사 발표문·실적 발표 콜에서 확인해 직접 넣습니다.
분기마다 실적 발표 뒤에 한 줄씩 추가하면 화면이 따라 바뀝니다. 가이던스를 내지 않는 회사(알파벳, 테슬라, 삼성전자 등)는 비워 둡니다.

항목
  quarter_end   그 분기의 마지막 날 (회사 회계 분기)
  label         화면에 보일 분기 이름
  revenue       매출 범위 (달러, 원 단위 숫자)  또는
  revenue_yoy   전년 같은 분기 대비 매출 증가율 범위(%) — 금액은 화면에서 전년 실적으로 계산
  gross_margin  매출총이익률 범위(%)
  eps           EPS 범위 (회사가 낼 때만)
  source        (출처 이름, 주소)
"""

GUIDANCE = {
    "AAPL": [
        dict(quarter_end="2026-09-30", label="FY26 4분기(2026년 7~9월)", revenue_yoy=(9, 11), gross_margin=(47, 48),
             source=("애플 3분기 실적 발표 콜(2026-07-30), MacRumors 정리",
                     "https://macrumors.com/2026/07/30/apple-3q-2026-earnings")),
        dict(quarter_end="2026-12-31", label="FY27 1분기(2026년 10~12월)", revenue_yoy=(7, 10), gross_margin=(45, 46),
             source=("애플 4분기 실적 발표 콜(2026-11-02), Motley Fool 녹취록",
                     "https://www.fool.com/earnings/call-transcripts/2026/11/02/apple-aapl-q4-2026-earnings-call-transcript/")),
    ],
    "NVDA": [
        dict(quarter_end="2026-10-25", label="FY27 3분기(2026년 8~10월)", revenue=(108.0e9 * 0.98, 108.0e9 * 1.02),
             gross_margin=(73.5, 74.5),
             source=("엔비디아 2분기 실적 발표문(2026-08)",
                     "https://nvidianews.nvidia.com/news/nvidia-announces-financial-results-for-second-quarter-fiscal-2027")),
        dict(quarter_end="2027-01-31", label="FY27 4분기(2026년 11월~2027년 1월, 1주 더 김)",
             revenue=(130.0e9 * 0.97, 130.0e9 * 1.03), gross_margin=(71.0, 72.0),
             source=("엔비디아 3분기 실적 발표문(2026-11)",
                     "https://nvidianews.nvidia.com/news/nvidia-announces-financial-results-for-third-quarter-fiscal-2027")),
    ],
}
