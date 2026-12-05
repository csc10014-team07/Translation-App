"""
Edge-case evaluation for the Translation-App API.

Run from the project root:
    .\backend\venv\Scripts\python.exe backend\tests\test_translation_edge_cases.py

This is a standalone evaluation script (not a pytest test module).
It sends requests to the running API and does not modify application source code.
"""

import json
import time
from datetime import datetime

import requests

API_URL = "http://127.0.0.1:8000/api/translate"
REQUEST_TIMEOUT_SECONDS = 300

# Input cases: empty/whitespace, special characters, Unicode/emoji,
# newlines/long text, and Vietnamese-English mixed text.
TEST_CASES = [
    ("EC01_empty_text", ""),
    ("EC02_single_space", " "),
    ("EC03_multiple_spaces", "       "),
    ("EC04_special_ascii_characters", "!@#$%^&*()_+-=[]{};':\",./<>?"),
    ("EC05_vietnamese_punctuation", "Xin chào!!! Bạn khỏe không???"),
    ("EC06_basic_emojis", "Hôm nay mình rất vui 😊😂❤️"),
    ("EC07_complex_emojis", "👨‍👩‍👧‍👦 🏳️‍🌈 🚀 ❤️‍🔥"),
    ("EC08_multiple_newlines", "Xin chào.\n\n\nHôm nay thế nào?\n\nTạm biệt."),
    ("EC09_long_single_line", "Đây là một câu tiếng Việt khá dài. " * 200),
    ("EC10_vietnamese_english_mix",
     "Hôm nay mình có meeting với team để discuss project."),
    ("EC11_mixed_language_numbers",
     "Deadline của project là 30/11/2026, please submit trước 5 PM."),
    ("EC12_text_symbols_emojis",
     "Hello team! 🚀 Tiến độ project đạt 90% & đang on track."),
]


def build_payload(text):
    # Keep this payload consistent with the project's translation request.
    return {
        "text": text,
        "source_lang": "vi",
        "target_lang": "en",
        "context_preset": "General",
    }


def main():
    print(f"Translation edge-case evaluation")
    print(f"API: {API_URL}")
    print(f"Started: {datetime.now().isoformat(timespec='seconds')}")
    print("-" * 90)

    results = []

    for case_id, input_text in TEST_CASES:
        started = time.perf_counter()

        try:
            response = requests.post(
                API_URL,
                json=build_payload(input_text),
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000

            try:
                response_body = response.json()
            except ValueError:
                response_body = response.text

            result = {
                "case": case_id,
                "status": response.status_code,
                "time_ms": round(elapsed_ms, 2),
                "response": response_body,
            }

        except requests.RequestException as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000
            result = {
                "case": case_id,
                "status": "REQUEST_ERROR",
                "time_ms": round(elapsed_ms, 2),
                "response": str(exc),
            }

        results.append(result)

        print(f"\n[{result['case']}]")
        print(f"HTTP status : {result['status']}")
        print(f"Elapsed     : {result['time_ms']} ms")
        print(
            "Response    : "
            + json.dumps(result["response"], ensure_ascii=False, default=str)[:1200]
        )

    print("\n" + "=" * 90)
    print("SUMMARY")
    print("=" * 90)
    print(f"{'Test case':<38} {'HTTP status':<16} {'Time (ms)':>12}")
    print("-" * 70)

    for result in results:
        print(
            f"{result['case']:<38} "
            f"{str(result['status']):<16} "
            f"{str(result['time_ms']):>12}"
        )

    http_200 = sum(result["status"] == 200 for result in results)
    non_200 = len(results) - http_200
    print("-" * 70)
    print(f"Total cases : {len(results)}")
    print(f"HTTP 200    : {http_200}")
    print(f"Non-200     : {non_200}")
    print("\nNote: HTTP 200 alone does not prove translation correctness.")
    print("Inspect response content for preserved meaning, Unicode, emojis, and newlines.")
    print("If the translation model is unavailable and the API returns HTTP 503,")
    print("record the cases as BLOCKED; do not attribute the failures to the input edge cases.")


if __name__ == "__main__":
    main()