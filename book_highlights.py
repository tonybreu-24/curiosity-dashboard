"""Read-only Notion adapter for Curiosity 1.8.6. No third-party dependencies.
Call BookHighlights.snapshot(existing_notion_token) from the authenticated server route.
"""
import datetime as dt
import hashlib
import json
import re
import threading
import time
from urllib import request, error, parse

LIBRARY_SOURCE = '86742cd8-c397-8333-91c7-879074056e50'
VERSION = '2025-09-03'


def rich_text(items):
    return ''.join(x.get('plain_text', x.get('text', {}).get('content', '')) for x in items or [])


def prop_text(props, name):
    p = props.get(name, {})
    return rich_text(p.get(p.get('type'), [])) if p.get('type') in ('title', 'rich_text') else ''


def page_url(id):
    return 'https://www.notion.so/' + id.replace('-', '')


def extract_highlight(page, block):
    """Read explicit location markers, regardless of Notion rich-text segmentation.

    Preserve source links when available; otherwise link to the exact Notion block.
    Do not treat arbitrary notes as quotations.
    """
    kind = block.get('type')
    if kind not in ('paragraph', 'quote', 'bulleted_list_item', 'numbered_list_item', 'callout'):
        return None
    runs = block.get(kind, {}).get('rich_text', [])
    full = rich_text(runs).strip()
    marker = re.search(r'\s*\(?\[?(Location|Page)\s+([\w.,–—-]+)\]?\)?\s*$', full, re.I)
    if not marker or not block.get('id'):
        return None
    quote = full[:marker.start()].rstrip(' ([\t\n')
    if not quote: return None
    label = marker.group(1) + ' ' + marker.group(2)
    source = ''
    for run in reversed(runs):
        url = run.get('href') or (run.get('text', {}).get('link') or {}).get('url') or ''
        try: parsed = parse.urlparse(url)
        except ValueError: continue
        if parsed.scheme == 'https' and parsed.hostname and (parsed.hostname in ('readwise.io', 'www.readwise.io', 'read.amazon.com') or parsed.hostname == 'amazon.com' or parsed.hostname.endswith('.amazon.com')):
            source = url
            break
    props = page.get('properties', {})
    title = prop_text(props, 'Title') or prop_text(props, 'Full Title') or next((rich_text(v.get('title', [])) for v in props.values() if v.get('type') == 'title'), '')
    relations = props.get('Reading History', {}).get('relation', [])
    notion = page.get('url') or page_url(page['id'])
    return {'id': block['id'], 'title': title,
            'author': prop_text(props, 'Author'), 'text': quote, 'location': label,
            'source_url': source or notion.split('#')[0]+'#'+block['id'].replace('-', ''), 'notion_url': notion,
            'reading_url': page_url(relations[0]['id']) if len(relations) == 1 else ''}


