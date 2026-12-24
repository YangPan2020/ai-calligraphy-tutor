"""Tk styles and reusable image surfaces for the calligraphy desk."""
from .paths import PROJECT_ROOT
import sys
import tkinter as tk
from tkinter import font, ttk

import cv2
import numpy as np
from PIL import Image, ImageOps, ImageTk

DESK = "#eee7da"
PAPER = "#fffcf5"
MOUNT = "#f5efe3"
INK = "#262e27"
MUTED = "#5e6255"
LINE = "#d9ccb6"
JADE = "#42584c"
CINNABAR = "#9c4234"
BLUE = "#316ba2"
UI_FONT = "Noto Sans CJK SC" if sys.platform.startswith("linux") else "Microsoft YaHei UI"
ASSETS = PROJECT_ROOT / "assets"
LANDSCAPE = ASSETS / "ink-landscape.png"
BRUSH_ICON = ASSETS / "brush-icon.ico"
APP_ID = "YangPan2020.CalligraphyTutor"


def register_desktop_app():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_ID))


def apply_theme(root):
    if sys.platform == "win32" and BRUSH_ICON.is_file():
        try:
            root.iconbitmap(default=str(BRUSH_ICON))
            root.iconbitmap(str(BRUSH_ICON))
        except tk.TclError:
            pass
    if sys.platform.startswith("linux") and BRUSH_ICON.is_file():
        with Image.open(BRUSH_ICON) as icon:
            root.iconphoto(True, ImageTk.PhotoImage(icon, master=root))
    root.configure(background=DESK)
    root.option_add("*Font", f"{{{UI_FONT}}} 10")
    style = ttk.Style(root)
    style.theme_use("clam")
    normal = (UI_FONT, 10)
    style.configure(".", background=PAPER, foreground=INK, font=normal,
                    bordercolor=LINE, lightcolor=PAPER, darkcolor=PAPER,
                    focuscolor=JADE, troughcolor=MOUNT)
    style.configure("Desk.TFrame", background=DESK)
    style.configure("TLabel", background=PAPER, foreground=INK)
    style.configure("Muted.TLabel", foreground=MUTED, font=(UI_FONT, 9))
    style.configure("Status.TLabel", background=DESK, foreground=MUTED, font=(UI_FONT, 9))
    style.configure("Card.TLabelframe", background=PAPER, bordercolor=LINE,
                    lightcolor=LINE, darkcolor=LINE, borderwidth=1, relief="solid")
    style.configure("Card.TLabelframe.Label", background=PAPER, foreground=INK,
                    font=(UI_FONT, 10, "bold"))
    style.configure("Mount.TLabel", background=MOUNT, foreground=MUTED, padding=6)
    style.configure("TButton", padding=(7, 4), relief="flat", background=MOUNT)
    style.map("TButton", background=[("disabled", PAPER), ("pressed", "#ded0b9"),
                                    ("active", "#eadfcb")],
              foreground=[("disabled", "#797466")])
    for name, base, active in (("Primary", CINNABAR, "#803329"), ("Live", JADE, "#354b40")):
        variant = name + ".TButton"
        style.configure(variant, background=base, foreground="white", bordercolor=base,
                        lightcolor=base, darkcolor=base, focuscolor="white", font=(UI_FONT, 10, "bold"))
        style.map(variant, background=[("disabled", MOUNT), ("pressed", active), ("active", active)],
                  foreground=[("disabled", MUTED)])
    style.configure("TMenubutton", padding=(7, 4), relief="flat", background=MOUNT)
    style.map("TMenubutton", background=[("active", "#eadfcb")])
    style.configure("TEntry", fieldbackground=PAPER, padding=(5, 3), insertcolor=INK)
    style.configure("TCombobox", fieldbackground=PAPER, padding=(4, 3), arrowcolor=INK)
    style.map("TCombobox", fieldbackground=[("readonly", PAPER)],
              selectbackground=[("!focus", PAPER)], selectforeground=[("!focus", INK)])
    style.configure("TCheckbutton", indicatorcolor=PAPER)
    style.map("TCheckbutton", indicatorcolor=[("selected", JADE)], background=[("active", MOUNT)])
    style.configure("TPanedwindow", background=DESK)
    style.configure("Sash", sashthickness=10, gripcount=0)


def draw_brush_mark(canvas):
    """Draw an upright brush with a bronze collar and a tip touching ink."""
    # A tapered touch of ink beneath the bristles.
    canvas.create_polygon(
        22, 64, 32, 62, 47, 61, 58, 59, 66, 59, 59, 62, 47, 64, 30, 65,
        fill="#68695a", outline="", smooth=True, tags="brush-mark",
    )
    canvas.create_polygon(
        41, 14, 49, 14, 50, 42, 40, 42, fill="#594b39", outline="", tags="brush-mark",
    )
    canvas.create_polygon(
        42, 16, 45, 16, 45, 39, 41, 39, fill="#9b8260", outline="", tags="brush-mark",
    )
    canvas.create_rectangle(40, 11, 50, 15, fill=CINNABAR, outline="", tags="brush-mark")
    canvas.create_polygon(
        39, 39, 51, 39, 53, 45, 37, 45, fill="#84663f", outline="", tags="brush-mark",
    )
    canvas.create_line(39, 41, 51, 41, fill="#d3b682", tags="brush-mark")
    canvas.create_polygon(
        37, 44, 53, 44, 56, 50, 56, 54, 59, 56, 63, 56, 59, 61,
        53, 63, 47, 62, 40, 61, 34, 57, 34, 51,
        fill=INK, outline="", smooth=True, tags="brush-mark",
    )
    canvas.create_line(
        39, 48, 38, 53, 40, 57, 45, 59, fill="#586354", width=1,
        smooth=True, tags="brush-mark",
    )


