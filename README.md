# 투핸즈 현금흐름

주식회사 투핸즈의 농협 법인통장과 카드 사용액을 읽어 월별 현금흐름을 보여주는 페이지입니다.

페이지: https://raw.githack.com/dusohn/twohands/main/site/index.html

화면은 dusohn/Cashflow와 같은 헤더, Dashboard·Cashflow·Cards 탭, 표 양식입니다. 숫자는 `main`의 `data/cashflow.json`을 읽습니다.

통장 잔액과 통장 입출금은 `data/bank_nh.json`입니다. 농협 법인통장(NH더퍼스트기업통장, 끝자리 6481) 빠른조회만 넣습니다. 계좌번호 전체, 비밀번호, 사업자번호는 저장하지 않습니다. 카드 사용액만 자비스에서 읽습니다. 카드대금은 결제 기준(전월 6일~당월 5일 사용분을 당월 25일 출금)입니다. 자비스를 읽지 못하면 `data/cashflow.json`에 마지막으로 저장한 카드 금액을 유지하고 통장은 그대로 갱신합니다. 자비스가 다시 붙어도 통장 숫자는 자비스로 바꾸지 않습니다.

예정 매출과 예정 지출은 화면에서 날짜와 공급가액을 입력한 뒤 저장하면 `data/plans.json`의 `sales`, `expenses`에 기록됩니다. 매일 갱신해도 그 파일은 유지됩니다. `data/vat_settled.json`에 적힌 신고월의 매출 부가세도 갱신 때 유지됩니다. 2026년 7–9월분은 10월 통장 출금 3,542,780원으로 이미 납부해서, 공급가액의 10%를 그 위에 다시 빼지 않습니다. 지출은 공급가액입니다. 그 달 통장 출금은 공급가액에 부가세 10%를 더한 금액이고, 매입세액은 1·4·7·10월 납부액에서 빼지 않습니다. 이미 지난 달의 예정 지출은 다시 반영하지 않습니다. 통장에 찍힌 입금이 예정 매출의 공급가액에 부가세 10%를 더한 금액과 같으면, 그 매출은 이미 들어온 것으로 보고 같은 금액을 다시 더하지 않습니다.

`data/statement.json`은 2026년 11월에 자비스가 멈춰 있을 때 적어 둔 현대카드 내역입니다. 갱신 스크립트는 이 파일을 읽지 않습니다. 그 카드 금액은 이미 `data/cashflow.json`에 있고, 자비스를 읽지 못하는 동안 그 값을 유지합니다.

로컬 화면은 `python3 scripts/serve_site.py`로 엽니다. 공개 페이지에서 저장하면 GitHub 이슈 창이 열리고, 그 이슈를 제출하면 Actions가 저장소 secret `TWOHANDS_TOCKEN`을 읽어 `data/plans.json`에 기록합니다. 토큰은 페이지에 넣지 않습니다. 이 secret에는 Contents 읽기 및 쓰기 권한이 있는 GitHub 토큰을 넣습니다.

## 통장 파일

매일 아침 한국시간 06:40 무렵, 다른 컴퓨터가 농협 기업뱅킹 빠른조회를 읽어 `data/bank_nh.json`을 `main`에 커밋합니다. 07:00 갱신 전에 그 커밋이 들어와 있어야 합니다. 파일에 들어 있는 달은 그 달 거래의 전체이고, 빠져 있는 달은 이미 게시된 통장 숫자를 유지합니다. 조회한 달에 거래가 없으면 `transactions`는 빈 목록입니다. 같은 거래가 두 번 있으면 한 번만 셉니다. 순서는 상관없습니다.

```json
{
  "account": "****6481",
  "queriedAt": "2026-11-25T13:43:24+09:00",
  "balance": 88114537,
  "available": 88114537,
  "transactions": [
    {
      "datetime": "2026-11-18T20:03:16+09:00",
      "deposit": 61600000,
      "withdrawal": 0,
      "balanceAfter": 88114537,
      "description": "E-하나은행",
      "memo": "(주)더린킨"
    }
  ]
}
```

`account`는 별과 끝 네 자리만 허용합니다. `queriedAt`과 `datetime`은 시간대가 있는 ISO 8601입니다. 금액은 원 단위 정수입니다. `balance`가 현재 통장 잔액이고, `available`은 출금가능액입니다. 화면의 거래 이름은 `memo`이고, 비어 있으면 `description`을 씁니다. 적요에 카드가 들어 있는 출금은 카드 대금으로, 부가세가 들어 있는 출금은 부가세 납부로 집계합니다. 적요에 정기예금이 들어 있는 출금은 지출이 아닙니다. 금리는 `data/deposits.json`에 둡니다. 원금과 세후 이자는 만기일에 다시 통장 입금으로 넣습니다. 이자는 1년 단리이고, 세전 이자에서 법인세 원천징수 14%와 지방소득세 1.4%(합계 15.4%)를 뗍니다.

