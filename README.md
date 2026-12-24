# LLM Web Scraping API
#### Assignment by Daniel Stempo.

A small service that sends a prompt to Gemini or ChatGPT through its public website, signed out, and returns the answer as JSON.
It opens the real page in a browser, types the prompt, waits for the answer to finish and reads it from the page.

**Status:** Gemini, the required target I chose initially, and ChatGPT, the bonus target, both work.

**Checklist:** [Key points in assignment](#key-points-in-assignment) shows where to find each thing the assignment asks for.

## Setup

You need Python 3.11 or later. I developed and tested it with Python 3.14 on Windows. Run everything from the project root.

**Windows (PowerShell)**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
python -m uvicorn app.main:app
```

**Linux / macOS** (not tested)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install --with-deps chromium
python -m uvicorn app.main:app
```

ChatGPT needs a visible browser, so on a computer without a screen use [Docker](#run-with-docker).

On Windows, don't add `--reload`: uvicorn then uses an event loop that can't start Playwright's browser.

## Try it

```bash
curl -X POST http://127.0.0.1:8000/v1/queries \
  -H "Content-Type: application/json" \
  -d '{"source": "gemini", "prompt": "What is the latest stable Python version? Answer in one sentence and link your sources."}'
```

In PowerShell:
```powershell
Invoke-RestMethod http://127.0.0.1:8000/v1/queries -Method Post -ContentType "application/json" -Body '{"source":"gemini","prompt":"What is the latest stable Python version? Answer in one sentence and link your sources."}' | ConvertTo-Json -Depth 5
```

For ChatGPT, change `source` to `chatgpt`. A browser window opens for each ChatGPT attempt, because ChatGPT blocks a hidden browser.

A real response:
```json
{
  "results": [
    {
      "source": "gemini",
      "content": {
        "prompt": "What is the latest stable Python version? Answer in one sentence and link your sources.",
        "response_text": "The latest stable Python version is Python 3.15.3, released on December 8, 2026, according to Python.org and the Python Downloads page.",
        "links": [
          {
            "title": "Python.org",
            "url": "https://www.python.org/"
          },
          {
            "title": "Python Downloads page",
            "url": "https://www.python.org/downloads/"
          }
        ]
      },
      "status_code": 200
    }
  ],
  "meta": {
    "request_id": "56203aaf-bfa1-4819-9393-a2e5977b7611",
    "duration_ms": 19628
  }
}
```

Expect 5 to 20 seconds for a short answer, and longer if an attempt has to be retried. No request takes much more than 90 seconds.

## Errors

```json
{
  "error": { "code": "TARGET_TIMEOUT", "message": "No answer within 90 seconds.", "retryable": true },
  "meta": { "request_id": "5d35beb3-5948-47ed-9eb5-f2ba80951aeb" }
}
```

| Code | HTTP | Retryable | Meaning |
|---|---|---|---|
| `INVALID_REQUEST` | 400 | no | A field is missing, empty or has an unknown value |
| `TARGET_BLOCKED` | 502 | yes | HTTP 403, Google's block page, or a "verify you are human" page |
| `TARGET_RATE_LIMITED` | 429 | yes | The site answered with HTTP 429 |
| `TARGET_TIMEOUT` | 504 | yes | The site was too slow or never answered |
| `TARGET_ERROR` | 502 | yes | The site failed: a 5xx, a failed connection, a prompt it did not accept, an empty answer, or its own error message |
| `TARGET_CHANGED` | 502 | no | The page loaded, but its design is one the service does not know |
| `INTERNAL_ERROR` | 500 | no | An unexpected error in the service or its browser |

The service retries the retryable errors itself: up to 3 attempts per request, waiting 1 s and then 2 s between them, all within 90 s.

## Tests

```bash
python -m pytest
```

The tests need no browser and no network. They cover bad requests, a blocked target, retries, the time limit, the limit on simultaneous requests, choosing the site by `source`, and block detection for both sites with fake responses.

## How it works

| File | Job |
|---|---|
| `app/main.py` | The endpoint, request validation and JSON responses |
| `app/retry.py` | Attempts, waits, the 90 s limit and the limit of 3 at once |
| `app/errors.py` | Every error code, its HTTP status and whether it is retryable |
| `app/base_scraper.py` | One attempt from start to finish, and block detection, for every site |
| `app/base_page.py` | Sending the prompt and reading the answer, for every page |
| `app/gemini/scraper.py`, `app/chatgpt/scraper.py` | The settings of each site |
| `app/gemini/old_page.py`, `new_page.py` | What differs between Gemini's two designs |
| `app/chatgpt/page.py` | What differs on the ChatGPT page |

All requests to one site share one browser, which starts at the first request. Each attempt gets its own fresh session, like a new private window: no cookies, no history, signed out.

## Choices

- **Gemini first:** a manual check showed that signed-out chat works on Gemini, and I had read that ChatGPT often stops automated browsers.
- **A browser, not direct requests:** every message to Gemini carries a `botguardResponse`, an anti-bot token made by Google's JavaScript in the page. A plain HTTP client can't produce it. In a real browser, the page makes it by itself. ChatGPT's page also gets its own tokens before it sends a prompt.
- **Reading the page, not the network:** the address of the chat request differed between sessions, so what the user sees is the steadier source.
- **Python:** it has strong support for scraping and browser automation, and the code stays short and readable. I also have previous experience with web scraping as a backend engineer.
- **Playwright:** it waits for elements by itself, supports async, and makes fresh sessions cheap.
- **FastAPI and async:** a request spends most of its time waiting for the site. With async, the service handles other requests meanwhile, and it can cancel one cleanly when its time is up.

## Investigation log

### What I found on Gemini

I first asked a question by hand in a private window, signed out, with DevTools open.

- **Network calls:** the chat goes to `geminiweb-pa.clients6.google.com`, over Google's WebChannel protocol. One question took six requests: open a channel, open a long-lived `GET`, start a session, send the prompt, disconnect, and close.
- **How the answer arrives:** it streams in piece by piece. From how the protocol works, it comes through the long-lived `GET`. DevTools could not show that response body, so I have not seen the raw format.
- **Session and cookies:** the only cookie was `NID`, an anonymous one. There was no account cookie.
- **Signed-out experience:** the page invites you to sign in to create images and connect Google apps.

### What I found on ChatGPT

- **Network calls:** the page first calls `/unauth-mweb/sentinel/chat-requirements` (`prepare`, then `finalize`) to get tokens, and then sends the prompt to `/unauth-mweb/conversation/updates`.
- **How the answer arrives:** in the response of that last call, as a stream with one JSON object per line.
- **Session and cookies:** ChatGPT and Cloudflare set anonymous ones, such as `oai-did` and `__cf_bm`. There was no account.
- **Signed-out experience:** creating images, deep research and adding files ask you to log in.
- **Finished answer:** the page adds `data-message-complete` to the answer. After a web search, the text can appear up to a second later, so the service waits for both.

### What did not work, and what I changed

1. **Gemini has two page designs.** My script worked once, then could not find the prompt box. The saved page showed a different design with a different text editor. I wrote one class per design, and the service checks which one it got. A design it doesn't know gives `TARGET_CHANGED`.
2. **The prompt was typed but not sent.** I pressed Enter right after filling the box, and Gemini ignored it. Gemini empties the box when it accepts a prompt, so I now click "Send message", check that the box is empty, and click once more if it isn't. In one later run the first click was ignored and the second one worked.
3. **Gemini accepted the prompt and never answered.** The page kept its loading animation, with no error. The service now gives an answer 25 s to start, then tries again in a fresh session.
4. **Gemini returned its own error as an answer.** The reply was "I seem to be encountering an error. Can I try something else for you?", and the page marked it as a normal finished answer. I found nothing in the page that separates the two, so the service recognises the sentence itself and returns `TARGET_ERROR`.
5. **The chat address changes.** Gemini uses more than one path on the same host: `/v1/executeGraphqlStream` and `/v1/processSession`. For Gemini, the service therefore watches the host, not the path, for 403, 429 and 5xx.
6. **Long answers could have been cut short.** On the old design, I treated an answer as finished when its text stopped changing for 2 s. While reviewing the code I saw that a longer pause would cut it off. The service now first waits for the "Stop response" button to disappear.
7. **Button labels leaked into the answer.** A long answer ended with `prompt_suggestion` and `Yes`, from a suggestion button inside it. Later I found more: icon names such as `content_copy` on code blocks (new design), and source labels and suggestions (old design). Each page class now lists the elements that are not part of the answer, and the service removes them before reading the text.
8. **ChatGPT blocked the hidden browser.** I opened `chatgpt.com` in the same hidden browser as Gemini. Cloudflare answered with HTTP 403 and a "Verify you are human" checkbox. Minutes later, on the same network, the same browser with a visible window got the chat and an answer. ChatGPT therefore runs in a visible browser.
9. **ChatGPT said "finished" before the text was there.** Questions that needed a web search often came back empty, while simple ones worked. I watched the page and saw the finished mark appear up to a second before the text. The service now waits for the mark, and then up to 5 s for the text.

### Blocks I met

**ChatGPT: a challenge page.** The hidden browser got HTTP 403 with the header `cf-mitigated: challenge`. The words "Verify you are human" were inside a separate frame, so they were not in the page's text. The status code revealed this block; the text check alone would have missed it. The service now also checks the page title, "Just a moment...".

**What solved it:** the same browser with a visible window got the chat, so ChatGPT runs in a visible browser. The service does not click the human check or disguise the browser.

**Gemini: silence.** I never got a 403, a 429 or a challenge page there. What I met was quieter: after many automated sessions from one network, Gemini accepted prompts but stopped answering, even short ones. The live service returned `TARGET_TIMEOUT` for both of my test questions.

**What I tested:** to see whether the code or the address was the cause, I ran the same code from a different network. Both questions were answered: the short one on the first attempt, the long one on the second. This points to a limit by address, which a proxy should get around. I would confirm it with more comparisons.

**How the service detects blocks**
- **Before sending the prompt:** a redirect to Google's `/sorry/` page, the texts "unusual traffic" or "verify you are human", the title "Just a moment...", and HTTP 403, 429 or 5xx.
- **After sending it:** 403, 429 or 5xx from the chat requests (for ChatGPT, also the token requests), an answer that never starts, and Gemini's own error message.

The checks for block pages and refused requests are based on known behaviour and tested with fake responses, because the ChatGPT 403 is the only one I met live.

### What I would check first if blocks started at higher volume

1. **The error codes in the log.** Stalls, 403s and 429s point to different causes.
2. **The address.** Ask the same question by hand from the same network, then from another one. If only the first fails, the address is limited.
3. **The request rate.** Space requests out and see if answers come back.
4. **The browser.** Compare a hidden browser with a visible one from the same address.

## Limitations and next steps

- **Reliability:** Gemini still stalls now and then. Retries recover some requests, but not all.
- **Long answers on the old design:** I have confirmed a long answer on the new design, but not yet on the old one. Gemini chooses which design to show, so I can't ask for the old one. Next, I would test it on a local copy of the page that writes slowly and pauses, and then confirm it live.
- **Error wording:** Gemini's own error is recognised by one exact sentence. Other wordings would get through until they are added to the list.
- **ChatGPT is lightly tested:** I have only asked it a handful of questions, one of them long. It may still show the challenge page at higher volume, and I don't know yet what its own error messages look like.
- **EU visitors:** Google may show a cookie consent page first. I never saw one, and the service would report it as `TARGET_CHANGED`.
- **Plain text only:** a table arrives as text with tabs between the columns, and a code block loses its formatting marks. I checked one table (old design) and one code block (new design). ChatGPT's tables arrive with extra empty lines between the cells. Image captions can appear in the text.

**What I would do next**
1. **Test at higher volume.** Send more questions to both sites, slowly at first, to see when blocks start and which kind.
2. **Collect more error wordings,** especially ChatGPT's, so that no error message can pass as an answer.
3. **Try a real proxy,** to check whether Gemini really limits by address.
4. **Clean up ChatGPT's tables,** which arrive with extra empty lines.
5. **Return markdown as well,** so tables and code blocks keep their formatting.

## Bonus

### Limit on simultaneous requests

Across the whole service, at most 3 attempts run at the same time. Other requests wait for a free place, and that wait counts towards their 90 s. So ten simultaneous calls to one site open one browser and at most 3 pages, but the last ones can time out if the site is slow.

### Where a proxy or country would plug in

The service uses no proxy today. Both places are in `app/base_scraper.py`, so they would work for both sites:

- **One proxy for all requests:** in `launch_browser()`, the only place with browser settings.
  ```python
  chromium.launch(headless=self.HEADLESS, proxy={"server": "http://proxy.example:8080"})
  ```
- **A country per request:** in `ask()`, where each attempt opens its own session. All requests to a site share one browser, so the country has to be chosen here. A new request field, such as `geo_location: "US"`, would pick the proxy.
  ```python
  browser.new_context(locale="en-US", proxy={"server": "http://us.proxy.example:8080"})
  ```

I have not tested either one, because I have no proxy.

### Links from the answer

`content.links` lists every link in the answer, with its title and address. It is empty when the answer has none.
```json
"links": [
  { "title": "Python Source Releases (python.org)", "url": "https://www.python.org/downloads/source/" }
]
```

Gemini also puts small source buttons next to some sentences. Those are buttons, not links, so they are not in the list.

**What else I found, but do not return:**
- **Markdown:** Gemini's own Copy button produces it, on both designs. ChatGPT has a Copy button too, but I have not tested it.
- **Conversation ID:** ChatGPT and Gemini's old design put it in the page address. I did not find one in the address on Gemini's new design.
- **Model name:** Gemini's new design asks for "Flash-Lite" in its request, but nothing I saw confirms which model answered. I did not check this on ChatGPT.
- **Search queries:** I looked for them on Gemini and found none. I did not check this on ChatGPT.

I kept to links because plain text loses the addresses behind them, and they let the caller check the sources.

### ChatGPT as a second target

`"source": "chatgpt"` asks ChatGPT, also signed out. It returns the same fields and the same errors.

- **Shared code:** two parent classes do the work for both sites. `BaseScraper` runs one attempt and detects blocks. `BasePage` sends the prompt and reads the answer. Each site only fills in what is different, such as its address and selectors.
- **A visible browser:** ChatGPT blocked the hidden one (story 8 in the [investigation log](#what-did-not-work-and-what-i-changed)). The service does not click the human check or disguise the browser. If the check appears, the answer is `TARGET_BLOCKED`.
- **What that costs:** a window opens for each attempt, so a server without a screen needs a virtual one, as in the [Dockerfile](#run-with-docker).

### Run with Docker

```bash
docker build -t llm-scraper .
docker run --rm --init --ipc=host -p 127.0.0.1:8000:8000 llm-scraper
```
Then use the same commands as in [Try it](#try-it). No window opens, because the browser runs inside the container. The log says `http://0.0.0.0:8000`, but in your browser open `http://localhost:8000/docs`, a page where you can also try the API by clicking.

- **The first build downloads about 1 GB,** and the image takes about 4 GB. It starts from Playwright's official image, which already holds the browsers.
- **ChatGPT's visible browser** uses a virtual screen (`Xvfb`) inside the container.
- **Tested** with Docker Desktop on Windows: Gemini and ChatGPT both answered from inside the container.

## Key points in assignment

A checklist of what the assignment asks for, how it is done, and where to find it. Everything works the same way for Gemini and ChatGPT unless it says otherwise.

### Required

| Asked for | How it is done | Where |
|---|---|---|
| One endpoint that returns the answer as JSON | `POST /v1/queries` | `create_query()` in `app/main.py` |
| One working target | Gemini | `app/gemini/` |
| Why this language and framework | Python, Playwright and FastAPI | [Choices](#choices) |
| Response format | The fields from the assignment, plus `links` | `create_query()` in `app/main.py`, example in [Try it](#try-it) |
| Error format and codes | The five required codes, plus `TARGET_ERROR` and `TARGET_CHANGED` | `app/errors.py`, `error_response()` in `app/main.py`, [Errors](#errors) |
| No official APIs or ready-made scrapers | Playwright opens the public websites | `app/base_scraper.py`, `requirements.txt` |
| No login | Every attempt starts with an empty session | `ask()` in `app/base_scraper.py` |
| What signed-out users see | Written down for both sites | [Investigation log](#investigation-log) |
| Browser or direct requests, and why | A browser, because the pages create anti-bot tokens | [Choices](#choices) |
| Detect blocks | 403, 429, 5xx, challenge pages and Gemini's own error message each give an error code | `check_for_block()`, `check_status()` and `get_answer()` in `app/base_scraper.py` |
| Retry, with a limit | At most 3 attempts, only for errors that can be temporary | `run_with_retries()` in `app/retry.py` |
| Back off | Waits 1 s, then 2 s | `run_with_retries()` in `app/retry.py` |
| Time out | 90 s for the whole request, then `TARGET_TIMEOUT` | `run_with_retries()` in `app/retry.py` |
| What to check first at higher volume | Four checks, in order | [Investigation log](#what-i-would-check-first-if-blocks-started-at-higher-volume) |
| A way to try it live | One curl command | [Try it](#try-it) |
| Tests: bad request, blocked target, retries | Fake responses, no browser or network | `tests/test_api.py`, `tests/test_scraper.py` |
| Investigation log | Findings, failures, blocks and next steps | [Investigation log](#investigation-log), [Limitations](#limitations-and-next-steps) |

### Bonus

| Asked for | How it is done | Where |
|---|---|---|
| Second target, chosen by `source` | ChatGPT | `app/chatgpt/`, [Bonus](#chatgpt-as-a-second-target) |
| Extra data | Links with their titles and addresses | `read_links()` in `app/base_page.py`, [Bonus](#links-from-the-answer) |
| Limit on simultaneous requests | At most 3 attempts at once, one browser per site | `free_places` in `app/retry.py`, [Bonus](#limit-on-simultaneous-requests) |
| Where a proxy or country plugs in | Explained with examples | [Bonus](#where-a-proxy-or-country-would-plug-in) |
| Dockerfile | Playwright's official image, plus a virtual screen for ChatGPT | `Dockerfile`, [Bonus](#run-with-docker) |
