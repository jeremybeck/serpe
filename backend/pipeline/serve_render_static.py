#!/usr/bin/env python3
"""Local stand-in for the Render static site in render.yaml (v1 polish proof).

Serves frontend/dist the way Render's static runtime does: an existing file wins,
otherwise the `routes` rewrites apply; every matching `headers` rule is added. The
rules are read from render.yaml itself, so `curl -I` here shows what the config asks
Render for. It is not Render: confirm on the real site with the runbook post-check.
Usage: serve_render_static.py [--port 3127]
"""
import argparse
import fnmatch
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]
site = next(s for s in yaml.safe_load((ROOT / 'render.yaml').read_text())['services'] if s.get('runtime') == 'static')
DIST = ROOT / site['staticPublishPath']
TYPES = {'.webmanifest': 'application/manifest+json', '.js': 'text/javascript', '.mjs': 'text/javascript'}


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, **TYPES}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def send_head(self):
        request = self.path.split('?', 1)[0]
        target = DIST / request.lstrip('/')
        if not (target.is_file() or (target.is_dir() and (target / 'index.html').is_file())):
            for route in site.get('routes', []):
                if route['type'] == 'rewrite' and fnmatch.fnmatch(request, route['source']):
                    self.path = route['destination']
                    break
        self._request = request
        return super().send_head()

    def end_headers(self):
        for rule in site.get('headers', []):
            if fnmatch.fnmatch(getattr(self, '_request', self.path), rule['path']):
                self.send_header(rule['name'], rule['value'])
        super().end_headers()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=3127)
    args = parser.parse_args()
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
