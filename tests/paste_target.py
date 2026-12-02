"""A throwaway text window for end-to-end tests: grabs focus, then saves what lands in it.

python tests/paste_target.py OUT.txt SECONDS
"""

import ctypes
import sys
import tkinter as tk
from pathlib import Path

out = Path(sys.argv[1])
seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 20

ctypes.windll.shcore.SetProcessDpiAwareness(2)
root = tk.Tk()
root.title("OpenFlow paste target")
root.geometry("700x300+80+80")
text = tk.Text(root, font=("Segoe UI", 11), wrap="word")
text.pack(fill="both", expand=True)


def grab_focus() -> None:
    user32 = ctypes.windll.user32
    hwnd = user32.GetParent(root.winfo_id())
    # Windows only lets the app that got the last input take focus; tap an unassigned key
    # (an Alt tap would put the window in menu mode and eat the next keystroke).
    user32.keybd_event(0xE8, 0, 0, 0)
    user32.keybd_event(0xE8, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    text.focus_force()


def save() -> None:
    out.write_text(text.get("1.0", "end-1c"), encoding="utf-8")
    root.after(200, root.destroy)


root.after(300, grab_focus)
root.after(int(seconds * 1000), save)
root.mainloop()
