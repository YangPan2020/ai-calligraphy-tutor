"""Browse positional reference glyphs while keeping unchecked crops out of scoring."""
import csv
import json
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
import numpy as np

from .comparison import ink_mask
from PIL import Image, ImageTk

from .engine import read_image
from .profiles import get_profile


DEFAULT_REFERENCE_INTERVAL = 45
REFERENCE_INTERVALS = (30, 45, 60, 80, 100, 120)


class ReferenceTimer:
    def __init__(self):
        self.reset(0, 0)

    def reset(self, seconds, now):
        self.deadline = now + seconds

    def update(self, now):
        return max(0.0, self.deadline - now)


def select_entries(entries, query):
    query = query.strip().lstrip('#').strip()
    if not query:
        return entries
    if query.isdecimal():
        return [entry for entry in entries if entry['number'] == int(query)]
    return [entry for entry in entries if query in (entry.get('character'), entry.get('transcription_variant'),
                                                    entry.get('shuge_reading'))]


def center_original(original, scoring, *, character=None):
    """Center the ink in previews without rewriting the stored source crop."""
    try:
        _, (x,y,w,h) = ink_mask(scoring,include_bbox=True,character=character)
    except ValueError:
        return original
    height,width = original.shape[:2]
    if scoring.shape[:2] == (height+24,width+24):
        x,y = x-12,y-12
    elif scoring.shape[:2] == (2*(height+12),2*(width+12)):
        x,y,w,h = x/2-6,y/2-6,w/2,h/2
    elif scoring.shape[:2] != original.shape[:2]:
        return original
    if x < 0 or y < 0 or x+w > width or y+h > height:
        return original
    if (width == height and scoring.shape[:2] == original.shape[:2]
            and abs(2*x+w-width) <= 3 and abs(2*y+h-height) <= 3):
        return original
    # Balance the visible paper margins using only pixels in the source crop.
    # A synthetic solid frame makes tightly cropped manuscript pages look clipped.
    x0,y0 = int(np.floor(x)),int(np.floor(y))
    x1,y1 = int(np.ceil(x+w)),int(np.ceil(y+h))
    margin = max(4,round(max(w,h)*.10))
    mx = min(x0,width-x1,margin)
    my = min(y0,height-y1,margin)
    return original[y0-my:y1+my,x0-mx:x1+mx].copy()



def load_glyph(library, entry):
    ref_id = entry.get('ref_id')
    if not ref_id:
        raise ValueError('这个字位仍待校对，不能用于评分。')
    reference, source = library.load(ref_id)
    original = (read_position_preview(library, entry) if entry.get('native_source_preview')
                else read_image(library.root / (ref_id + '-original.png')))
    return reference, original, source


def browse_all_positions(work):
    """The ink edition keeps the full text in the practice sequence."""
    return get_profile(work).get('browse_all_positions', False)


def read_position_preview(library, entry):
    root = library.root.resolve()
    path = (root / entry['preview']).resolve()
    if not path.is_relative_to(root):
        raise ValueError('原图局部路径不在字库内。')
    return read_image(path)


def load_position(library, entry):
    if entry.get('ref_id'):
        return load_glyph(library, entry)
    return None, read_position_preview(library, entry), entry.get('edition', entry['work'])


def numbered_index(root, work):
    profile = get_profile(work)['id']
    if profile == 'yan_qinli':
        return root / 'numbered-glyphs.json'
    return root / 'numbered' / (profile + '.json')


def read_numbered_entries(library, work='颜勤礼碑'):
    path = numbered_index(library.root, work)
    if not path.is_file():
        raise ValueError(f'《{work}》编号字库尚未安装。请参阅 references/README.md。')
    entries = json.loads(path.read_text(encoding='utf-8'))
    audit = library.root / 'source-yan-qinli-dpm' / 'shuge-audit.csv'
    entries = [entry for entry in entries if entry['work'] == work]
    if not entries:
        raise ValueError(f'《{work}》字库没有可浏览的字位。')
    if work == '颜勤礼碑' and audit.is_file():
        with audit.open(encoding='utf-8-sig', newline='') as stream:
            readings = {int(row['number']): row['shuge'] for row in csv.DictReader(stream)}
        for entry in entries:
            entry['shuge_reading'] = readings.get(entry['number'], '')

    return entries


