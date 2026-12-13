# Stealth Browser Fingerprint Benchmark: Browserless

A rerun of the [ScrapeOps stealth browser fingerprint benchmark](https://scrapeops.io/proxy-providers/stealth-browser-fingerprint-benchmark/)
against Browserless, using the same probe page and the same 15 tests.

## TL;DR

**Where the original benchmark falls short**

- **The scoring rules aren't published.** ScrapeOps publishes the 15 test names, each provider's Pass/Warn/Fail/Critical
  counts and its [raw data](https://github.com/ScrapeOps/benchmark-test-results/tree/main/Stealth%20Browser%20Fingerprint%20Benchmark),
  but not how a session becomes a status or how statuses become the 0-100 score.
- **The article and its raw data disagree about Browserless.** The article says `navigator.webdriver` was true in every
  session, the User-Agent contained `HeadlessChrome` and the GPU was SwiftShader. The raw Browserless records show
  `Webdriver: false`, a normal Chrome User-Agent and an NVIDIA GPU. The article's description matches a plain,
  non-stealth Browserless session (see the stealth-off row below).
- **The Browserless setup isn't stated.** The raw data only labels it "Browserless Stealth", with no route or settings.

**What we did**

- Opened the same probe page, [deviceandbrowserinfo.com/info_device](https://deviceandbrowserinfo.com/info_device), through
  Browserless residential proxies in the US, UK, Germany, Japan and Russia, two sessions each, from the SFO region.
- Ran three setups: plain Chromium (stealth off), the `/stealth` route with its defaults, and `/stealth` with Browserless's
  recommended identity settings (`emulationOs=windows&proxyLocaleMatch=true`).
- Graded every session with [`score.py`](score.py), which implements the 15 tests from the failure reasons ScrapeOps gives.
  The rules are ours, so the counts compare with ScrapeOps's table but the 0-100 score can't be reproduced.

**Results** (Nov 30, 2026)

| Setup | Pass | Warn | Fail | Critical |
| --- | ---: | ---: | ---: | ---: |
| **Browserless stealth, recommended settings** | **10** | **3** | **0** | **0** |
| Browserless stealth, defaults | 9 | 3 | 1 | 0 |
| Browserless, stealth off | 3 | 3 | 6 | 1 |
| *ScrapeOps's published Browserless row (Feb 2026)* | *4* | *3* | *5* | *1* |

- **The CDP automation signal is gone.** Every stealth session reported `CDP automation: false` and `Webdriver: false`,
  in the page and in its web worker. Only stealth-off sessions are flagged.
- **With the recommended settings nothing fails.** Timezone and language match the proxy country, and the Windows
  identity carries Windows fonts and a Direct3D GPU.
- For reference, ScrapeOps's table has Bright Data and Browser Use Cloud at 12/1/0/0, Scrapfly at 11/2/0/0, Scrapeless at
  8/2/3/0, ZenRows at 11/1/0/1, Steel at 7/4/1/1 and Anchor at 3/4/5/1. Those come from ScrapeOps's own rules, not ours.

## Remaining fingerprint issues

| Issue | Setups | Seen in |
| --- | --- | --- |
| No microphones, speakers or webcams reported | All | Every session |
| The page detects a modified canvas fingerprint | Stealth | 13 of 17 stealth sessions |
| Windows-only fonts (`Calibri`, `Univers CE 55 Medium`) on a Linux identity, and only two fonts in total | Stealth defaults | Every session |
| Browser language stays `en-US` whatever the proxy country | Stealth defaults | UK, DE and JP sessions |
| Available screen area equals the full screen, so there is no taskbar | Stealth, Windows identity | Every session |
| Russian proxy: 5 of 6 sessions failed to connect, and the one that connected exited in Germany with a Russian timezone | All | RU sessions |

`proxyLocaleMatch=true` and `emulationOs=windows` fix the language and font issues today. The others need product changes.

## Reproduce

Requirements: [uv](https://docs.astral.sh/uv/) and a Browserless API key.

```bash
cp .env.example .env   # set BROWSERLESS_API_KEY
uv run --python 3.12 --script collect.py --attempts 2 --concurrency 4 --output results/run.jsonl
python3 score.py results/run.jsonl --json results/run_scores.json
```

`collect.py` connects with Playwright over CDP, opens the probe page on the session's default tab and records the
request headers and the page's device table. It never stores the exit IP address, only the country the page reports
for it. Published sessions and grades are in [`results/2026-11-30/`](results/2026-11-30/).

Grading notes: each test's status for a setup is the most common status across its sessions, with ties going to the
worse status. Fingerprint Entropy and TLS/JA3 Realism were N/A for every provider in the ScrapeOps table and are not
graded here.

## Related benchmarks

Part of the Browserless benchmarks:

- [browser-benchmark](https://github.com/browserless/browser-benchmark): the code and runs behind [cloudbrowserbenchmark.com](https://cloudbrowserbenchmark.com)
- [benchmarks](https://github.com/browserless/benchmarks): provider performance benchmarks referenced in our blog posts
- [stealth-bench-v2](https://github.com/browserless/stealth-bench-v2): Browser Use's Stealth Bench V2, rerun against Browserless

## License

MIT, see [LICENSE](LICENSE). It covers the code and the sessions collected here. ScrapeOps's benchmark and published
results, and the probe page, belong to their owners.
