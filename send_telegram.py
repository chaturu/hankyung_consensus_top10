#!/usr/bin/env python
"""한경 컨센서스 TOP10을 텔레그램으로 전송한다."""

from __future__ import annotations

import argparse
import json
import os
import sys
from html import escape
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from hankyung_consensus_top10 import (
    TopReport,
    format_rate,
    format_won,
    get_weekly_target_up_top10,
)


TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/sendMessage"


def build_message(reports: list[TopReport]) -> str:
    lines = ["<b>한경 컨센서스 주간 목표 상향 TOP10</b>", ""]

    for report in reports:
        target_price = format_won(report.target_price) or "-"
        old_target_price = format_won(report.old_target_price) or "-"
        change_rate = format_rate(report.change_rate) or "-"
        analyst = " ".join(part for part in [report.office_name, report.report_writer] if part)
        detail_link = (
            f' <a href="{escape(report.detail_url, quote=True)}">리포트</a>'
            if report.detail_url
            else ""
        )

        lines.extend(
            [
                f"<b>{report.rank}. {escape(report.business_name)} ({escape(report.business_code)})</b>",
                f"목표가 {target_price}원 / 이전 {old_target_price}원 / 상향률 {change_rate}",
                f"{escape(analyst)} | {escape(report.report_date)}{detail_link}",
                "",
            ]
        )

    lines.append("출처: https://markets.hankyung.com/consensus")
    return "\n".join(lines).strip()


def send_telegram_message(
    *,
    bot_token: str,
    chat_id: str,
    text: str,
    message_thread_id: str | None = None,
    timeout: int = 20,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)

    request = Request(
        TELEGRAM_API_URL.format(token=bot_token),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))

    if not body.get("ok"):
        raise RuntimeError(f"Telegram API error: {body}")
    return body


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="한경 컨센서스 TOP10 텔레그램 전송")
    parser.add_argument("--dry-run", action="store_true", help="텔레그램 전송 대신 메시지만 출력")
    return parser


def main() -> int:
    args = build_parser().parse_args()

    try:
        reports = get_weekly_target_up_top10()
    except (HTTPError, URLError, TimeoutError) as exc:
        print(f"크롤링 실패: {exc}", file=sys.stderr)
        return 1

    message = build_message(reports)
    if args.dry_run:
        print(message)
        return 0

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    message_thread_id = os.environ.get("TELEGRAM_MESSAGE_THREAD_ID")

    if not bot_token or not chat_id:
        print(
            "환경변수 TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID가 필요합니다.",
            file=sys.stderr,
        )
        return 2

    try:
        result = send_telegram_message(
            bot_token=bot_token,
            chat_id=chat_id,
            text=message,
            message_thread_id=message_thread_id,
        )
    except (HTTPError, URLError, TimeoutError, RuntimeError, ValueError) as exc:
        print(f"텔레그램 전송 실패: {exc}", file=sys.stderr)
        return 1

    result_body = result.get("result")
    message_id = result_body.get("message_id") if isinstance(result_body, dict) else None
    print(f"텔레그램 전송 완료: message_id={message_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