def reference_page_label(entry):
    return entry.get('page_label') or f"册页 {entry['page']}"


def open_numbered_picker(parent, library, on_choose, *, entries=None, work='颜勤礼碑'):
    if entries is None:
        try:
            entries = read_numbered_entries(library, work)
        except (OSError, ValueError) as error:
            messagebox.showerror('选拓本字', str(error), parent=parent)
            return

    window = tk.Toplevel(parent)
    window.title(f'《{work}》原帖选字')
    window.transient(parent)
    window.geometry('670x525')
    search = tk.StringVar()
    bar = ttk.Frame(window, padding=8)
    bar.pack(fill='x')
    ttk.Label(bar, text='编号或汉字').pack(side='left')
    field = ttk.Entry(bar, textvariable=search, width=16)
    field.pack(side='left', padx=8)
    complete_sequence = browse_all_positions(work)
    reviewed = tk.BooleanVar(value=not complete_sequence)
    ttk.Checkbutton(bar, text='只看可评分', variable=reviewed).pack(side='left')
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
    note = ttk.Label(body, anchor='center', wraplength=310)
    note.pack(fill='x')
    if entries and entries[0].get('attribution'):
        ttk.Label(body, text=entries[0]['attribution'], anchor='center',
                  justify='center', wraplength=310).pack(fill='x', pady=(4, 0))
    visible = []
    selected = None

    def preview(event=None):
        nonlocal selected
        rows = box.curselection()
        selected = visible[rows[0]] if rows else None
        use.configure(state='disabled', text='选作临摹目标')
        image.configure(image='', text='选择一个字位')
        image.photo = None
        note.configure(text='')
        if selected is None:
            return
        try:
            scoring, data, _ = load_position(library, selected)
            if scoring is not None and not selected.get('native_source_preview'):
                data = center_original(data,scoring,character=selected.get("character"))
            display = Image.fromarray(cv2.cvtColor(data, cv2.COLOR_BGR2RGB))
            display.thumbnail((290, 350))
            image.photo = ImageTk.PhotoImage(display, master=window)
            image.configure(image=image.photo, text='')
        except (OSError, ValueError, cv2.error) as error:
            note.configure(text=str(error))
            return
        if selected['ref_id']:
            use.configure(state='normal')
            caption = f"{reference_page_label(selected)} · {selected['position']}"
            if selected.get('review') == 'fragment_visual':
                caption += ' · 残拓单字，按字形校读'
            note.configure(text=caption)
        else:
            status = selected.get('review')
            message = {
                'unconfirmed_reading':'字形释读待确认，仅供查看。',
                'damaged_or_blank':'拓片残泐或留白，仅供查看。',
                'source_damaged':'原件残损或遮挡，仅供查看。',
                'no_standalone_glyph':'这个位置没有可单独临写的字样。',
                'fragment_unconfirmed':'残拓字形未确认，仅供查看。',
                'text_checked_crop_unusable':'已对读释文，当前裁图还不能用于评分。',
            }.get(status,'字形与释文仍待对读。')
            proposed = selected.get('shuge_reading')
            if proposed:
                message += f" 书格对齐候选「{proposed}」。"
            reason = selected.get('review_note')
            if reason:
                message += f' {reason.rstrip("。")}。'
            if complete_sequence:
                use.configure(state='normal', text='用原图临写（不计分）')
            note.configure(text='原图局部 · ' + message)

    def refresh(*_):
        query = search.get()
        rows = select_entries(entries, query)
        if reviewed.get() and not query.strip().lstrip('#').strip().isdecimal():
            rows = [entry for entry in rows if entry['ref_id']]
        visible[:] = rows
        box.delete(0,'end')
        for entry in rows:
            character = entry['character'] or ('残损/空位' if entry.get('review') == 'damaged_or_blank' else '待核')
            tag = ' · 不计分' if complete_sequence and not entry['ref_id'] else ''
            box.insert('end', f"#{entry['number']:04d}  {character}  {reference_page_label(entry)}  {entry['position']}{tag}")
        if rows:
            box.selection_set(0)
        preview()

    def choose(event=None):
        if selected is None or (not complete_sequence and not selected['ref_id']):
            return
        try:
            reference, original, source = load_position(library, selected)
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
