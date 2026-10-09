#!/usr/bin/env python3
"""Test réel d'une page SciRate avec SeleniumBase Pure CDP."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from seleniumbase import sb_cdp
from bs4 import BeautifulSoup
from scrape_scirate import parse_listing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://scirate.com/arxiv/quant-ph?range=7")
    parser.add_argument("--binary", default="/usr/bin/brave-browser")
    parser.add_argument("--wait", type=int, default=45)
    args = parser.parse_args()
    output = Path("artifacts/seleniumbase-test-results")
    output.mkdir(parents=True, exist_ok=True)
    report = {"url": args.url, "tested_at": datetime.now(timezone.utc).isoformat(),
              "engine": "SeleniumBase Pure CDP", "binary": args.binary, "success": False}
    browser = None
    try:
        browser = sb_cdp.Chrome(browser_executable_path=args.binary, headless=False,
                                user_data_dir=str(Path(".scirate-seleniumbase").resolve()))
        print("Navigateur ouvert ; chargement de SciRate.", flush=True)
        browser.goto(args.url)
        deadline = time.monotonic() + args.wait
        html = ""
        while time.monotonic() < deadline:
            html = browser.get_page_source()
            if BeautifulSoup(html, "html.parser").select_one("#feed-page .paperlist ul.papers"):
                break
            time.sleep(2)
        report["page_title"] = browser.get_title()
        (output / "page.html").write_text(html, encoding="utf-8")
        try:
            browser.save_screenshot(str((output / "page.png").resolve()))
        except Exception as exc:
            report["screenshot_error"] = str(exc)
        articles, following = parse_listing(html, args.url, min_scites=1)
        report.update(success=True, articles_on_page=len(BeautifulSoup(html, "html.parser").select("ul.papers > li.paper")),
                      selected_count=len(articles), articles=articles, next_page=following)
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if browser:
            browser.quit()
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
