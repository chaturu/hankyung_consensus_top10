#!/usr/bin/env python
"""한경 컨센서스 '주간 목표 상향 TOP10' 크롤러.

실행 예:
    python hankyung_consensus_top10.py
    python hankyung_consensus_top10.py --csv top10.csv
    python hankyung_consensus_top10.py --json
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


CONSENSUS_URL = "https://markets.hankyung.com/consensus"
DETAIL_URL = "https://markets.hankyung.com/consensus/view/{report_idx}"


@dataclass
class TopReport:
    rank: int
    report_idx: int | None
    business_code: str
    business_name: str
    report_title: str
    report_writer: str
    office_name: str
    report_date: str
    grade_value: str
    old_grade_value: str
    target_price: int | None
    old_target_price: int | None
    change_price: int | None
    change_rate: float | None
    detail_url: str


class ParseError(RuntimeError):
    """Nuxt 초기 상태 파싱 실패."""


class JsLikeParser:
    """Nuxt가 내려주는 제한적인 JS 객체 리터럴을 파싱한다."""

    def __init__(self, text: str, variables: dict[str, Any] | None = None) -> None:
        self.text = text
        self.variables = variables or {}
        self.pos = 0

    def parse(self) -> Any:
        value = self._parse_value()
        self._skip_ws()
        if self.pos != len(self.text):
            raise ParseError(f"Unexpected trailing text at offset {self.pos}")
        return value

    def _parse_value(self) -> Any:
        self._skip_ws()
        if self.pos >= len(self.text):
            raise ParseError("Unexpected end of input")

        char = self.text[self.pos]
        if char == '"':
            return self._parse_string()
        if char == "{":
            return self._parse_object()
        if char == "[":
            return self._parse_array()
        if char == "-" or char.isdigit():
            return self._parse_number()
        if self.text.startswith("null", self.pos):
            self.pos += 4
            return None
        if self.text.startswith("true", self.pos):
            self.pos += 4
            return True
        if self.text.startswith("false", self.pos):
            self.pos += 5
            return False

        ident = self._parse_identifier()
        if ident in self.variables:
            return self.variables[ident]
        raise ParseError(f"Unknown identifier '{ident}' at offset {self.pos}")

    def _parse_object(self) -> dict[str, Any]:
        self._expect("{")
        result: dict[str, Any] = {}
        self._skip_ws()
        if self._peek() == "}":
            self.pos += 1
            return result

        while True:
            self._skip_ws()
            key = self._parse_string() if self._peek() == '"' else self._parse_identifier()
            self._skip_ws()
            self._expect(":")
            result[key] = self._parse_value()
            self._skip_ws()
            char = self._peek()
            if char == ",":
                self.pos += 1
                continue
            if char == "}":
                self.pos += 1
                return result
            raise ParseError(f"Expected ',' or '}}' at offset {self.pos}")

    def _parse_array(self) -> list[Any]:
        self._expect("[")
        result: list[Any] = []
        self._skip_ws()
        if self._peek() == "]":
            self.pos += 1
            return result

        while True:
            result.append(self._parse_value())
            self._skip_ws()
            char = self._peek()
            if char == ",":
                self.pos += 1
                continue
            if char == "]":
                self.pos += 1
                return result
            raise ParseError(f"Expected ',' or ']' at offset {self.pos}")

    def _parse_string(self) -> str:
        self._expect('"')
        out: list[str] = []
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == '"':
                return "".join(out)
            if char != "\\":
                out.append(char)
                continue

            if self.pos >= len(self.text):
                raise ParseError("Unterminated escape sequence")
            esc = self.text[self.pos]
            self.pos += 1
            if esc == "u":
                hex_code = self.text[self.pos : self.pos + 4]
                if len(hex_code) != 4 or not re.fullmatch(r"[0-9a-fA-F]{4}", hex_code):
                    raise ParseError(f"Invalid unicode escape at offset {self.pos}")
                out.append(chr(int(hex_code, 16)))
                self.pos += 4
            else:
                out.append(
                    {
                        '"': '"',
                        "\\": "\\",
                        "/": "/",
                        "b": "\b",
                        "f": "\f",
                        "n": "\n",
                        "r": "\r",
                        "t": "\t",
                    }.get(esc, esc)
                )
        raise ParseError("Unterminated string")

    def _parse_number(self) -> int | float:
        match = re.match(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", self.text[self.pos :])
        if not match:
            raise ParseError(f"Invalid number at offset {self.pos}")
        raw = match.group(0)
        self.pos += len(raw)
        return float(raw) if any(mark in raw for mark in ".eE") else int(raw)

    def _parse_identifier(self) -> str:
        match = re.match(r"[A-Za-z_$][A-Za-z0-9_$]*", self.text[self.pos :])
        if not match:
            raise ParseError(f"Expected identifier at offset {self.pos}")
        ident = match.group(0)
        self.pos += len(ident)
        return ident

    def _skip_ws(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def _peek(self) -> str:
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def _expect(self, expected: str) -> None:
        self._skip_ws()
        if not self.text.startswith(expected, self.pos):
            raise ParseError(f"Expected '{expected}' at offset {self.pos}")
        self.pos += len(expected)


def fetch_html(url: str = CONSENSUS_URL, timeout: int = 20) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    request = Request(url, headers=headers)
    with urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def extract_function_call(html: str) -> tuple[list[str], str, str]:
    match = re.search(
        r"window\.__NUXT__=\(function\((?P<params>.*?)\)\{return (?P<body>.*?)\}\((?P<args>.*?)\)\);</script>",
        html,
        flags=re.DOTALL,
    )
    if not match:
        raise ParseError("window.__NUXT__ 초기 상태를 찾지 못했습니다.")

    params = [name.strip() for name in match.group("params").split(",") if name.strip()]
    return params, match.group("body"), match.group("args")


def extract_balanced(text: str, start: int, opener: str, closer: str) -> str:
    if start >= len(text) or text[start] != opener:
        raise ParseError(f"Expected '{opener}' at offset {start}")

    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        char = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]

    raise ParseError(f"Matching '{closer}'를 찾지 못했습니다.")


def parse_top_reports_from_html(html: str) -> list[dict[str, Any]]:
    params, body, args = extract_function_call(html)
    arg_values = JsLikeParser(f"[{args}]").parse()
    variables = dict(zip(params, arg_values, strict=False))

    marker = "topReports:"
    marker_idx = body.find(marker)
    if marker_idx == -1:
        raise ParseError("topReports 배열을 찾지 못했습니다.")

    array_start = body.find("[", marker_idx + len(marker))
    if array_start == -1:
        raise ParseError("topReports 배열 시작점을 찾지 못했습니다.")

    array_text = extract_balanced(body, array_start, "[", "]")
    return JsLikeParser(array_text, variables=variables).parse()


def to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(str(value).replace(",", "")))
    except ValueError:
        return None


def to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def normalize_report(row: dict[str, Any], rank: int) -> TopReport:
    report_idx = to_int(row.get("REPORT_IDX"))
    detail_url = DETAIL_URL.format(report_idx=report_idx) if report_idx else ""
    return TopReport(
        rank=rank,
        report_idx=report_idx,
        business_code=str(row.get("BUSINESS_CODE") or ""),
        business_name=str(row.get("BUSINESS_NAME") or ""),
        report_title=str(row.get("REPORT_TITLE") or "").strip(),
        report_writer=str(row.get("REPORT_WRITER") or ""),
        office_name=str(row.get("OFFICE_NAME") or ""),
        report_date=str(row.get("REPORT_DATE") or ""),
        grade_value=str(row.get("GRADE_VALUE") or ""),
        old_grade_value=str(row.get("OLD_GRADE_VALUE") or ""),
        target_price=to_int(row.get("TARGET_STOCK_PRICES")),
        old_target_price=to_int(row.get("OLD_TARGET_STOCK_PRICES")),
        change_price=to_int(row.get("CHANGE_STOCK_PRICES")),
        change_rate=to_float(row.get("CHANGE_STOCK_PRICES_RATE")),
        detail_url=detail_url,
    )


def get_weekly_target_up_top10() -> list[TopReport]:
    html = fetch_html()
    html = unescape(html)
    rows = parse_top_reports_from_html(html)
    return [normalize_report(row, rank) for rank, row in enumerate(rows[:10], start=1)]


def format_won(value: int | None) -> str:
    return "" if value is None else f"{value:,}"


def format_rate(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value * 100:.2f}%"


def print_table(reports: list[TopReport]) -> None:
    headers = ["순위", "종목코드", "종목명", "목표가", "이전목표가", "상향률", "증권사", "작성자", "발표일"]
    rows = [
        [
            str(report.rank),
            report.business_code,
            report.business_name,
            format_won(report.target_price),
            format_won(report.old_target_price),
            format_rate(report.change_rate),
            report.office_name,
            report.report_writer,
            report.report_date,
        ]
        for report in reports
    ]
    widths = [len(header) for header in headers]
    for row in rows:
        for idx, value in enumerate(row):
            widths[idx] = max(widths[idx], len(value))

    def line(values: list[str]) -> str:
        return "  ".join(value.ljust(widths[idx]) for idx, value in enumerate(values))

    print(line(headers))
    print(line(["-" * width for width in widths]))
    for row in rows:
        print(line(row))


def write_csv(reports: list[TopReport], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "rank",
        "report_idx",
        "business_code",
        "business_name",
        "report_title",
        "report_writer",
        "office_name",
        "report_date",
        "grade_value",
        "old_grade_value",
        "target_price",
        "old_target_price",
        "change_price",
        "change_rate",
        "detail_url",
    ]
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        for report in reports:
            writer.writerow({name: getattr(report, name) for name in fieldnames})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="한경 컨센서스 주간 목표 상향 TOP10 크롤러")
    parser.add_argument("--csv", type=Path, help="결과를 CSV 파일로 저장할 경로")
    parser.add_argument("--json", action="store_true", help="표 대신 JSON으로 출력")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    try:
        reports = get_weekly_target_up_top10()
    except (HTTPError, URLError, TimeoutError) as exc:
        print(f"네트워크 오류: {exc}", file=sys.stderr)
        return 1
    except ParseError as exc:
        print(f"파싱 오류: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps([report.__dict__ for report in reports], ensure_ascii=False, indent=2))
    else:
        print_table(reports)

    if args.csv:
        write_csv(reports, args.csv)
        print(f"\nCSV 저장 완료: {args.csv}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
