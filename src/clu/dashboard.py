"""Generate or serve a local Clu operations dashboard."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from clu.observability import render_dashboard, snapshot


def _page(data: dict, refresh_seconds: int = 0) -> str:
    body = render_dashboard(data)
    if not refresh_seconds:
        return body
    # Refresh just the dashboard content; do not navigate, alter the URL, or
    # discard the operator's scroll position every poll interval.
    script = f"""<script>
(() => {{
  const refreshMs = {refresh_seconds * 1000};
  let refreshing = false;
  setInterval(async () => {{
    if (refreshing || document.visibilityState === 'hidden') return;
    refreshing = true;
    try {{
      const response = await fetch('/', {{cache: 'no-store'}});
      if (!response.ok) return;
      const next = new DOMParser().parseFromString(await response.text(), 'text/html');
      const main = next.querySelector('main');
      const status = next.querySelector('header .status');
      if (main && status) {{
        const currentMain = document.querySelector('main');
        const currentSearch = currentMain?.querySelector('#event-search');
        const searchValue = currentSearch?.value ?? '';
        const activeFilter = currentMain?.querySelector('[data-event-filter][aria-pressed="true"]')?.dataset.eventFilter ?? 'all';
        document.querySelector('main')?.replaceWith(main);
        document.querySelector('header .status')?.replaceWith(status);
        const newSearch = main.querySelector('#event-search');
        if (newSearch) newSearch.value = searchValue;
        const matchingFilter = [...main.querySelectorAll('[data-event-filter]')].find(
          button => button.dataset.eventFilter === activeFilter
        );
        if (matchingFilter) matchingFilter.click();
        else main.querySelector('[data-event-filter="all"]')?.click();
      }}
    }} catch (_) {{ /* transient local server/log read failure; retry next interval */ }}
    finally {{ refreshing = false; }}
  }}, refreshMs);
}})();
</script>"""
    return body.replace("</body>", script + "</body>")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or serve a local Clu operations dashboard")
    parser.add_argument("--dir", help="Perf directory (default: ~/.clu/perf or CLU_PERF_DIR)")
    parser.add_argument("--output", default="clu-dashboard.html", help="Static dashboard output path")
    parser.add_argument("--serve", action="store_true", help="Serve a live-refreshing dashboard over HTTP")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address; defaults to localhost only")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--refresh", type=int, default=5, help="Live refresh interval in seconds")
    args = parser.parse_args(argv)
    directory = args.dir
    if args.serve:
        if args.refresh < 1:
            parser.error("--refresh must be at least one second")
        if args.host not in {"127.0.0.1", "localhost", "::1"} and os.environ.get("CLU_DASHBOARD_ALLOW_REMOTE") != "1":
            parser.error("remote binding requires CLU_DASHBOARD_ALLOW_REMOTE=1; dashboard data may be sensitive")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path not in {"/", "/index.html"}:
                    self.send_error(404)
                    return
                content_type, content = "text/html; charset=utf-8", _page(snapshot(directory), args.refresh).encode()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, fmt, *values):
                return

        server = ThreadingHTTPServer((args.host, args.port), Handler)
        print(f"Clu dashboard listening at http://{args.host}:{server.server_port}/ (Ctrl-C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    output = Path(args.output).expanduser()
    output.write_text(_page(snapshot(directory)), encoding="utf-8")
    print(f"Dashboard written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
