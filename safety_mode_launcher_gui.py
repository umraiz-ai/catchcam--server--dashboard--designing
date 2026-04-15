import queue
import subprocess
import threading
import tkinter as tk
import ctypes
from pathlib import Path
from tkinter import messagebox, ttk


PROJECT_DIR = Path(__file__).resolve().parent
SERVER_FILE = "server_dec_4_rcvd_I_sent.py"
MODES = ("ppe", "scaffold", "count_workers")

# Match server_dec_4_rcvd_I_sent.py: cv2.resizeWindow("RTSP Stream", 800, 600)
RTSP_EMBED_W = 800
RTSP_EMBED_H = 600

server_proc = None
log_queue = queue.Queue()
rtsp_hwnd = None

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000


def _append_log(line: str):
    log_box.config(state="normal")
    log_box.insert("end", line.rstrip() + "\n")
    log_box.see("end")
    log_box.config(state="disabled")


def _read_stream(stream):
    try:
        for line in iter(stream.readline, ""):
            if not line:
                break
            log_queue.put(line)
    finally:
        stream.close()


def _pump_logs():
    while True:
        try:
            line = log_queue.get_nowait()
        except queue.Empty:
            break
        if "[EVENT]" in line:
            _append_log(line)
    root.after(150, _pump_logs)


def _on_process_exit():
    global server_proc, rtsp_hwnd
    if server_proc is None:
        return
    code = server_proc.poll()
    if code is None:
        root.after(500, _on_process_exit)
        return
    server_proc = None
    status_var.set("Stopped")
    pid_var.set("-")
    rtsp_hwnd = None
    start_btn.config(state="normal")
    stop_btn.config(state="disabled")


def _stop_process_tree(proc):
    """Stop conda-run parent and spawned server process on Windows."""
    if proc is None or proc.poll() is not None:
        return
    pid = proc.pid
    try:
        # /T kills child processes; /F ensures cv2 window process exits too.
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        # Fallback if taskkill fails for any reason.
        try:
            proc.terminate()
        except Exception:
            pass


def _resize_docked_window(_event=None):
    """Keep embedded OpenCV client at the same size as the undocked window (800x600)."""
    if not rtsp_hwnd:
        return
    user32 = ctypes.windll.user32
    user32.MoveWindow(rtsp_hwnd, 0, 0, RTSP_EMBED_W, RTSP_EMBED_H, True)


def _dock_rtsp_window(remaining_tries=20):
    global rtsp_hwnd
    if server_proc is None or server_proc.poll() is not None:
        return
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, "RTSP Stream")
    if hwnd:
        rtsp_hwnd = hwnd
        user32.SetParent(hwnd, video_host.winfo_id())
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        style = style & ~(WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU)
        style = style | WS_CHILD | WS_VISIBLE
        user32.SetWindowLongW(hwnd, GWL_STYLE, style)
        root.update_idletasks()
        _resize_docked_window()
        return
    if remaining_tries > 0:
        root.after(400, lambda: _dock_rtsp_window(remaining_tries - 1))


