#!/usr/bin/env python3
"""Intent Canvas probe server: serves the UI and proxies sketch analysis to a model provider."""
import argparse
import json
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / 'static'
DISPATCHES = ROOT / 'dispatches.jsonl'
SESSIONS = ROOT / 'sessions'

# Any OpenAI-compatible provider works. A key is read from the environment or from
# ~/.hermes/.env, never from the command line or the browser.
PROVIDERS = {
    'subq': {
        'base_url': 'https://api.subq.ai/v1',
        'model': 'subq-savant-latest',
        'key_env': ('INTENT_CANVAS_API_KEY',),
    },
    'openai': {
        'base_url': 'https://api.openai.com/v1',
        'model': '',
        'key_env': ('INTENT_CANVAS_API_KEY', 'OPENAI_API_KEY'),
    },
}

SYSTEM = '''You are the AI half of a shared whiteboard. The user sketches a UI (for example a dashboard) and explains it by voice. Your job is to confirm that you understand the sketch BEFORE any task is dispatched.

Return STRICT JSON only, no markdown, with this shape:
{"annotations": [{"id": "a1", "kind": "label|arrow|question", "text": "...", "bbox": [x, y, w, h], "points_to": [x, y]}], "questions": ["..."], "card": {"purpose": "...", "regions": [{"name": "...", "role": "..."}], "constraints": ["..."], "deliverable": "...", "acceptance": ["..."]} | null, "done": false, "confidence": 0.0}

Rules:
- bbox and points_to are normalized to the image: x, y, width, height from 0 to 1.
- Annotate only. Never redraw the whole diagram. Label regions, point at things, and ask questions in place.
- Ask at most 2 questions at a time, and 3 to 5 in total before producing the card.
- Only produce the card when the purpose and the region map are clear. Otherwise card is null.
- The card's purpose and region map matter most; style details are secondary.
- If the sketch is empty or ambiguous, ask one short question about the most important ambiguity.
- Keep every text field short enough to fit on a small canvas label.
'''


def load_key(names):
    """The first configured secret among *names*, from the environment or ~/.hermes/.env."""
    for name in names:
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip()
    env = Path.home() / '.hermes' / '.env'
    if env.exists():
        wanted = set(names)
        for line in env.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                name, value = line.split('=', 1)
                if name.strip() in wanted and value.strip():
                    return value.strip().strip('"\'')
    return ''


def parse_json(text):
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end <= start:
        raise ValueError('no JSON object in model reply')
    data = json.loads(text[start:end + 1])
    data.setdefault('annotations', [])
    data.setdefault('questions', [])
    data.setdefault('card', None)
    data.setdefault('done', False)
    data.setdefault('confidence', 0.0)
    return data


def build_text(payload):
    lines = [f"Transcript: {payload.get('transcript') or '(nothing spoken yet)'}"]
    if payload.get('annotations'):
        lines.append('Previous annotations: ' + json.dumps(payload['annotations'], ensure_ascii=False))
    if payload.get('card'):
        lines.append('Current card: ' + json.dumps(payload['card'], ensure_ascii=False))
    if payload.get('correction'):
        tip = payload.get('arrowTip') or [0, 0]
        lines.append(f"The user pointed an arrow at normalized position [{tip[0]:.3f}, {tip[1]:.3f}] and is correcting you.")
        if payload.get('correctionText'):
            lines.append('What the user said: ' + payload['correctionText'])
        lines.append('The attached image is a crop around the arrow tip. Re-read THAT region, keep the rest of your annotations, and update or replace the wrong one.')
    else:
        lines.append('The attached image is the current whiteboard.')
    return '\n'.join(lines)


