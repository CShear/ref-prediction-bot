"""Fetch news from Google News RSS and NewsData.io for market context."""

from urllib.parse import quote_plus

import feedparser
import httpx
import structlog

from pmbot.config import settings

logger = structlog.get_logger()


class NewsFetcher:
    """Gathers recent news relevant to a market question."""

    async def build_news_summary(self, question: str, max_articles: int = 5) -> str:
        """Fetch news from multiple sources and build a summary string.

        Returns a truncated summary suitable for an LLM prompt (~2000 chars).
        """
        articles: list[dict] = []

        # Google News RSS (always free)
        try:
            rss_articles = await self._fetch_google_news(question)
            articles.extend(rss_articles)
        except Exception as e:
            logger.warning("google_news_failed", error=str(e))

        # NewsData.io (free tier: 200 req/day)
        if settings.newsdata_api_key:
            try:
                nd_articles = await self._fetch_newsdata(question)
                articles.extend(nd_articles)
            except Exception as e:
                logger.warning("newsdata_failed", error=str(e))

        if not articles:
            return "No recent news articles found."

        # Deduplicate by title similarity and take top N
        seen_titles: set[str] = set()
        unique: list[dict] = []
        for a in articles:
            title_key = a["title"].lower()[:50]
            if title_key not in seen_titles:
                seen_titles.add(title_key)
                unique.append(a)

        unique = unique[:max_articles]

        # Build summary string
        lines = []
        for i, a in enumerate(unique, 1):
            line = f"{i}. [{a['source']}] {a['title']}"
            if a.get("snippet"):
                line += f" — {a['snippet'][:200]}"
            lines.append(line)

        summary = "\n".join(lines)
        # Truncate to ~2000 chars for prompt budget
        if len(summary) > 2000:
            summary = summary[:1997] + "..."
        return summary

    async def _fetch_google_news(self, query: str) -> list[dict]:
        """Parse Google News RSS feed for a query."""
        encoded = quote_plus(query)
        url = f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url)
            response.raise_for_status()

        feed = feedparser.parse(response.text)
        articles = []
        for entry in feed.entries[:10]:
            articles.append({
                "title": entry.get("title", ""),
                "source": entry.get("source", {}).get("title", "Google News"),
                "url": entry.get("link", ""),
                "snippet": entry.get("summary", ""),
                "published": entry.get("published", ""),
            })
        return articles

    async def _fetch_newsdata(self, query: str) -> list[dict]:
        """Fetch from NewsData.io API."""
        url = "https://newsdata.io/api/1/latest"
        params = {
            "apikey": settings.newsdata_api_key,
            "q": query,
            "language": "en",
            "size": 5,
        }

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()

        data = response.json()
        articles = []
        for item in data.get("results", []):
            articles.append({
                "title": item.get("title", ""),
                "source": item.get("source_name", "NewsData"),
                "url": item.get("link", ""),
                "snippet": item.get("description", ""),
                "published": item.get("pubDate", ""),
            })
        return articles