class BookHighlights:
    def __init__(self, transport=None, ttl=900):
        self.transport = transport or self._request
        self.ttl = ttl
        self.lock = threading.Lock()
        self.cache = None
        self.key = None
        self.last_request = 0
        self.last_success = 0
        self.pages = {}

    def _request(self, token, method, path, body=None):
        for attempt in range(4):
            time.sleep(max(0, 0.36 - (time.monotonic() - self.last_request)))
            req = request.Request('https://api.notion.com/v1' + path,
                data=json.dumps(body).encode() if body is not None else None,
                headers={'Authorization': 'Bearer '+token, 'Notion-Version': VERSION,
                         'Content-Type': 'application/json'}, method=method)
            self.last_request = time.monotonic()
            try:
                with request.urlopen(req, timeout=15) as response:
                    return json.load(response)
            except error.HTTPError as exc:
                if exc.code == 429 and attempt < 3:
                    try: delay = min(15, max(1, float(exc.headers.get('Retry-After', 1))))
                    except ValueError: delay = 1
                    time.sleep(delay)
                    continue
                raise RuntimeError('Notion returned HTTP '+str(exc.code)) from None
        raise RuntimeError('Notion rate limited book sync')

    def _paginate(self, token, method, path, body=None):
        cursor = None
        seen = set()
        while True:
            params = {'page_size': 100}
            if cursor: params['start_cursor'] = cursor
            if method == 'POST':
                data = self.transport(token, method, path, {**(body or {}), **params})
            else:
                data = self.transport(token, method, path+'?'+parse.urlencode(params))
            yield from data['results']
            if not data.get('has_more'): break
            cursor = data.get('next_cursor')
            if not cursor or cursor in seen: raise RuntimeError('Invalid Notion pagination')
            seen.add(cursor)

    def _blocks(self, token, id):
        # Iterative traversal includes nested exports without querying unrelated databases.
        stack = [id]
        while stack:
            for b in self._paginate(token, 'GET', '/blocks/'+stack.pop()+'/children'):
                yield b
                if b.get('has_children') and b.get('type') not in ('child_database','child_page'):
                    stack.append(b['id'])

    def snapshot(self, token):
        if not isinstance(token, str) or not token.strip():
            raise RuntimeError('Existing Notion connection required')
        with self.lock:
            key = hashlib.sha256(token.encode()).hexdigest()
            if self.key != key:
                self.key, self.cache, self.last_success, self.pages = key, None, 0, {}
            if self.cache is not None and time.monotonic()-self.last_success < self.ttl:
                return self.cache
            try:
                pages = list(self._paginate(token, 'POST', '/data_sources/'+LIBRARY_SOURCE+'/query',
                    {'filter': {'property':'Category', 'select':{'equals':'Books'}}}))
                highlights = {}
                updated = {}
                block_count = 0
                types = {}
                for p in pages:
                    if p.get('archived') or p.get('in_trash'): continue
                    stamp = p.get('last_edited_time')
                    prior = self.pages.get(p['id'])
                    if stamp and prior and prior[0] == stamp:
                        rows, count, kinds = prior[1:]
                    else:
                        blocks = list(self._blocks(token, p['id']))
                        count = len(blocks)
                        kinds = {}
                        for b in blocks:
                            k = b.get('type', 'unknown'); kinds[k] = kinds.get(k, 0) + 1
                        rows = [h for b in blocks if (h:=extract_highlight(p,b)) and h['title']]
                    block_count += count
                    for k, n in kinds.items(): types[k] = types.get(k,0) + n
                    updated[p['id']] = (stamp,rows,count,kinds)
                    highlights.update((h['id'],h) for h in rows)
                self.pages = updated
                self.cache = {'highlights': sorted(highlights.values(),key=lambda h:h['id']),
                              'diagnostics': {'books': len(updated), 'blocks': block_count, 'highlights': len(highlights), 'block_types': types},
                              'synced_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'stale': False}
                self.last_success = time.monotonic()
                return self.cache
            except Exception:
                if self.cache is not None:
                    return {**self.cache, 'stale': True}
                raise RuntimeError('Book sync failed; check existing Notion connection and Library access') from None


class BookSync:
    """Nonblocking, token-scoped facade for hosted HTTP requests.

    Initial large imports can outlast a reverse proxy request. One worker per
    active token fetches the index while requests return a pending status.
    Results are in process memory only; no Notion writes or AI calls.
    """
    def __init__(self, factory=BookHighlights, ttl=900, retry=30):
        self.factory = factory
        self.ttl = ttl
        self.retry = retry
        self.lock = threading.Lock()
        self.key = None
        self.adapter = None
        self.result = None
        self.running = False
        self.next_refresh = 0
        self.failure = None

    def status(self, token):
        key = hashlib.sha256(token.encode()).hexdigest()
        with self.lock:
            if key != self.key:
                self.key, self.adapter = key, self.factory()
                self.result, self.running, self.next_refresh, self.failure = None, False, 0, None
            if not self.running and time.monotonic() >= self.next_refresh:
                self.running = True
                adapter = self.adapter
                def refresh():
                    try:
                        result = adapter.snapshot(token)
                        failure = None
                    except Exception:
                        result = None
                        failure = 'Book sync failed; check Curiosity integration access to the Readwise Library in Notion.'
                    with self.lock:
                        if self.adapter is not adapter:
                            return
                        self.running = False
                        self.failure = failure
                        if result is not None:
                            self.result = result
                        elif self.result is not None:
                            self.result = {**self.result, 'stale': True}
                        self.next_refresh = time.monotonic() + (self.retry if failure or (result and result.get('stale')) else self.ttl)
                threading.Thread(target=refresh, daemon=True).start()
            if self.running:
                return {**(self.result or {}), 'pending': True}
            if self.result is not None:
                return self.result
            raise ValueError(self.failure or 'Book sync unavailable')
