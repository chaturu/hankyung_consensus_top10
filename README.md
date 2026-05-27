# 한경 컨센서스 주간 목표 상향 TOP10

`https://markets.hankyung.com/consensus` 페이지의 공개 Nuxt 초기 상태에서 `주간 목표 상향 TOP10` 목록을 가져오는 Python 프로그램입니다.
GitHub Actions로 실행하면 결과를 텔레그램으로 받을 수 있습니다.

## 로컬 실행

```powershell
python hankyung_consensus_top10.py
```

CSV 저장:

```powershell
python hankyung_consensus_top10.py --csv top10.csv
```

JSON 출력:

```powershell
python hankyung_consensus_top10.py --json
```

텔레그램 메시지 미리보기:

```powershell
python send_telegram.py --dry-run
```

## 텔레그램 전송 설정

GitHub 저장소의 `Settings > Secrets and variables > Actions > New repository secret`에 아래 값을 등록합니다.

| Secret | 설명 |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | BotFather에서 만든 봇 토큰 |
| `TELEGRAM_CHAT_IDS` | 메시지를 받을 개인/그룹/채널 chat id 목록. 콤마 또는 줄바꿈으로 최대 10개 입력 |
| `TELEGRAM_CHAT_ID` | 선택 사항. 기존 단일 수신자 방식 호환용 |
| `TELEGRAM_MESSAGE_THREAD_ID` | 선택 사항. 텔레그램 포럼 토픽으로 보낼 때만 사용. 여러 수신자에 같은 토픽 ID를 적용 |

`TELEGRAM_CHAT_IDS` 예시:

```text
123456789,-1001234567890,@my_channel
```

줄바꿈으로 넣어도 됩니다.

```text
123456789
-1001234567890
@my_channel
```

Secrets 등록 후 `Actions > Send Hankyung Consensus TOP10 > Run workflow`로 수동 실행할 수 있습니다.

## GitHub Actions 스케줄

`.github/workflows/send-telegram.yml`은 세 가지 방식으로 실행됩니다.

| 방식 | 설명 |
| --- | --- |
| `workflow_dispatch` | GitHub 화면에서 수동 실행 |
| `schedule` | 평일 09:00 KST 자동 실행 |
| `repository_dispatch` | Google Apps Script 같은 외부 호출로 깨워서 실행 |

## Google Apps Script로 깨우기

GitHub Actions 스케줄은 몇 분 늦어질 수 있습니다. 더 확실하게 깨우고 싶으면 Google Apps Script의 시간 기반 트리거로 GitHub workflow를 호출하면 됩니다.
브라우저로 보기 좋은 HTML 안내서는 [`google_alarm_setup.html`](google_alarm_setup.html)에 정리해 두었습니다.

1. GitHub에서 Fine-grained token을 만들고 `Actions: Read and write`, 해당 저장소 접근 권한을 줍니다.
2. Google Apps Script의 `Project Settings > Script properties`에 `GITHUB_TOKEN`을 저장합니다.
3. 아래 코드를 Apps Script에 넣고, 시간 기반 트리거를 원하는 시각에 설정합니다.

```javascript
function wakeHankyungConsensusAction() {
  const owner = "chaturu";
  const repo = "hankyung_consensus_top10";
  const workflow = "send-telegram.yml";
  const token = PropertiesService.getScriptProperties().getProperty("GITHUB_TOKEN");

  const url = `https://api.github.com/repos/${owner}/${repo}/actions/workflows/${workflow}/dispatches`;
  UrlFetchApp.fetch(url, {
    method: "post",
    contentType: "application/json",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2026-03-10",
    },
    payload: JSON.stringify({ ref: "main" }),
    muteHttpExceptions: false,
  });
}
```

Apps Script의 반복 시간 트리거는 정확히 지정한 초에 실행되지 않고, 선택한 시간대 안에서 약간 랜덤하게 실행될 수 있습니다.

## 출력 필드

순위, 종목코드, 종목명, 목표가, 이전목표가, 상향률, 증권사, 작성자, 발표일을 표로 보여줍니다.

CSV에는 리포트 제목, 투자의견, 상세 URL 등 추가 필드도 포함됩니다.
