# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright==1.63.0", "python-dotenv==1.2.2"]
# ///
"""Collect Browserless fingerprints from deviceandbrowserinfo.com/info_device, the page ScrapeOps used.

Each session connects over CDP with Playwright, opens the probe page through a residential proxy in one country,
waits for the page's fingerprint table, and records the same fields ScrapeOps published (request headers and the
device_info table). The exit IP address is never stored; only the country the page reports for it.

Usage:
  uv run --script collect.py [--configs stealth-off,stealth,stealth-recommended] [--countries us,gb,de,ru,jp]
                             [--attempts 2] [--concurrency 3] [--output results/<name>.jsonl]
"""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

from dotenv import load_dotenv
from playwright.async_api import async_playwright

PROBE = "https://deviceandbrowserinfo.com/info_device"
COUNTRY_LABELS = {"us": "US", "gb": "UK", "de": "DE", "ru": "RU", "jp": "JP"}
CONFIGS = {
    # Plain Chromium through the same residential proxy, no stealth layer.
    "stealth-off": ("/chromium", {}),
    # Browserless's stealth route with its defaults.
    "stealth": ("/stealth", {}),
    # Stealth route plus the identity settings Browserless recommends for fingerprint checks: a consistent
    # Windows identity, and browser language and timezone matched to the proxy's exit country.
    "stealth-recommended": ("/stealth", {"emulationOs": "windows", "proxyLocaleMatch": "true"}),
}

EXTRACT = """() => {
  const rows = (id) => [...document.querySelectorAll(`#${id} tr`)]
    .map(tr => [...tr.querySelectorAll('td')].map(td => td.innerText.trim()))
    .filter(cells => cells.length >= 2);
  return {
    headers: Object.fromEntries(rows('headers').map(([k, v]) => [k, v])),
    device_info: Object.fromEntries(rows('fingerprint').map(([k, v]) => [k, v])),
    ip_country: (window.ipInfo || {}).country || null,
  };
}"""

# Headers added by the probe site's own reverse proxy, not sent by the browser.
DROP_HEADERS = {"connection", "host", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host", "x-real-ip",
                "cf-connecting-ip", "cf-ipcountry", "cf-ray", "cf-visitor", "cdn-loop", "true-client-ip"}


async def collect(playwright, config, country, attempt, semaphore):
    route, extra = CONFIGS[config]
    endpoint = (os.getenv("BROWSERLESS_WS_ENDPOINT") or "wss://production-sfo.browserless.io").rstrip("/")
    params = {"proxy": "residential", "proxyCountry": country, **extra, "timeout": 120000}
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "provider": "browserless",
        "config": config,
        "connection": {"endpoint": endpoint, "route": route, **params},
        "country_code": COUNTRY_LABELS[country],
        "attempt": attempt,
    }
    async with semaphore:
        browser = None
        try:
            url = f"{endpoint}{route}?{urlencode({'token': os.environ['BROWSERLESS_API_KEY'], **params})}"
            browser = await playwright.chromium.connect_over_cdp(url, timeout=60000)
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            reused = bool(context.pages)
            page = context.pages[0] if reused else await context.new_page()
            record["page"] = "default page" if reused else "new page"
            await page.goto(PROBE, wait_until="domcontentloaded", timeout=90000)
            # The table fills in as checks finish; wait until the last rows (web worker values) are present.
            await page.wait_for_function(
                "() => document.querySelectorAll('#fingerprint tr').length > 30", timeout=45000)
            await page.wait_for_timeout(5000)
            data = await page.evaluate(EXTRACT)
            record["headers"] = {k: v for k, v in data["headers"].items() if k.lower() not in DROP_HEADERS}
            record["device_info"] = data["device_info"]
            record["ip_country"] = data["ip_country"]
        except Exception as error:  # noqa: BLE001 - recorded, never silently dropped
            record["error"] = f"{type(error).__name__}: {str(error).splitlines()[0][:300]}"
        finally:
            if browser:
                await browser.close()
    status = record.get("error") or f"{len(record.get('device_info', {}))} fields, ip in {record.get('ip_country')}"
    print(f"{config:20} {record['country_code']} #{attempt}: {status}", flush=True)
    return record


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", default=",".join(CONFIGS))
    parser.add_argument("--countries", default=",".join(COUNTRY_LABELS))
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--output")
    args = parser.parse_args()
    load_dotenv()
    output = Path(args.output or f"results/fingerprints_{datetime.now(UTC):%Y%m%dT%H%M%S}.jsonl")
    output.parent.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(args.concurrency)
    async with async_playwright() as playwright:
        records = await asyncio.gather(*(
            collect(playwright, config, country, attempt, semaphore)
            for config in args.configs.split(",")
            for country in args.countries.split(",")
            for attempt in range(args.attempts)
        ))
    output.write_text("".join(json.dumps(r) + "\n" for r in records))
    print("wrote", output)


if __name__ == "__main__":
    asyncio.run(main())
