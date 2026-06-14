"""
main.py — Entry point for the GNSS Signal Simulator Lab Tool.

Run:
    python main.py
"""

import os
import sys

# Ensure the project root is on the path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Create required directories before anything else
os.makedirs(os.path.join(PROJECT_ROOT, "data"), exist_ok=True)
os.makedirs(os.path.join(PROJECT_ROOT, "assets"), exist_ok=True)

import tkinter as tk
from app.gui.main_window import MainWindow


def main() -> None:
    """Initialise and launch the Tkinter application."""
    root = tk.Tk()
    root.title("GNSS Signal Simulator Lab")
    root.minsize(900, 640)

    # Centre window on screen
    root.update_idletasks()
    w, h = 1050, 720
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")

    app = MainWindow(root)
    app.pack(fill=tk.BOTH, expand=True)

    root.mainloop()


if __name__ == "__main__":
    main()