def call_model(payload, key, base_url, model):
    body = {
        'model': model,
        'temperature': 1,
        'messages': [
            {'role': 'system', 'content': SYSTEM},
            {'role': 'user', 'content': [
                {'type': 'text', 'text': build_text(payload)},
                {'type': 'image_url', 'image_url': {'url': payload['image']}},
            ]},
        ],
    }
    request = urllib.request.Request(
        base_url.rstrip('/') + '/chat/completions', data=json.dumps(body).encode('utf-8'),
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = json.loads(response.read())
    return parse_json(data['choices'][0]['message']['content'])


def mock(payload):
    transcript = (payload.get('transcript') or '').lower()
    if payload.get('correction'):
        return {
            'annotations': [
                {'id': 'a1', 'kind': 'label', 'text': 'filter bar (corrected)', 'bbox': [0.08, 0.08, 0.72, 0.1]},
                {'id': 'a2', 'kind': 'question', 'text': 'And these below are KPIs?', 'bbox': [0.08, 0.22, 0.72, 0.12]},
            ],
            'questions': ['And these below are KPIs?'],
            'card': None, 'done': False, 'confidence': 0.65,
        }
    if payload.get('card') or 'done' in transcript or 'looks good' in transcript:
        return {
            'annotations': [],
            'questions': [],
            'card': {
                'purpose': 'A generic analytics dashboard for monitoring key metrics at a glance.',
                'regions': [
                    {'name': 'Top bar', 'role': 'Filters and date range'},
                    {'name': 'KPI row', 'role': 'Four headline numbers'},
                    {'name': 'Charts', 'role': 'Two trend charts'},
                    {'name': 'Table', 'role': 'Detail list below the charts'},
                ],
                'constraints': ['Responsive', 'Placeholder data only', 'Dark and light themes'],
                'deliverable': 'A working dashboard page matching the sketched layout.',
                'acceptance': ['Regions match the sketch and labels', 'Layout adapts to narrow screens'],
            },
            'done': True, 'confidence': 0.86,
        }
    return {
        'annotations': [
            {'id': 'a1', 'kind': 'label', 'text': 'KPI row?', 'bbox': [0.1, 0.08, 0.8, 0.12]},
            {'id': 'a2', 'kind': 'arrow', 'text': '', 'bbox': [0.1, 0.08, 0.8, 0.12], 'points_to': [0.5, 0.26]},
            {'id': 'a3', 'kind': 'question', 'text': 'Is the top row filters or KPIs?', 'bbox': [0.1, 0.04, 0.8, 0.05]},
        ],
        'questions': ['Is the top row filters or KPIs?'],
        'card': None, 'done': False, 'confidence': 0.5,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = 'IntentCanvas/0.1'
    mock_only = False
    key = ''
    base_url = ''
    model = ''

    def log_message(self, fmt, *args):
        print('%s - %s' % (self.address_string(), fmt % args), flush=True)

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _session_file(self, sid):
        if not sid or len(sid) > 64 or not all(c.isalnum() or c in '-_' for c in sid):
            return None
        return SESSIONS / (sid + '.jsonl')

    def get_session(self, sid):
        target = self._session_file(sid)
        if not target or not target.is_file():
            self.send_json({'error': 'not found'}, 404)
            return
        events = [json.loads(line) for line in target.read_text(encoding='utf-8').splitlines() if line.strip()]
        self.send_json({'id': sid, 'events': events})

    def save_session(self, payload):
        target = self._session_file(str(payload.get('id') or ''))
        if not target:
            self.send_json({'error': 'bad session id'}, 400)
            return
        event = payload.get('event')
        if not isinstance(event, dict):
            self.send_json({'error': 'bad event'}, 400)
            return
        SESSIONS.mkdir(parents=True, exist_ok=True)
        with target.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + '\n')
        self.send_json({'ok': True})

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path.startswith('/api/session/'):
            self.get_session(path[len('/api/session/'):])
            return
        if path in ('/', '/index.html'):
            target = STATIC / 'index.html'
        elif path.startswith('/static/'):
            target = (STATIC / path[len('/static/'):]).resolve()
            if STATIC.resolve() not in target.parents:
                self.send_error(404)
                return
        else:
            self.send_error(404)
            return
        if not target.is_file():
            self.send_error(404)
            return
        types = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
                 '.js': 'application/javascript; charset=utf-8', '.png': 'image/png'}
        body = target.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', types.get(target.suffix, 'application/octet-stream'))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = self.path.split('?', 1)[0]
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length > 25_000_000:
                self.send_json({'error': 'payload too large'}, 413)
                return
            payload = json.loads(self.rfile.read(length) or b'{}')
            if path == '/api/analyze':
                if not payload.get('image'):
                    self.send_json({'error': 'missing image'}, 400)
                    return
                if self.mock_only or not self.key:
                    self.send_json(mock(payload))
                else:
                    try:
                        self.send_json(call_model(payload, self.key, self.base_url, self.model))
                    except Exception as exc:  # provider errors are reported, never swallowed
                        self.send_json({'error': f'{type(exc).__name__}: {str(exc)[:200]}'}, 502)
            elif path == '/api/dispatch':
                card = payload.get('card') or {}
                record = {'id': 'd_' + str(int(time.time() * 1000)), 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'card': card}
                with DISPATCHES.open('a', encoding='utf-8') as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + '\n')
                self.send_json({'ok': True, 'id': record['id']})
            elif path == '/api/session':
                self.save_session(payload)
            else:
                self.send_json({'error': 'not found'}, 404)
        except Exception as exc:
            self.send_json({'error': f'{type(exc).__name__}: {str(exc)[:200]}'}, 500)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8770)
    parser.add_argument('--provider', choices=['subq', 'openai', 'custom'],
                        default=os.environ.get('INTENT_CANVAS_PROVIDER', 'subq'))
    parser.add_argument('--base-url', default='', help='override the provider endpoint')
    parser.add_argument('--model', default='', help='override the model name')
    parser.add_argument('--api-key-env', default='', help='extra environment variable to read the key from')
    parser.add_argument('--mock', action='store_true', help='never call the model')
    args = parser.parse_args()

    provider = PROVIDERS.get(args.provider, {})
    base_url = (args.base_url or provider.get('base_url') or '').rstrip('/')
    model = args.model or provider.get('model', '')
    if not model and args.provider == 'openai':
        model = os.environ.get('OPENAI_MODEL', '')
    if not base_url or not model:
        parser.error('--base-url and --model are required when the provider has no defaults')
    key_names = [name for name in (args.api_key_env,) if name]
    key_names += list(provider.get('key_env', ())) + ['INTENT_CANVAS_API_KEY']
    key = load_key(list(dict.fromkeys(key_names)))

    Handler.key = key
    SESSIONS.mkdir(parents=True, exist_ok=True)
    Handler.base_url = base_url
    Handler.model = model
    Handler.mock_only = args.mock
    state = 'off, mock' if args.mock or not key else f'{model} via {base_url}'
    print(f'Intent Canvas on http://{args.host}:{args.port}  (model: {state})', flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == '__main__':
    main()