## 카드대금 결제 기준

카드대금은 결제 기준입니다. 당월 25일 통장에서 나가는 카드대금은 전월 6일부터 당월 5일까지의 사용분입니다. 예를 들어 12월 25일 결제분은 11월 6일부터 12월 5일까지 쓴 금액입니다. 모든 날짜가 어느 한 결제주기에 들어갑니다.

- 끝난 결제주기: 그 달 통장에서 실제로 나간 카드대금(적요에 카드가 들어 있는 출금, 선결제 포함)을 씁니다. 그 달에 카드 출금이 없고 일별 사용 자료도 없으면 전월 달력 기준 사용액으로 대신합니다.
- 통장 출금: 25일 이후 카드 출금이 통장에 찍히면 그 금액이 그 달 결제분의 실제가 됩니다. 25일 전에 선결제한 금액은 남은 출금 예정에서 뺍니다.
- 당월 결제분: 그 결제주기의 실제 사용액입니다. 평균과 비교해 큰 값을 고르지 않습니다. 사용내역이 주기 마지막 날 전에 끝나면 그날까지의 금액이고, 남은 날은 들어 있지 않습니다. 사용액 자료가 없으면 아래 평균을 씁니다.
- 당월 이후: 당월을 제외한 최근 12개월 결제분 평균(`baseExpense`)입니다. 12개월이 안 되면 있는 결제분 전부의 평균입니다. 법인 설립(2026년 7월) 직후의 부분 주기인 7월 결제분(161,080원)은 빼고 2026년 8월 결제분부터 셉니다(`scripts/refresh_jobis.py`의 `FIRST_CARD_CYCLE`). 2026년 12월 기준으로 8·9·10·11월 결제분 4개의 평균입니다.
- 카드 사용내역 파일: `data/card_tx_YYYY-MM.json`에 현대카드 매출내역을 거래 단위로 둡니다(카드번호는 끝 4자리만). 갱신 때마다 이 파일에서 결제주기별 금액을 다시 계산합니다. 여러 파일을 합칠 때 같은 날짜·시각·가맹점·금액은 한 번만 셉니다. 파일 범위가 합쳐서 주기 첫날(전월 6일)부터 덮는 주기만 계산합니다. 취소·환불은 음수입니다.
- 사용액은 `data/card_tx_*.json` 파일에서 계산하거나, `data/card_cycles.json`에 손으로 적거나, 자비스가 다시 붙으면 카드 승인일 기준으로 결제주기별로 모읍니다. 마지막으로 읽은 값은 `data/cashflow.json`의 `cardCycleUsage`에 남아 자비스가 멈춰도 유지됩니다.

```json
{
  "cycles": [
    {
      "billMonth": "2026-12",
      "amount": 1457638,
      "asOf": "2026-11-24",
      "complete": false,
      "source": "현대카드 매출내역 (12월 25일 결제 예정)"
    }
  ]
}
```

`billMonth`는 결제하는 달, `complete`는 그 주기 전체 금액(청구서)이면 `true`입니다. 같은 결제월은 `asOf`가 더 늦은 값을 씁니다. `data/cashflow.json`의 `cardCycles`에는 평균에 넣은 결제분(최대 12개, `averaged`), 이번 달, 다음 달의 사용 기간과 금액, 실제·예상 구분이 들어 있고, `currentMonthCard`는 이번 달 25일 카드대금, `nextMonthCard`는 다음 달 카드대금입니다.

## 매일 07:00 갱신

GitHub Actions에는 예약이 없습니다. grok-bot이 한국시간 07:00에 `refresh-cashflow.yml`을 `workflow_dispatch`로 실행합니다. 그 워크플로가 `data/bank_nh.json`의 통장과 자비스의 카드 사용액을 읽어 `data/cashflow.json`을 다시 씁니다. 자비스 응답이 비어 있거나 로그인에 실패해도 워크플로는 멈추지 않습니다. 그때는 저장된 카드 금액으로 통장만 갱신합니다. 워크플로 파일은 기본 브랜치에 있어야 합니다.

grok-bot 스케줄은 UTC `0 22 * * *`입니다. 봇의 GitHub 연결에 Actions 쓰기 권한이 있어야 합니다.

```ts
import { defineSchedule } from "@cursor/bdk/schedules";

export default defineSchedule({
  cron: "0 22 * * *",
  async run({ host }) {
    const octokit = await host.github.getOctokit();
    await octokit.rest.actions.createWorkflowDispatch({
      owner: "dusohn",
      repo: "twohands",
      workflow_id: "refresh-cashflow.yml",
      ref: "main",
    });
  },
});
```

저장소 Actions 비밀에 다음 두 값을 넣어야 합니다.

- `JOBIS_EMAIL`
- `JOBIS_PASSWORD`

Actions 권한은 워크플로가 `data/cashflow.json`을 푸시할 수 있게 읽기 및 쓰기여야 합니다.
