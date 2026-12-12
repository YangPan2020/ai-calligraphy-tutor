"""Browse positional reference glyphs while keeping unchecked crops out of scoring."""
import csv
import json
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
from PIL import Image, ImageTk

from engine import read_image


REFERENCE_INTERVALS = (45, 60, 80, 100, 120)


class ReferenceTimer:
    def __init__(self):
        self.reset(0, 0)

    def reset(self, seconds, now):
        self.remaining = float(seconds)
        self.last_tick = now

    def update(self, now, paused=False):
        elapsed = max(0, now - self.last_tick)
        self.last_tick = now
        if not paused:
            self.remaining = max(0, self.remaining-elapsed)
        return self.remaining


def select_entries(entries, query):
    query = query.strip().lstrip('#').strip()
    if not query:
        return entries
    if query.isdecimal():
        return [entry for entry in entries if entry['number'] == int(query)]
    return [entry for entry in entries if query in (entry.get('character'), entry.get('transcription_variant'),
                                                    entry.get('shuge_reading'))]


def load_glyph(library, entry):
    ref_id = entry.get('ref_id')
    if not ref_id:
        raise ValueError('这个字位仍待校对，不能用于评分。')
    reference, source = library.load(ref_id)
    original = read_image(library.root / (ref_id + '-original.png'))
    return reference, original, source


def read_numbered_entries(library):
    path = library.root / 'numbered-glyphs.json'
    if not path.is_file():
        raise ValueError('尚未初始化编号字库。项目 README 中有故宫本参考库的安装命令。')
    entries = json.loads(path.read_text(encoding='utf-8'))
    audit = library.root / 'source-yan-qinli-dpm' / 'shuge-audit.csv'
    if audit.is_file():
        with audit.open(encoding='utf-8-sig', newline='') as stream:
            readings = {int(row['number']): row['shuge'] for row in csv.DictReader(stream)}
        for entry in entries:
            entry['shuge_reading'] = readings.get(entry['number'], '')

    return entries


def open_numbered_picker(parent, library, on_choose, *, entries=None):
    if entries is None:
        try:
            entries = read_numbered_entries(library)
        except (OSError, ValueError) as error:
            messagebox.showerror('选拓本字', str(error), parent=parent)
            return

    window = tk.Toplevel(parent)
    window.title('故宫本《颜勤礼碑》选字')
    window.transient(parent)
    window.geometry('670x525')
    search = tk.StringVar()
    bar = ttk.Frame(window, padding=8)
    bar.pack(fill='x')
    ttk.Label(bar, text='编号或汉字').pack(side='left')
    field = ttk.Entry(bar, textvariable=search, width=16)
    field.pack(side='left', padx=8)
    reviewed = tk.BooleanVar(value=True)
    ttk.Checkbutton(bar, text='只看已校对', variable=reviewed).pack(side='left')
    body = ttk.Frame(window, padding=(8, 0, 8, 8))
    body.pack(fill='both', expand=True)
    listings = ttk.Frame(body)
    listings.pack(side='left', fill='y')
    box = tk.Listbox(listings, width=36, exportselection=False)
    scrollbar = ttk.Scrollbar(listings, command=box.yview)
    scrollbar.pack(side='right', fill='y')
    box.configure(yscrollcommand=scrollbar.set)
    box.pack(side='left', fill='y')
    image = ttk.Label(body, anchor='center', text='选择一个字位')
    image.pack(side='top', fill='both', expand=True)
    note = ttk.Label(body, anchor='center')
    note.pack(fill='x')
    visible = []
    selected = None

    def preview(event=None):
        nonlocal selected
        rows = box.curselection()
        selected = visible[rows[0]] if rows else None
        use.configure(state='disabled')
        image.configure(image='', text='选择一个字位')
        image.photo = None
        note.configure(text='')
        if selected is None:
            return
        try:
            path = (library.root / (selected['ref_id'] + '-original.png')
                    if selected['ref_id'] else library.root / selected['preview'])
            data = read_image(path)
            display = Image.fromarray(cv2.cvtColor(data, cv2.COLOR_BGR2RGB))
            display.thumbnail((290, 350))
            image.photo = ImageTk.PhotoImage(display, master=window)
            image.configure(image=image.photo, text='')
        except (OSError, ValueError, cv2.error) as error:
            note.configure(text=str(error))
            return
        if selected['ref_id']:
            use.configure(state='normal')
            caption = f"册页 {selected['page']} · {selected['position']}"
            if selected.get('review') == 'fragment_visual':
                caption += ' · 残拓单字，按字形校读'
            note.configure(text=caption)
        else:
            status = selected.get('review')
            message = {
                'damaged_or_blank':'拓片残泐或留白，仅供查看。',
                'fragment_unconfirmed':'残拓字形未确认，仅供查看。',
                'text_checked_crop_unusable':'已对读释文，当前裁图还不能用于评分。',
            }.get(status,'字形与释文仍待对读。')
            proposed = selected.get('shuge_reading')
            if proposed:
                message += f" 书格对齐候选「{proposed}」。"
            note.configure(text=message)

    def refresh(*_):
        query = search.get()
        rows = select_entries(entries, query)
        if reviewed.get() and not query.strip().lstrip('#').strip().isdecimal():
            rows = [entry for entry in rows if entry['ref_id']]
        visible[:] = rows
        box.delete(0,'end')
        for entry in rows:
            character = entry['character'] or ('残损/空位' if entry.get('review') == 'damaged_or_blank' else '待核')
            box.insert('end', f"#{entry['number']:04d}  {character}  册页 {entry['page']:02d}  {entry['position']}")
        if rows:
            box.selection_set(0)
        preview()

    def choose(event=None):
        if selected is None or not selected['ref_id']:
            return
        try:
            reference, original, source = load_glyph(library, selected)
        except (OSError, ValueError, cv2.error) as error:
            messagebox.showerror('原字加载失败', str(error), parent=window)
            return
        on_choose(selected, reference, original, source)
        window.destroy()

    use = ttk.Button(body, text='选作临摹目标', command=choose)
    use.pack(pady=8)
    box.bind('<<ListboxSelect>>', preview)
    box.bind('<Double-Button-1>', choose)
    window.bind('<Return>', choose)
    window.bind('<Escape>', lambda _: window.destroy())
    search.trace_add('write', refresh)
    reviewed.trace_add('write', refresh)
    refresh()
    window.after_idle(lambda: (window.grab_set(), field.focus_set()) if window.winfo_exists() else None)
    return window
