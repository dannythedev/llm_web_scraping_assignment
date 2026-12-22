"""What is different about ChatGPT. The work itself is in base_scraper.py."""
from app.base_scraper import BaseScraper
from app.chatgpt.page import ChatGPTPage


class ChatGPTScraper(BaseScraper):
    URL = "https://chatgpt.com/"
    CHAT_URL = "https://chatgpt.com/unauth-mweb/conversation"
    PAGES = (ChatGPTPage,)
    # A hidden browser got a "Verify you are human" page. A visible one got the chat.
    HEADLESS = False