def add_masthead(parent):
    canvas = tk.Canvas(parent, height=76, background=MOUNT, highlightthickness=0)
    canvas.pack(fill="x", padx=16, pady=(11, 8))
    try:
        with Image.open(LANDSCAPE) as image:
            artwork = image.convert("RGB")
    except OSError:
        artwork = None
    background = canvas.create_image(0, 0, anchor="nw")
    draw_brush_mark(canvas)
    title_font = "KaiTi" if "KaiTi" in font.families(parent) else UI_FONT
    canvas.create_text(80, 38, text="AI 书法导师", anchor="w", fill=INK,
                       font=(title_font, 25, "bold"))
    if artwork is not None:
        def render(event):
            if event.width > 1 and event.height > 1:
                crop = ImageOps.fit(artwork, (event.width, event.height),
                                    Image.Resampling.LANCZOS, centering=(0.7, 0.58))
                canvas.photo = ImageTk.PhotoImage(crop, master=canvas)
                canvas.itemconfigure(background, image=canvas.photo)

        canvas.bind("<Configure>", render)
    return canvas


def resize_practice(image, size):
    """Enlarge a practice photo without overshoot or sharpening paper grain."""
    if size == image.size:
        return image
    if size[0] <= image.width and size[1] <= image.height:
        return image.resize(size, Image.Resampling.LANCZOS)
    rgb = np.asarray(image.convert("RGB"))
    enlarged = cv2.resize(rgb, size, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(enlarged, cv2.COLOR_RGB2GRAY).astype(np.float32)
    scale = size[0] / image.width
    sigma = min(1.65, .55 * scale)
    detail = gray - cv2.GaussianBlur(gray, (0, 0), sigma)
    # Lift the contrast of transitions, with a dead zone for noise.
    # At high magnification the camera pixel grid itself becomes visible.
    # Taper the boost so that a small native crop doesn't acquire serrations.
    gain = min(.25, .55 / scale)
    amount = np.sign(detail) * np.clip((np.abs(detail) - 4) * gain, 0, 8)
    adjusted = enlarged.astype(np.int16) + np.rint(amount).astype(np.int16)[..., None]
    # Restrict each channel to the four actual source samples around the
    # interpolation point. This prevents a dark rim or a pale halo.
    x = np.floor((np.arange(size[0]) + .5) * image.width / size[0] - .5).astype(int)
    y = np.floor((np.arange(size[1]) + .5) * image.height / size[1] - .5).astype(int)
    padded = cv2.copyMakeBorder(rgb, 1, 1, 1, 1, cv2.BORDER_REPLICATE)
    kernel = np.ones((2, 2), np.uint8)
    idx = (y[:, None] + 2, x + 2)
    low = cv2.erode(padded, kernel)[idx]
    high = cv2.dilate(padded, kernel)[idx]
    return Image.fromarray(np.clip(adjusted, low, high).astype(np.uint8))


class ImageView(ttk.Label):
    """Scale the displayed image to its pane while keeping the original pixels available."""

    def __init__(self, parent, *, text):
        super().__init__(parent, text=text, anchor="center", justify="center",
                         wraplength=205, style="Mount.TLabel")
        self._source = None
        self._limit = 0
        self.detail = False
        self._size = None
        self.image = None
        self.bind("<Configure>", self._draw)

    def configure(self, cnf=None, **kw):
        if kw.get("image") == "":
            self._source = None
            self._size = None
            self.image = None
        return super().configure(cnf, **kw)

    def display(self, image, limit=None):
        self._source = image
        self._limit = limit or max(image.size)
        self._size = None
        self._draw()

    def set_detail(self, enabled):
        self.detail = enabled
        self._size = None
        self._draw()

    def _draw(self, _event=None):
        if self._source is None:
            return
        width, height = self.winfo_width() - 16, self.winfo_height() - 16
        if width < 1 or height < 1:
            return
        source_width, source_height = self._source.size
        scale = min(width / source_width, height / source_height,
                    self._limit / max(self._source.size))
        size = (max(1, round(source_width * scale)), max(1, round(source_height * scale)))
        if size != self._size:
            # Lanczos can add bright/dark halos along enlarged brush edges.
            method = Image.Resampling.BILINEAR if scale > 1 else Image.Resampling.LANCZOS
            shown = resize_practice(self._source, size) if self.detail else self._source.resize(size, method)
            self.image = ImageTk.PhotoImage(shown, master=self)
            self._size = size
            super().configure(image=self.image, text="")


def image_surface(parent, text):
    surface = ttk.Frame(parent)
    surface.grid_propagate(False)
    surface.rowconfigure(0, weight=1)
    surface.columnconfigure(0, weight=1)
    image = ImageView(surface, text=text)
    image.grid(row=0, column=0, sticky="nsew")
    return surface, image


def style_report(widget):
    widget.configure(background=PAPER, foreground=INK, insertbackground=INK,
                     relief="flat", borderwidth=0, highlightthickness=0,
                     selectbackground=JADE, selectforeground="white",
                     spacing1=1, spacing3=3)
    widget.tag_configure("report-title", font=(UI_FONT, 12, "bold"), foreground=INK)
    widget.tag_configure("report-score", font=(UI_FONT, 17, "bold"), foreground=CINNABAR)
    widget.tag_configure("report-section", font=(UI_FONT, 10, "bold"), foreground=JADE)
    widget.tag_configure("report-muted", foreground=MUTED)

