# LLM Web Scraping API

A small service that sends a prompt to Gemini through its public website, signed out, and returns the answer as JSON.
It opens the real page in a hidden browser, types the prompt, waits for the answer to finish and reads it from the page.

**Status:** Gemini works. ChatGPT, the bonus target, is not implemented and returns a clear error.

**Bonus items done:** limit on simultaneous requests, proxy and country plug-in point, links from the answer. See [Bonus](#bonus).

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

Expect roughly 15 seconds for a short answer, and longer if an attempt has to be retried. No request takes much more than 90 seconds.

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
| `SOURCE_NOT_SUPPORTED` | 400 | no | `chatgpt` is a valid source, but not implemented yet |
| `TARGET_BLOCKED` | 502 | yes | HTTP 403, Google's block page, or a "verify you are human" page |
| `TARGET_RATE_LIMITED` | 429 | yes | Gemini answered with HTTP 429 |
| `TARGET_TIMEOUT` | 504 | yes | Gemini was too slow or never answered |
| `TARGET_ERROR` | 502 | yes | Gemini failed: a 5xx, a failed connection, a prompt it did not accept, an empty answer, or its own error message |
| `TARGET_CHANGED` | 502 | no | The page loaded, but its design is one the service does not know |
| `INTERNAL_ERROR` | 500 | no | An unexpected error in the service or its browser |

The service retries the retryable errors itself: up to 3 attempts, waiting 1 s and then 2 s between them, all within 90 s.

## Tests

```bash
python -m pytest
```

The tests need no browser and no network. They cover bad requests, a blocked target, retries, the time limit, the limit on simultaneous requests, and block detection with fake Gemini responses.

## Bonus

### Limit on simultaneous requests

At most 3 attempts run at once. Other requests wait for a free place, and that wait counts towards their 90 s. So ten simultaneous calls open one browser and at most 3 Gemini pages, but the last ones can time out if Gemini is slow.

### Where a proxy or country would plug in

The service uses no proxy today. Both places are in `app/gemini/scraper.py`:

- **One proxy for all requests:** in `launch_browser()`, the only place with browser settings.
  ```python
  chromium.launch(headless=True, proxy={"server": "http://proxy.example:8080"})
  ```
- **A country per request:** in `ask()`, where each attempt opens its own session. All requests share one browser, so the country has to be chosen here. A new request field, such as `geo_location: "US"`, would pick the proxy.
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

## How it works

| File | Job |
|---|---|
| `app/main.py` | The endpoint, request validation and JSON responses |
| `app/retry.py` | Attempts, waits, the 90 s limit and the limit of 3 at once |
| `app/errors.py` | Every error code, its HTTP status and whether it is retryable |
| `app/gemini/scraper.py` | One attempt from start to finish, and block detection |
| `app/gemini/base_page.py` | The steps both Gemini page designs share |
| `app/gemini/old_page.py`, `new_page.py` | What differs between the two designs |

All requests share one browser. Each attempt gets its own fresh session, like a new private window: no cookies, no history, signed out.

## Choices

- **Gemini, not ChatGPT:** a manual check showed that signed-out chat works on Gemini. From what I read, signed-out ChatGPT adds several token steps and Cloudflare checks that often stop automated browsers. I did not test that myself.
- **A browser, not direct requests:** every message to Gemini carries a `botguardResponse`, an anti-bot token made by Google's JavaScript in the page. A plain HTTP client can't produce it. In a real browser, the page makes it by itself.
- **Reading the page, not the network:** the address of the chat request differed between sessions, so what the user sees is the steadier source.
- **Python and Playwright:** Playwright waits for elements by itself, supports async, and makes fresh sessions cheap.
- **FastAPI and async:** a request spends most of its time waiting for Gemini. With async, the service handles other requests meanwhile, and it can cancel one cleanly when its time is up.

## Investigation log

### What I found on the site

I first asked a question by hand in a private window, signed out, with DevTools open.

- **Network calls:** the chat goes to `geminiweb-pa.clients6.google.com`, over Google's WebChannel protocol. One question took six requests: open a channel, open a long-lived `GET`, start a session, send the prompt, disconnect, and close.
- **How the answer arrives:** it streams in piece by piece. From how the protocol works, it comes through the long-lived `GET`. DevTools could not show that response body, so I have not seen the raw format.
- **Session and cookies:** the only cookie was `NID`, an anonymous one. There was no account cookie.
- **Signed-out experience:** the request asked for the Flash-Lite model. The page invites you to sign in to create images and connect Google apps.

### What did not work, and what I changed

1. **Gemini has two page designs.** My script worked once, then could not find the prompt box. The saved page showed a different design with a different text editor. I wrote one class per design, and the service checks which one it got. A design it doesn't know gives `TARGET_CHANGED`.
2. **The prompt was typed but not sent.** I pressed Enter right after filling the box, and Gemini ignored it. Gemini empties the box when it accepts a prompt, so I now click "Send message", check that the box is empty, and click once more if it isn't. In one later run the first click was ignored and the second one worked.
3. **Gemini accepted the prompt and never answered.** The page kept its loading animation, with no error. The service now gives an answer 25 s to start, then tries again in a fresh session.
4. **Gemini returned its own error as an answer.** The reply was "I seem to be encountering an error. Can I try something else for you?", and the page marked it as a normal finished answer. I found nothing in the page that separates the two, so the service recognises the sentence itself and returns `TARGET_ERROR`.
5. **The chat address changed.** By hand I saw `/v1/executeGraphqlStream`; in Playwright it was `/v1/processSession` on the same host. The service watches the host, not the path, for 403, 429 and 5xx.
6. **Long answers could have been cut short.** On the old design, I treated an answer as finished when its text stopped changing for 2 s. While reviewing the code I saw that a longer pause would cut it off. The service now first waits for the "Stop response" button to disappear.
7. **Button labels leaked into the answer.** A long answer ended with `prompt_suggestion` and `Yes`, from a suggestion button placed inside it. Gemini marks those blocks with `data-hide-from-message-actions`, so the service removes them before reading the text. Later I asked for a code block and for sources, and found more: icon names such as `content_copy` on code blocks (new design), and source labels and suggestions (old design). Each page class now lists the elements that are not part of the answer, and the service removes them all.

### Blocks I met

I never got a 403, a 429 or a challenge page. What I met was quieter: after many automated sessions from one network, Gemini accepted prompts but stopped answering, even short ones. The live service returned `TARGET_TIMEOUT` for both of my test questions.

I moved to another network, and the same code answered both: the short question on the first attempt, the long one on the second. That suggests Gemini limits by address, but one comparison is not proof.

**How the service detects blocks**
- **Before sending the prompt:** a redirect to Google's `/sorry/` page, the texts "unusual traffic" or "verify you are human", and HTTP 403, 429 or 5xx.
- **After sending it:** 403, 429 or 5xx from the chat host, an answer that never starts, and Gemini's own error message.

The checks for block pages and refused requests are based on known behaviour and tested with fake responses, because I never met those cases live.

### What I would check first if blocks started at higher volume

1. **The error codes in the log.** Stalls, 403s and 429s point to different causes.
2. **The address.** Ask the same question by hand from the same network, then from another one. If only the first fails, the address is limited.
3. **The request rate.** Space requests out and see if answers come back.
4. **The browser.** Compare a hidden browser with a visible one from the same address.

## Limitations and next steps

- **Reliability:** Gemini still stalls now and then. Retries recover some requests, but not all.
- **Long answers on the old design:** I have confirmed a long answer on the new design, but not yet on the old one.
- **Error wording:** Gemini's own error is recognised by one exact sentence. Other wordings would get through until they are added to the list.
- **EU visitors:** Google may show a cookie consent page first. I never saw one, and the service would report it as `TARGET_CHANGED`.
- **Plain text only:** a table arrives as text with tabs between the columns, and a code block loses its formatting marks. I checked one table (old design) and one code block (new design). Image captions can appear in the text.

**What I would do next**
1. **BONUS: Add a Dockerfile.**
2. **BONUS: Return more data,** such as markdown and the model name.
3. **BONUS: Add ChatGPT** as a second scraper, chosen by `source`.
