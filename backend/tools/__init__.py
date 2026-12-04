"""
Tool imports for the agent system.
Tools are LangChain @tool-decorated functions.
"""
from tools.google_scraper import google_scraper
from tools.open_access import open_access_scraper
from tools.web_scraper import web_scraper

__all__ = ["google_scraper", "open_access_scraper", "web_scraper"]