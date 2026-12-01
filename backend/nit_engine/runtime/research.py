"""External research for the lesson model, collected ahead of class and never during a turn.

Modes (NIT_RESEARCH_MODE):
  model   (default) the model proposes deeper questions from its own field knowledge; no sources.
  search  concept notes come first from a web-search API (NIT_SEARCH_URL, NIT_SEARCH_API_KEY; a
          Bearer-auth POST). Firecrawl (https://api.firecrawl.dev/v2/search, {query, limit} ->
          {data: {web: [{title, url, description}]}}) and Tavily-style ({query, max_results} ->
          {results: [{title, url, content}]}) are understood; the proposals cite only the notes
          that call returned.
  off     no external proposals are built.

Notes are background for faculty review and for shaping a question. They are not shown to
students and never copied into a coach sentence.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

MODES = ('model', 'search', 'off')
NOTES_PER_CONCEPT = 2
SNIPPET_CHARS = 280
REQUEST_TIMEOUT = 8
BUDGET_SECONDS = 45


def mode():
    value = os.environ.get('NIT_RESEARCH_MODE', 'model').strip().lower()
    return value if value in MODES else 'model'


def max_calls():
    try:
        return max(1, min(8, int(os.environ.get('NIT_RESEARCH_MAX_CALLS', '3'))))
    except ValueError:
        return 3


class SearchResearcher:
    """One short search per concept inside a fixed time budget; a failed search is skipped."""

    def __init__(self, url=None, api_key=None, *, timeout=REQUEST_TIMEOUT, budget=BUDGET_SECONDS,
                 opener=None, clock=time.monotonic):
        self.url = url or os.environ.get('NIT_SEARCH_URL')
        self.api_key = api_key or os.environ.get('NIT_SEARCH_API_KEY')
        self.timeout, self.budget = timeout, budget
        self.opener = opener or urllib.request.urlopen
        self.clock = clock
        if not (self.url and self.api_key):
            raise ValueError('search_not_configured')
        if not self.url.startswith('https://') and os.environ.get('NIT_ALLOW_LOCAL_HTTP') != '1':
            raise ValueError('search_url_not_https')

    def _search(self, query):
        limit = {'limit': NOTES_PER_CONCEPT} if 'firecrawl' in self.url.lower() else {'max_results': NOTES_PER_CONCEPT}
        body = json.dumps({'query': query, **limit}, ensure_ascii=False).encode()
        request = urllib.request.Request(self.url, data=body, method='POST', headers={
            'Content-Type': 'application/json', 'Authorization': 'Bearer ' + self.api_key})
        with self.opener(request, timeout=self.timeout) as response:
            data = json.loads(response.read(200_000).decode('utf-8', 'replace'))
        if not isinstance(data, dict):
            return []
        results = data.get('results')
        if results is None:  # Firecrawl: {"data": {"web": [...]}} (older: {"data": [...]})
            inner = data.get('data')
            results = inner.get('web') if isinstance(inner, dict) else inner
        return results if isinstance(results, list) else []

    def notes(self, terms, topic=''):
        """[{'id', 'term', 'title', 'url', 'snippet'}] for the terms; stops when the budget is spent."""
        started, found = self.clock(), []
        for term in terms:
            if self.clock() - started > self.budget:
                break
            try:
                results = self._search((str(topic) + ' ' + term).strip()[:120])
            except (urllib.error.URLError, OSError, ValueError, TimeoutError):
                continue
            for item in results[:NOTES_PER_CONCEPT]:
                if not isinstance(item, dict):
                    continue
                url = str(item.get('url') or '')
                snippet = re.sub(r'\s+', ' ', str(item.get('content') or item.get('description') or item.get('snippet') or '')).strip()
                if not url.startswith('https://') or len(snippet) < 20:
                    continue
                found.append({'id': 'n%d' % (len(found) + 1), 'term': term,
                              'title': re.sub(r'\s+', ' ', str(item.get('title') or ''))[:100],
                              'url': url[:300], 'snippet': snippet[:SNIPPET_CHARS]})
        return found


def researcher():
    """The configured search researcher, or None (model knowledge only)."""
    if mode() != 'search':
        return None
    try:
        return SearchResearcher()
    except ValueError:
        return None
