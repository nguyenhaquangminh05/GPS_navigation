#!/usr/bin/env python3
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

PANEL_HOST = "0.0.0.0"
PANEL_PORT = 8080
MAP_PORT = 8000


HTML_PAGE = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>GPS Control Panel</title>
  <style>
    :root {{
      --bg: #0f172a;
      --panel: #111827;
      --card: #1f2937;
      --muted: #94a3b8;
      --text: #e5e7eb;
      --good: #16a34a;
      --bad: #dc2626;
      --warn: #d97706;
      --line: #334155;
      --accent: #2563eb;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
    }}
    .wrap {{
      max-width: 1400px;
      margin: 0 auto;
      padding: 16px;
    }}
    h1 {{ margin: 0 0 8px; font-size: 28px; }}
    .sub {{ color: var(--muted); margin-bottom: 16px; }}
    .grid {{
      display: grid;
      grid-template-columns: 1.1fr 1.4fr;
      gap: 16px;
    }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 16px;
      box-shadow: 0 10px 30px rgba(0,0,0,0.2);
    }}
    .status-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
      margin-top: 12px;
    }}
    .status-box {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 12px;
    }}
    .status-name {{ font-weight: bold; margin-bottom: 8px; }}
    .pill {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: bold;
    }}
    .running {{ background: rgba(22,163,74,0.15); color: #4ade80; }}
    .stopped {{ background: rgba(220,38,38,0.15); color: #f87171; }}
    .controls {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
      margin-top: 16px;
    }}
    button, .linkbtn {{
      width: 100%;
      border: 0;
      border-radius: 12px;
      padding: 12px 14px;
      font-size: 14px;
      font-weight: bold;
      cursor: pointer;
      color: white;
      background: var(--accent);
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }}
    button.secondary {{ background: #475569; }}
    button.warn {{ background: var(--warn); }}
    button.danger {{ background: var(--bad); }}
    button:disabled {{ opacity: 0.5; cursor: not-allowed; }}
    .small {{ font-size: 13px; color: var(--muted); margin-top: 10px; }}
    .logbox {{
      height: 300px;
      overflow: auto;
      background: #020617;
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px;
      white-space: pre-wrap;
      font-family: monospace;
      font-size: 12px;
      line-height: 1.5;
    }}
    .mapframe {{
      width: 100%;
      height: 540px;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: #0b1220;
    }}
    .top-actions {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }}
    .toast {{
      margin-top: 12px;
      padding: 10px 12px;
      border-radius: 10px;
      background: rgba(37,99,235,0.15);
      color: #bfdbfe;
      display: none;
    }}
    @media (max-width: 980px) {{
      .grid {{ grid-template-columns: 1fr; }}
      .status-grid {{ grid-template-columns: 1fr; }}
      .controls {{ grid-template-columns: 1fr; }}
      .mapframe {{ height: 420px; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>GPS Web Control Panel</h1>
    <div class="sub">Run via SSH on NUC, then open this page on your laptop browser.</div>

    <div class="grid">
      <div class="card">
        <div class="top-actions">
          <a class="linkbtn" id="mapLink" target="_blank" rel="noopener noreferrer">Open map in new tab</a>
          <button class="secondary" onclick="refreshMapFrame()">Reload map frame</button>
        </div>

        <div class="status-grid" id="statusGrid"></div>

        <div class="controls">
          <button onclick="act('restart_map')">Restart Map</button>
          <button onclick="act('start_logger')">Start Path Logger</button>
          <button class="secondary" onclick="act('stop_logger')">Stop Path Logger</button>
          <button onclick="act('start_match')">Start Match</button>
          <button class="secondary" onclick="act('stop_match')">Stop Match</button>
          <button class="warn" onclick="act('stop_all_modes')">Stop Logger + Match</button>
          <button class="secondary" onclick="act('start_core')">Ensure Main + Map Running</button>
          <button class="danger" onclick="act('stop_all')">Stop All</button>
        </div>

        <div class="small">
          When starting <b>match</b>, the panel automatically stops <b>logger</b>. When starting <b>logger</b>, it automatically stops <b>match</b>.
        </div>
        <div class="toast" id="toast"></div>
      </div>

      <div class="card">
        <iframe id="mapFrame" class="mapframe" src=""></iframe>
      </div>
    </div>

    <div class="card" style="margin-top:16px;">
      <h3 style="margin-top:0;">Logs</h3>
      <div id="logbox" class="logbox"></div>
    </div>
  </div>

  <script>
    const mapUrl = `http://${{location.hostname}}:{MAP_PORT}/`;
    document.getElementById('mapLink').href = mapUrl;
    document.getElementById('mapFrame').src = mapUrl;

    function refreshMapFrame() {{
      const frame = document.getElementById('mapFrame');
      frame.src = mapUrl + '?t=' + Date.now();
    }}

    function showToast(msg) {{
      const el = document.getElementById('toast');
      el.textContent = msg;
      el.style.display = 'block';
      clearTimeout(window.__toastTimer);
      window.__toastTimer = setTimeout(() => el.style.display = 'none', 2500);
    }}

    function statusHtml(name, item) {{
      const cls = item.running ? 'running' : 'stopped';
      const text = item.running ? 'RUNNING' : 'STOPPED';
      const since = item.started_at_text ? `<div style="margin-top:6px;color:#94a3b8;">since: ${{item.started_at_text}}</div>` : '';
      const code = item.returncode !== null ? `<div style="margin-top:6px;color:#94a3b8;">exit: ${{item.returncode}}</div>` : '';
      return `
        <div class="status-box">
          <div class="status-name">${{name}}</div>
          <span class="pill ${{cls}}">${{text}}</span>
          ${{since}}
          ${{code}}
        </div>`;
    }}

    async function fetchStatus() {{
      const res = await fetch('/api/status');
      const data = await res.json();

      const grid = document.getElementById('statusGrid');
      grid.innerHTML = '';
      const order = ['main', 'map', 'logger', 'match'];
      order.forEach(name => {{
        grid.insertAdjacentHTML('beforeend', statusHtml(name, data.processes[name]));
      }});

      const logbox = document.getElementById('logbox');
      logbox.textContent = data.logs.join('\\n');
      logbox.scrollTop = logbox.scrollHeight;
    }}

    async function act(action) {{
      const res = await fetch('/api/action', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ action }})
      }});
      const data = await res.json();
      showToast(data.message || action);
      if (action === 'restart_map') {{
        setTimeout(refreshMapFrame, 1500);
      }}
      await fetchStatus();
    }}

    fetchStatus();
    setInterval(fetchStatus, 1000);
  </script>
</body>
</html>
"""


class ManagedProcess:
    def __init__(self, name: str, command: str, workdir: Path, log_buffer: deque):
        self.name = name
        self.command = command
        self.workdir = workdir
        self.log_buffer = log_buffer
        self.proc = None
        self.reader_thread = None
        self.started_at = None
        self.returncode = None
        self.lock = threading.Lock()

    def _log(self, message: str):
        ts = time.strftime("%H:%M:%S")
        self.log_buffer.append(f"[{ts}] [{self.name}] {message}")

    def start(self):
        with self.lock:
            if self.is_running():
                self._log("already running")
                return False

            self._log(f"starting: {self.command}")
            self.proc = subprocess.Popen(
                ["/bin/bash", "-lc", self.command],
                cwd=str(self.workdir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                preexec_fn=os.setsid,
            )
            self.started_at = time.time()
            self.returncode = None
            self.reader_thread = threading.Thread(target=self._read_output, daemon=True)
            self.reader_thread.start()
            return True

    def _read_output(self):
        try:
            if self.proc is None or self.proc.stdout is None:
                return
            for line in self.proc.stdout:
                line = line.rstrip()
                if line:
                    self._log(line)
        except Exception as e:
            self._log(f"reader error: {e}")
        finally:
            if self.proc is not None:
                rc = self.proc.poll()
                self.returncode = rc
                self._log(f"stopped with code {rc}")

    def stop(self):
        with self.lock:
            if not self.is_running():
                return False
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
                self._log("sent SIGTERM")
            except Exception as e:
                self._log(f"SIGTERM error: {e}")
            deadline = time.time() + 4.0
            while time.time() < deadline:
                if not self.is_running():
                    break
                time.sleep(0.1)
            if self.is_running():
                try:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                    self._log("sent SIGKILL")
                except Exception as e:
                    self._log(f"SIGKILL error: {e}")
            return True

    def is_running(self):
        return self.proc is not None and self.proc.poll() is None

    def info(self):
        started_text = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.started_at)) if self.started_at else None
        return {
            "running": self.is_running(),
            "started_at_text": started_text,
            "returncode": None if self.is_running() else self.returncode,
        }


class ProcessController:
    def __init__(self):
        self.base_dir = Path(__file__).resolve().parent
        self.logs = deque(maxlen=800)
        self.lock = threading.Lock()
        self.processes = {
            "main": ManagedProcess("main", self._main_cmd(), self.base_dir, self.logs),
            "map": ManagedProcess("map", self._map_cmd(), self.base_dir, self.logs),
            "logger": ManagedProcess("logger", self._logger_cmd(), self.base_dir, self.logs),
            "match": ManagedProcess("match", self._match_cmd(), self.base_dir, self.logs),
        }

    def _env_prefix(self) -> str:
        parts = ["source /opt/ros/humble/setup.bash"]
        ws_setup = self.base_dir / "install" / "setup.bash"
        if ws_setup.exists():
            parts.append(f"source '{ws_setup}'")
        return " && ".join(parts)

    def _main_cmd(self) -> str:
        return f"{self._env_prefix()} && cd '{self.base_dir}' && python3 main.py"

    def _logger_cmd(self) -> str:
        return (
            f"{self._env_prefix()} && cd '{self.base_dir}' && "
            "python3 path_logger.py --ros-args "
            "-p front_topic:=/gps/front/fix -p rear_topic:=/gps/rear/fix"
        )

    def _match_cmd(self) -> str:
        return (
            f"{self._env_prefix()} && cd '{self.base_dir}' && "
            "python3 route_matcher.py --ros-args "
            "-p front_topic:=/gps/front/fix -p rear_topic:=/gps/rear/fix"
        )

    def _map_cmd(self) -> str:
        py = r'''from sensor_msgs.msg import NavSatStatus
ns = {'__name__':'__main__', 'NavSatStatus': NavSatStatus}
code = open('gps_map_node.py', 'r', encoding='utf-8').read()
exec(compile(code, 'gps_map_node.py', 'exec'), ns, ns)
'''
        quoted = py.replace("'", "'\"'\"'")
        return (
            f"{self._env_prefix()} && cd '{self.base_dir}' && "
            "python3 -c '" + quoted + "' --ros-args "
            "-p topic_name:=/gps/front/fix -p host:=0.0.0.0 -p port:=" + str(MAP_PORT) + " -p open_browser:=False"
        )

    def log(self, message: str):
        ts = time.strftime("%H:%M:%S")
        self.logs.append(f"[{ts}] [panel] {message}")

    def start_core(self):
        self.processes["main"].start()
        time.sleep(0.8)
        self.processes["map"].start()
        return "Ensured main + map are running"

    def restart_map(self):
        self.processes["map"].stop()
        time.sleep(0.6)
        self.processes["map"].start()
        return "Map restarted"

    def start_logger(self):
        self.processes["match"].stop()
        time.sleep(0.2)
        self.processes["logger"].start()
        return "Started path logger"

    def stop_logger(self):
        self.processes["logger"].stop()
        return "Stopped path logger"

    def start_match(self):
        self.processes["logger"].stop()
        time.sleep(0.2)
        self.processes["match"].start()
        return "Started match"

    def stop_match(self):
        self.processes["match"].stop()
        return "Stopped match"

    def stop_all_modes(self):
        self.processes["logger"].stop()
        self.processes["match"].stop()
        return "Stopped logger + match"

    def stop_all(self):
        for name in ["match", "logger", "map", "main"]:
            self.processes[name].stop()
        return "Stopped all processes"

    def action(self, name: str) -> str:
        actions = {
            "start_core": self.start_core,
            "restart_map": self.restart_map,
            "start_logger": self.start_logger,
            "stop_logger": self.stop_logger,
            "start_match": self.start_match,
            "stop_match": self.stop_match,
            "stop_all_modes": self.stop_all_modes,
            "stop_all": self.stop_all,
        }
        fn = actions.get(name)
        if fn is None:
            return f"Invalid action: {name}"
        self.log(f"action: {name}")
        try:
            return fn()
        except Exception as e:
            self.log(f"action error: {e}")
            return f"Error: {e}"

    def snapshot(self):
        return {
            "processes": {name: proc.info() for name, proc in self.processes.items()},
            "logs": list(self.logs),
        }


CONTROLLER = ProcessController()


class RequestHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload, status=HTTPStatus.OK):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, html, status=HTTPStatus.OK):
        data = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self._send_html(HTML_PAGE)
            return
        if path == "/api/status":
            self._send_json(CONTROLLER.snapshot())
            return
        self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/action":
            self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            action = data.get("action", "")
        except Exception:
            self._send_json({"error": "bad request"}, status=HTTPStatus.BAD_REQUEST)
            return

        message = CONTROLLER.action(action)
        self._send_json({"ok": True, "message": message})

    def log_message(self, format, *args):
        return


def main():
    CONTROLLER.log("starting core processes")
    CONTROLLER.start_core()

    server = ThreadingHTTPServer((PANEL_HOST, PANEL_PORT), RequestHandler)
    CONTROLLER.log(f"web panel running at http://{PANEL_HOST}:{PANEL_PORT}")
    try:
        print(f"GPS Web Control Panel: http://127.0.0.1:{PANEL_PORT}")
        print("Open from your laptop browser: http://<IP_NUC>:8080")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        CONTROLLER.stop_all()


if __name__ == "__main__":
    main()