def launch_server():
    global server_proc
    if server_proc and server_proc.poll() is None:
        messagebox.showinfo("Already running", "Server is already running.")
        return

    mode = mode_var.get().strip()
    if mode not in MODES:
        messagebox.showerror("Invalid mode", "Select one of: ppe, scaffold, count_workers")
        return

    command = [
        "conda",
        "run",
        "-n",
        "npu_cam",
        "python",
        "-u",
        SERVER_FILE,
        "--mode",
        mode,
    ]

    try:
        server_proc = subprocess.Popen(
            command,
            cwd=str(PROJECT_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError:
        messagebox.showerror(
            "Conda not found",
            "Could not find 'conda' in PATH. Open this GUI from an Anaconda/Miniconda shell, or add conda to PATH.",
        )
        return
    except Exception as exc:
        messagebox.showerror("Launch failed", str(exc))
        return

    status_var.set(f"Running ({mode})")
    pid_var.set(str(server_proc.pid))
    start_btn.config(state="disabled")
    stop_btn.config(state="normal")

    reader = threading.Thread(target=_read_stream, args=(server_proc.stdout,), daemon=True)
    reader.start()
    root.after(500, _on_process_exit)
    root.after(900, _dock_rtsp_window)


def stop_server():
    global server_proc
    if server_proc is None or server_proc.poll() is not None:
        return
    _stop_process_tree(server_proc)


def on_close():
    if server_proc and server_proc.poll() is None:
        if not messagebox.askyesno("Exit", "Server is running. Stop server and close dashboard?"):
            return
        _stop_process_tree(server_proc)
    root.destroy()


root = tk.Tk()
root.title("Safety Monitoring Dashboard")
root.geometry("1100x780")
root.configure(bg="#f3f6fb")
root.protocol("WM_DELETE_WINDOW", on_close)

style = ttk.Style()
style.theme_use("clam")
style.configure("Card.TFrame", background="#ffffff")
style.configure("Title.TLabel", background="#ffffff", foreground="#1f2937", font=("Segoe UI", 16, "bold"))
style.configure("Text.TLabel", background="#ffffff", foreground="#334155", font=("Segoe UI", 10))
style.configure("Status.TLabel", background="#ffffff", foreground="#0f172a", font=("Segoe UI", 10, "bold"))

outer = ttk.Frame(root, padding=16, style="Card.TFrame")
outer.pack(fill="both", expand=True, padx=18, pady=18)

ttk.Label(outer, text="Safety Mode Dashboard", style="Title.TLabel").pack(anchor="w")
ttk.Label(outer, text="Select mode and watch safety event logs (updates every 5 seconds).", style="Text.TLabel").pack(anchor="w", pady=(2, 12))

control_row = ttk.Frame(outer, style="Card.TFrame")
control_row.pack(fill="x", pady=(0, 12))

ttk.Label(control_row, text="Safety Mode", style="Text.TLabel").pack(side="left", padx=(0, 8))
mode_var = tk.StringVar(value="ppe")
mode_menu = ttk.Combobox(control_row, textvariable=mode_var, values=MODES, state="readonly", width=20)
mode_menu.pack(side="left")
mode_menu.current(0)

start_btn = ttk.Button(control_row, text="Start Server", command=launch_server)
start_btn.pack(side="left", padx=10)
stop_btn = ttk.Button(control_row, text="Stop Server", command=stop_server, state="disabled")
stop_btn.pack(side="left")

status_var = tk.StringVar(value="Stopped")
ttk.Label(control_row, text="Status:", style="Text.TLabel").pack(side="left", padx=(24, 5))
ttk.Label(control_row, textvariable=status_var, style="Status.TLabel").pack(side="left")
pid_var = tk.StringVar(value="-")
ttk.Label(control_row, text="PID:", style="Text.TLabel").pack(side="left", padx=(14, 5))
ttk.Label(control_row, textvariable=pid_var, style="Status.TLabel").pack(side="left")

video_frame = ttk.Frame(outer, style="Card.TFrame")
video_frame.pack(fill="x", expand=False, pady=(0, 10))
ttk.Label(video_frame, text="Live RTSP View", style="Text.TLabel").pack(anchor="w", pady=(0, 6))
video_host = tk.Frame(
    video_frame,
    bg="#0f172a",
    width=RTSP_EMBED_W + 2,
    height=RTSP_EMBED_H + 2,
    highlightthickness=1,
    highlightbackground="#334155",
)
video_host.pack(anchor="nw")
video_host.pack_propagate(False)

log_frame = ttk.Frame(outer, style="Card.TFrame")
log_frame.pack(fill="x", expand=False)
ttk.Label(log_frame, text="Safety Event Log", style="Text.TLabel").pack(anchor="w", pady=(0, 6))

log_box = tk.Text(
    log_frame,
    height=10,
    bg="#0f172a",
    fg="#e2e8f0",
    insertbackground="#e2e8f0",
    font=("Consolas", 10),
    relief="flat",
    padx=10,
    pady=10,
    state="disabled",
)
log_box.pack(side="left", fill="both", expand=True)

scroll = ttk.Scrollbar(log_frame, orient="vertical", command=log_box.yview)
scroll.pack(side="right", fill="y")
log_box.configure(yscrollcommand=scroll.set)

_pump_logs()
root.mainloop()
