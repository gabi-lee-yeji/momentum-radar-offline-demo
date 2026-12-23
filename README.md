# Momentum Radar — CSV 데이터 검증·리포트 자동화 데모

Python 기반의 오프라인 데이터 처리 및 조회 API | 독립 공개 데모 · 가상 데이터 전용

## 문제 정의

- 반복적으로 시계열 데이터를 엑셀·CSV로 확인하는 리서치 담당자의 수동 데이터 정리·누락 확인 작업 감소.
- 동일한 기준의 조건 계산, 결과 파일 생성, 조회 화면 업데이트를 일괄 실행하여 반복 리포트 작성 시간 절감 목적 (실측 시간 절감률 미측정).

## 구성

```text
가상 CSV / 로컬 입력 CSV
    → 데이터 정규화·품질 점검
    → 조건 계산·후보 선별·시뮬레이션
    → CSV / JSON 리포트 · FastAPI 조회 · 로컬 대시보드
```

- **Python 3.10+, pandas, NumPy**: 날짜·종목별 데이터 정규화, 결측·가격 급변 점검, 조건 계산 및 결과 파일 생성.
- **FastAPI, Uvicorn, HTML**: 조회 API 및 로컬 대시보드 구현. 처리 로직과 조회 인터페이스 분리.
- **pytest**: 입력, 조건 계산, 미래 데이터 참조 방지, 설정 및 결과 검증용 테스트 구성.

핵심 구현: [입력·정규화](src/kr_momentum/daily.py) · [품질 점검](src/kr_momentum/daily_quality.py) · [조건 계산](src/kr_momentum/swing.py) · [CLI](src/kr_momentum/cli.py) · [조회 API](src/kr_momentum/api.py) · [대시보드](src/kr_momentum/dashboard.html)

## 실행 방법

아래처럼 독립 데모 저장소를 내려받아 저장소 루트에서 실행. Python 3.10 이상 필요. Windows에서는 가상환경 활성화 시 `.venv\Scripts\activate` 사용.

```bash
git clone https://github.com/gabi-lee-yeji/momentum-radar-offline-demo.git
cd momentum-radar-offline-demo
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'

# 가상 일별 OHLCV 생성 및 리포트 작성
kr-momentum demo-swing --data-dir data --output reports_swing

# 품질 점검 및 기준 시점의 조건 후보 추출
kr-momentum audit-daily --bars data/sample_daily.csv --output reports_swing/quality.csv
kr-momentum watchlist-swing --bars data/sample_daily.csv \
  --as-of 2026-10-21T16:20:00+09:00 --output reports_swing/watchlist.json

# 조회 화면 실행
uvicorn kr_momentum.api:app --host 127.0.0.1 --port 8000
```

- 대시보드: http://127.0.0.1:8000/dashboard
- API 문서: http://127.0.0.1:8000/docs
- 테스트: 별도 터미널에서 `python -m pytest -q`.

## 샘플 출력

가상 데이터 6종 × 98개 거래 세션(총 588행)으로 수행한 품질 점검 결과.

```json
{
  "rows": 6,
  "status": { "PRELIMINARY_OK": 6 },
  "file": "reports_swing/quality.csv"
}
```

| 결과물 | 경로 |
| --- | --- |
| 입력 데이터 | [`data/sample_daily.csv`](data/sample_daily.csv) |
| 품질 검증 결과 | `reports_swing/quality.csv` · [실행 샘플 CSV](demo-output/quality.csv) |
| 후보 선별 결과 | `reports_swing/watchlist.json` |
| 조건별 비교 및 시뮬레이션 | `reports_swing/comparison.json`, `signals_swing_pullback.csv`, `trades_swing_pullback.csv`, `equity_swing_pullback.csv` (모두 `reports_swing/`) |
| 조회 화면 | 로컬 `/dashboard` · [화면 소스](src/kr_momentum/dashboard.html) |

생성 결과는 가상 데이터 기반의 기능 확인용. 품질 상태 `PRELIMINARY_OK`는 예비 점검 결과이며 원본 데이터의 정확성 또는 실제 투자 성과 보장 아님.

## 실제 데모 실행 화면

2026-12-23 기준 독립 데모의 로컬 서버(127.0.0.1)를 가상 데이터로 실행한 실제 브라우저 캡처.

### 1. 대시보드

![가상 데이터 기반 Momentum Radar 대시보드](docs/screenshots/dashboard.png)

가상 데이터 기준일, 테마 활동 및 장 마감 관찰 후보 5건.

### 2. 실제 API 응답

![Swagger UI GET /eod/meta HTTP 200 응답](docs/screenshots/api-docs.png)

Swagger UI에서 `GET /eod/meta`를 직접 실행한 HTTP 200 응답. `data_source=SYNTHETIC_DEMO`, `trading_enabled=false` 확인.

[캡처·검수 가이드](docs/screenshots/README.md) · [실제 캡처 실행 기록](https://github.com/gabi-lee-yeji/momentum-radar-offline-demo/actions/runs/51311021628)

## 검증

```bash
python -m pytest -q
```

- [GitHub Actions 실행 결과](https://github.com/gabi-lee-yeji/momentum-radar-offline-demo/actions/runs/51240111500): pytest 10건 및 HTTP 8개 경로 서브테스트 통과 (초기 공개 데모 커밋 기준).
- [공개 범위 및 릴리스 체크리스트](docs/public-demo-scope.md)

## 구현 범위와 제한

- 외부 API 연결 없이 파일 처리·예비 품질 점검·리포트 생성·조회 재현 가능.
- 외부 API 연동, 자격증명, 데이터 수집기, DB 및 주문 기능 제외. API는 로컬 샘플 CSV만 조회.
- 자동 스케줄링·운영 인증·서비스 공개 배포 미구현.
- 예제 결과는 가상 데이터만 사용. 실제 고객 데이터, 수익률·절감률 성과, 운영 환경 증거 미포함.

이 저장소는 독립된 오프라인 데모이며 원본 프로젝트의 Git 이력과 비공개 구성은 포함하지 않음.
