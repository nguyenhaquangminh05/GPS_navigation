#!/usr/bin/env python3
import glob
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import ttk, messagebox, scrolledtext
except Exception as e:
    print("Tkinter is required to run this GUI.")
    raise


class ManagedProcess:
    def __init__(self, name, cmd_builder, cwd, log_queue):
        self.name = name
        self.cmd_builder = cmd_builder
        self.cwd = cwd
        self.log_queue = log_queue
        self.proc = None
        self.reader_thread = None
        self.lock = threading.Lock()

    def is_running(self):
        with self.lock:
            return self.proc is not None and self.proc.poll() is None

    def start(self):
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                self.log_queue.put((self.name, f"[INFO] {self.name} is already running\n"))
                return False

            cmd = self.cmd_builder()
            self.log_queue.put((self.name, f"[START] {' '.join(cmd)}\n"))
            self.proc = subprocess.Popen(
                cmd,
                cwd=self.cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            self.reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
            self.reader_thread.start()
            return True

    def _reader_loop(self):
        proc = self.proc
        if proc is None or proc.stdout is None:
            return

        try:
            for line in proc.stdout:
                self.log_queue.put((self.name, line))
        except Exception as e:
            self.log_queue.put((self.name, f"[ERROR] log reader failed: {e}\n"))

        rc = proc.poll()
        self.log_queue.put((self.name, f"[EXIT] {self.name} exited with code {rc}\n"))

    def stop(self, sigint_timeout=3.0, sigterm_timeout=2.0):
        with self.lock:
            proc = self.proc
            if proc is None or proc.poll() is not None:
                self.proc = None
                return False

        self.log_queue.put((self.name, f"[STOP] stopping {self.name}\n"))

        try:
            os.killpg(proc.pid, signal.SIGINT)
        except Exception:
            pass

        deadline = time.time() + sigint_timeout
        while time.time() < deadline:
            if proc.poll() is not None:
                with self.lock:
                    self.proc = None
                return True
            time.sleep(0.1)

        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except Exception:
            pass

        deadline = time.time() + sigterm_timeout
        while time.time() < deadline:
            if proc.poll() is not None:
                with self.lock:
                    self.proc = None
                return True
            time.sleep(0.1)

        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass

        with self.lock:
            self.proc = None
        return True


def build_map_wrapper(script_path: Path) -> str:
    return (
        "import runpy; "
        "from sensor_msgs.msg import NavSatStatus; "
        f"runpy.run_path({script_path.as_posix()!r}, init_globals={{'NavSatStatus': NavSatStatus}}, run_name='__main__')"
    )


class GpsControlPanel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("GPS Teach/Match Control Panel")
        self.geometry("1100x760")
        self.minsize(980, 680)

        self.base_dir = Path(__file__).resolve().parent
        self.log_queue = queue.Queue()

        self.python_var = tk.StringVar(value=sys.executable)
        self.log_dir_var = tk.StringVar(value=str(Path.home() / "log"))
        self.cmd_topic_var = tk.StringVar(value="/cmd_vel")
        self.map_host_var = tk.StringVar(value="0.0.0.0")
        self.map_port_var = tk.StringVar(value="8000")
        self.auto_open_map_var = tk.BooleanVar(value=True)

        self.status_vars = {
            "main": tk.StringVar(value="STOPPED"),
            "map": tk.StringVar(value="STOPPED"),
            "logger": tk.StringVar(value="STOPPED"),
            "match": tk.StringVar(value="STOPPED"),
        }

        self._build_ui()
        self._build_processes()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.after(200, self.auto_start_base_services)
        self.after(200, self.process_log_queue)
        self.after(500, self.refresh_status_loop)

    def _build_ui(self):
        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)

        cfg = ttk.LabelFrame(root, text="Configuration")
        cfg.pack(fill="x", pady=(0, 10))

        for i in range(4):
            cfg.columnconfigure(i, weight=1)

        ttk.Label(cfg, text="Python").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(cfg, textvariable=self.python_var).grid(row=0, column=1, sticky="ew", padx=8, pady=6)

        ttk.Label(cfg, text="Log dir").grid(row=0, column=2, sticky="w", padx=8, pady=6)
        ttk.Entry(cfg, textvariable=self.log_dir_var).grid(row=0, column=3, sticky="ew", padx=8, pady=6)

        ttk.Label(cfg, text="Cmd topic").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(cfg, textvariable=self.cmd_topic_var).grid(row=1, column=1, sticky="ew", padx=8, pady=6)

        ttk.Label(cfg, text="Map host").grid(row=1, column=2, sticky="w", padx=8, pady=6)
        ttk.Entry(cfg, textvariable=self.map_host_var).grid(row=1, column=3, sticky="ew", padx=8, pady=6)

        ttk.Label(cfg, text="Map port").grid(row=2, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(cfg, textvariable=self.map_port_var).grid(row=2, column=1, sticky="ew", padx=8, pady=6)

        ttk.Checkbutton(cfg, text="Auto-open map in browser", variable=self.auto_open_map_var).grid(
            row=2, column=2, columnspan=2, sticky="w", padx=8, pady=6
        )

        status_box = ttk.LabelFrame(root, text="Status")
        status_box.pack(fill="x", pady=(0, 10))
        for i in range(4):
            status_box.columnconfigure(i, weight=1)

        self.status_labels = {}
        labels = [("main", "main.py"), ("map", "gps_map_node.py"), ("logger", "path_logger.py"), ("match", "route_matcher.py")]
        for idx, (key, title) in enumerate(labels):
            frame = ttk.Frame(status_box, padding=8)
            frame.grid(row=0, column=idx, sticky="nsew")
            ttk.Label(frame, text=title, font=("Arial", 10, "bold")).pack(anchor="w")
            lab = tk.Label(frame, textvariable=self.status_vars[key], width=14, relief="groove")
            lab.pack(anchor="w", pady=(6, 0), ipady=4)
            self.status_labels[key] = lab

        btns = ttk.LabelFrame(root, text="Controls")
        btns.pack(fill="x", pady=(0, 10))
        for i in range(4):
            btns.columnconfigure(i, weight=1)

        ttk.Button(btns, text="Restart main + map", command=self.restart_base_services).grid(
            row=0, column=0, sticky="ew", padx=8, pady=8
        )
        ttk.Button(btns, text="Open map", command=self.open_map).grid(row=0, column=1, sticky="ew", padx=8, pady=8)
        ttk.Button(btns, text="Start Logger", command=self.start_logger).grid(row=0, column=2, sticky="ew", padx=8, pady=8)
        ttk.Button(btns, text="Stop Logger", command=self.stop_logger).grid(row=0, column=3, sticky="ew", padx=8, pady=8)

        ttk.Button(btns, text="Start Match", command=self.start_match).grid(row=1, column=0, sticky="ew", padx=8, pady=8)
        ttk.Button(btns, text="Stop Match", command=self.stop_match).grid(row=1, column=1, sticky="ew", padx=8, pady=8)
        ttk.Button(btns, text="Stop All", command=self.stop_all).grid(row=1, column=2, sticky="ew", padx=8, pady=8)
        ttk.Button(btns, text="Exit", command=self.on_close).grid(row=1, column=3, sticky="ew", padx=8, pady=8)

        note = ttk.LabelFrame(root, text="Notes")
        note.pack(fill="x", pady=(0, 10))
        ttk.Label(
            note,
            text=(
                "When opening UI: main + map start automatically.\n"
                "Only run one mode at a time: logger or match. Turning one on turns the other off."
            ),
            justify="left",
        ).pack(anchor="w", padx=10, pady=8)

        logs = ttk.LabelFrame(root, text="Log")
        logs.pack(fill="both", expand=True)
        self.log_text = scrolledtext.ScrolledText(logs, wrap="word", font=("Consolas", 10))
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)
        self.log_text.insert("end", f"Base dir: {self.base_dir}\n")
        self.log_text.insert("end", "GUI loaded, main + map will auto-start...\n")
        self.log_text.see("end")

    def _build_processes(self):
        self.required_files = {
            "main.py": self.base_dir / "main.py",
            "gps_map_node.py": self.base_dir / "gps_map_node.py",
            "path_logger.py": self.base_dir / "path_logger.py",
            "route_matcher.py": self.base_dir / "route_matcher.py",
        }

        def main_cmd():
            return [self.python_var.get().strip(), str(self.required_files["main.py"])]

        def map_cmd():
            wrapper = build_map_wrapper(self.required_files["gps_map_node.py"])
            return [
                self.python_var.get().strip(),
                "-c",
                wrapper,
                "--ros-args",
                "-p", "topic_name:=/gps/front/fix",
                "-p", f"host:={self.map_host_var.get().strip()}",
                "-p", f"port:={self.map_port_var.get().strip()}",
                "-p", "open_browser:=false",
            ]

        def logger_cmd():
            log_dir = Path(self.log_dir_var.get().strip()).expanduser()
            log_dir.mkdir(parents=True, exist_ok=True)
            return [
                self.python_var.get().strip(),
                str(self.required_files["path_logger.py"]),
                "--ros-args",
                "-p", "front_topic:=/gps/front/fix",
                "-p", "rear_topic:=/gps/rear/fix",
                "-p", f"log_dir:={str(log_dir)}",
            ]

        def match_cmd():
            log_dir = Path(self.log_dir_var.get().strip()).expanduser()
            return [
                self.python_var.get().strip(),
                str(self.required_files["route_matcher.py"]),
                "--ros-args",
                "-p", "front_topic:=/gps/front/fix",
                "-p", "rear_topic:=/gps/rear/fix",
                "-p", f"log_dir:={str(log_dir)}",
                "-p", f"cmd_topic:={self.cmd_topic_var.get().strip()}",
            ]

        self.main_proc = ManagedProcess("main", main_cmd, self.base_dir, self.log_queue)
        self.map_proc = ManagedProcess("map", map_cmd, self.base_dir, self.log_queue)
        self.logger_proc = ManagedProcess("logger", logger_cmd, self.base_dir, self.log_queue)
        self.match_proc = ManagedProcess("match", match_cmd, self.base_dir, self.log_queue)

    def append_log(self, text):
        self.log_text.insert("end", text)
        self.log_text.see("end")

    def process_log_queue(self):
        try:
            while True:
                name, text = self.log_queue.get_nowait()
                timestamp = time.strftime("%H:%M:%S")
                if text.endswith("\n"):
                    self.append_log(f"[{timestamp}][{name}] {text}")
                else:
                    self.append_log(f"[{timestamp}][{name}] {text}\n")
        except queue.Empty:
            pass
        self.after(150, self.process_log_queue)

    def validate_required_files(self):
        missing = [name for name, path in self.required_files.items() if not path.exists()]
        if missing:
            messagebox.showerror(
                "Missing files",
                "The following files were not found next to the GUI:\n- " + "\n- ".join(missing)
            )
            return False
        return True

    def auto_start_base_services(self):
        if not self.validate_required_files():
            return
        self.start_base_services()

    def start_base_services(self):
        if not self.main_proc.is_running():
            self.main_proc.start()
            time.sleep(0.6)
        if not self.map_proc.is_running():
            self.map_proc.start()
            if self.auto_open_map_var.get():
                self.after(1200, self.open_map)

    def restart_base_services(self):
        self.stop_match()
        self.stop_logger()
        self.map_proc.stop()
        self.main_proc.stop()
        time.sleep(0.5)
        self.start_base_services()

    def get_latest_route_files(self):
        log_dir = Path(self.log_dir_var.get().strip()).expanduser()
        return glob.glob(str(log_dir / "teach_path_*.csv"))

    def start_logger(self):
        self.start_base_services()
        if self.match_proc.is_running():
            self.stop_match()
        if self.logger_proc.is_running():
            messagebox.showinfo("Info", "Path logger is already running.")
            return
        self.logger_proc.start()

    def stop_logger(self):
        self.logger_proc.stop()

    def start_match(self):
        self.start_base_services()
        if self.logger_proc.is_running():
            self.stop_logger()

        route_files = self.get_latest_route_files()
        if not route_files:
            messagebox.showwarning(
                "No path found",
                "No teach_path_*.csv found in log_dir.\nPlease run path logger before starting match."
            )
            return

        if self.match_proc.is_running():
            messagebox.showinfo("Info", "Match mode is already running.")
            return
        self.match_proc.start()

    def stop_match(self):
        self.match_proc.stop()

    def stop_all(self):
        self.stop_match()
        self.stop_logger()
        self.map_proc.stop()
        self.main_proc.stop()

    def open_map(self):
        host = self.map_host_var.get().strip() or "127.0.0.1"
        port = self.map_port_var.get().strip() or "8000"
        url = f"http://{host}:{port}"
        try:
            webbrowser.open(url)
            self.append_log(f"[INFO] Opened map: {url}\n")
        except Exception as e:
            messagebox.showerror("Map Open Error", str(e))

    def refresh_status_loop(self):
        state_map = {
            "RUNNING": ("#ddffdd", "#0a7f2e"),
            "STOPPED": ("#f2f2f2", "#444444"),
        }

        states = {
            "main": "RUNNING" if self.main_proc.is_running() else "STOPPED",
            "map": "RUNNING" if self.map_proc.is_running() else "STOPPED",
            "logger": "RUNNING" if self.logger_proc.is_running() else "STOPPED",
            "match": "RUNNING" if self.match_proc.is_running() else "STOPPED",
        }

        for key, state in states.items():
            self.status_vars[key].set(state)
            bg, fg = state_map[state]
            self.status_labels[key].configure(bg=bg, fg=fg)

        self.after(500, self.refresh_status_loop)

    def on_close(self):
        try:
            self.stop_all()
        finally:
            self.destroy()


def main():
    app = GpsControlPanel()
    app.mainloop()


if __name__ == "__main__":
    main()
