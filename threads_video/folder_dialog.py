import sys
import tkinter as tk
from tkinter import filedialog


def main() -> None:
    title, directory = sys.argv[1:3]
    window = tk.Tk()
    try:
        window.withdraw()
        window.attributes("-topmost", True)
        selected = filedialog.askdirectory(parent=window, title=title, initialdir=directory, mustexist=True)
        sys.stdout.buffer.write(selected.encode("utf-8"))
    finally:
        window.destroy()


if __name__ == "__main__":
    main()
