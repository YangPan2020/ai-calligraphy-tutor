"""Tk region selection that leaves the main event loop running."""
import tkinter as tk
from tkinter import ttk

import cv2
from PIL import Image, ImageTk


def pick_roi(parent, image, title, on_finished):
    height, width = image.shape[:2]
    scale = min(1, 900 / width, 640 / height,
                (parent.winfo_screenwidth() - 80) / width,
                (parent.winfo_screenheight() - 170) / height)
    view_width, view_height = max(1, round(width * scale)), max(1, round(height * scale))
    preview = cv2.resize(image, (view_width, view_height), interpolation=cv2.INTER_AREA)
    window = tk.Toplevel(parent)
    window.title(title)
    window.transient(parent)
    photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(preview, cv2.COLOR_BGR2RGB)), master=window)
    canvas = tk.Canvas(window, width=view_width, height=view_height, highlightthickness=0, cursor='crosshair')
    canvas.pack()
    canvas.create_image(0, 0, image=photo, anchor='nw')
    canvas.photo = photo
    rectangle = canvas.create_rectangle(0, 0, 0, 0, outline='#2962ff', width=2)
    start = end = None
    instructions = '拖动框选。Enter 确认，Esc 取消。'

    def coordinates(event):
        return min(max(event.x, 0), view_width), min(max(event.y, 0), view_height)

    def press(event):
        nonlocal start, end
        hint.configure(text=instructions, foreground='')
        start = end = coordinates(event)
        canvas.coords(rectangle, *start, *end)
        confirm_button.configure(state='disabled')

    def move(event):
        nonlocal end
        if start is None:
            return
        end = coordinates(event)
        canvas.coords(rectangle, *start, *end)
        confirm_button.configure(state='normal' if start[0] != end[0] and start[1] != end[1] else 'disabled')

    def finish(bounds=None):
        # A rejected crop can be redrawn on the same frozen frame.
        problem = on_finished(bounds)
        if problem:
            hint.configure(text=problem, foreground='#9c4234')
            canvas.focus_set()
        elif window.winfo_exists():
            window.destroy()

    def confirm(event=None):
        if start is None or start[0] == end[0] or start[1] == end[1]:
            return
        x0, x1 = sorted(round(px * width / view_width) for px in (start[0], end[0]))
        y0, y1 = sorted(round(py * height / view_height) for py in (start[1], end[1]))
        finish((x0, y0, x1 - x0, y1 - y0))

    buttons = ttk.Frame(window, padding=8)
    buttons.pack(fill='x')
    hint = ttk.Label(buttons, text=instructions, wraplength=max(205, view_width - 245))
    hint.pack(side='left')
    ttk.Button(buttons, text='取消', command=finish).pack(side='right')
    confirm_button = ttk.Button(buttons, text='确认', command=confirm, state='disabled')
    confirm_button.pack(side='right', padx=6)
    canvas.bind('<ButtonPress-1>', press)
    canvas.bind('<B1-Motion>', move)
    canvas.bind('<ButtonRelease-1>', move)
    window.bind('<Return>', confirm)
    window.bind('<Escape>', lambda _: finish())
    window.protocol('WM_DELETE_WINDOW', finish)
    def focus_picker():
        if window.winfo_exists():
            window.grab_set()
            canvas.focus_set()
    window.after_idle(focus_picker)
    return window
