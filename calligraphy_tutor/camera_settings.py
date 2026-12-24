"""Non-modal camera settings. No device I/O runs on the Tk thread."""
import math
import tkinter as tk
from tkinter import ttk

from .camera_controls import CONTROLS
from .capture import CAMERA_BACKENDS, MIN_TRACKING_FPS, NATIVE, RESOLUTIONS


class CameraSettings(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title('摄像头设置')
        self.transient(app.root)
        self.resizable(False, False)
        self.bind('<Escape>', lambda _: self.destroy())
        number = app.cam.get().strip()
        size = app.preferred_resolution(int(number)) if number.isdecimal() else app.camera_resolution
        self.resolution = tk.StringVar(self, size)
        self.feed = tk.StringVar(self)
        self.message = tk.StringVar(self)
        self.inputs = {}
        self.readings = {}
        self.buttons = []
        self.camera = self.result = None
        self.pending = False
        self.loaded = False
        self.refresh_id = None

        body = ttk.Frame(self, padding=16)
        body.pack()
        source = ttk.LabelFrame(body, text='视频采集', padding=10)
        source.pack(fill='x')
        bar = ttk.Frame(source)
        bar.pack(fill='x')
        ttk.Label(bar, text='分辨率').pack(side='left', padx=(0, 10))
        self.picker = ttk.Combobox(bar, values=list(RESOLUTIONS), width=23,
                                   state='readonly', textvariable=self.resolution)
        self.picker.pack(side='left')
        ttk.Button(bar, text='应用并连接', command=self.connect).pack(side='right')
        ttk.Label(source, textvariable=self.feed).pack(anchor='w', pady=(8, 2))
        ttk.Label(source, text='自动优先尝试高清 MJPG。快速连接保留设备默认画幅。切换时需重连。',
                  style='Muted.TLabel').pack(anchor='w')
        self.hint = tk.StringVar(self)
        ttk.Label(source, textvariable=self.hint, wraplength=510).pack(anchor='w')
        controls = ttk.LabelFrame(body, text='镜头与光线', padding=10)
        controls.pack(fill='x', pady=12)
        for col, text in enumerate(('参数', '设备读数', '手动值', '', '', '')):
            ttk.Label(controls, text=text).grid(row=0, column=col, sticky='w', padx=4)
        for row, (key, (title, _, auto)) in enumerate(CONTROLS.items(), 1):
            ttk.Label(controls, text=title).grid(row=row, column=0, sticky='w', padx=4)
            self.readings[key] = tk.StringVar(self)
            ttk.Label(controls, textvariable=self.readings[key], width=16).grid(row=row, column=1, padx=4)
            self.inputs[key] = tk.StringVar(self)
            step = 100 if key == 'white_balance' else 1
            entry = ttk.Spinbox(controls, textvariable=self.inputs[key], width=10,
                                from_=-100000, to=100000, increment=step)
            entry.grid(row=row, column=2, padx=4, pady=5)
            entry.bind('<Return>', lambda _, k=key: self.send(k, 'set'))
            for col, (text, action) in enumerate((('设定', 'set'), ('锁定当前', 'lock'), ('自动', 'auto')), 3):
                if auto is None and action != 'set':
                    continue
                button = ttk.Button(controls, text=text, width=8 if col == 4 else 5,
                                    command=lambda k=key, a=action: self.send(k, a))
                button.grid(row=row, column=col, padx=3)
                self.buttons.append((button, key, action))
        ttk.Label(controls, text='设定后保持手动。白平衡按色温输入，曝光、对焦和变焦使用设备刻度。\n'
                  '无读数不代表实际值为 0；只有设备确认的设定才会保存。',
                  style='Muted.TLabel').grid(row=len(CONTROLS)+1, column=0, columnspan=6, sticky='w', pady=(6, 0))
        ttk.Label(body, textvariable=self.message, wraplength=500, width=60).pack(anchor='w')
        footer = ttk.Frame(body)
        footer.pack(fill='x', pady=(10, 0))
        refresh = ttk.Button(footer, text='刷新读数', command=self.send)
        refresh.pack(side='left')
        self.buttons.append((refresh, None, 'read'))
        save = ttk.Button(footer, text='保存为本机默认', command=self.save_defaults)
        save.pack(side='left', padx=8)
        self.buttons.append((save, None, 'save'))
        ttk.Button(footer, text='完成', command=self.destroy).pack(side='right')
        self.refresh()

    def connect(self):
        if self.app.writer is not None or self.app.roi_window is not None:
            self.message.set('请先结束录像或关闭框选窗口。')
            return
        if self.pending:
            self.message.set('正在调节镜头，请稍后再连接。')
            return
        if self.app.open_cam(resolution=self.resolution.get()):
            self.message.set('正在连接并应用设备设置…')

    def send(self, key=None, action='read'):
        camera = self.app.cap
        if camera is None or self.pending or camera is not self.camera:
            return
        value = None
        if action == 'set':
            try:
                value = float(self.inputs[key].get())
                if not math.isfinite(value):
                    raise ValueError
            except ValueError:
                self.message.set('请输入有效数字。')
                return
        if camera.request_control(key, action, value):
            self.pending = True
            self.message.set('正在读取设备反馈…')
        else:
            self.message.set('设备忙，请稍后重试。')

    def save_defaults(self):
        try:
            self.app.save_camera_defaults()
        except (OSError, ValueError) as error:
            self.message.set(f'保存默认参数失败：{error}')
        else:
            self.message.set('已保存，下次连接同一编号和后端时自动应用。')

    def refresh(self):
        camera = self.app.cap
        changed = self.camera is not camera
        if changed:
            self.camera, self.result = camera, None
            self.pending = False
            self.loaded = False
        ready = camera is not None and self.app.frame is not None and camera.active_backend is not None
        updated = None
        if ready:
            h, w = self.app.frame.shape[:2]
            backend = next((name for name, code in CAMERA_BACKENDS.items() if code == camera.active_backend), '')
            fps = f' · {camera.fps:.1f} 帧/秒' if camera.fps is not None else ''
            requested = RESOLUTIONS[camera.resolution]
            note = ' · 请求档位未生效' if requested and requested != (w,h) else ''
            codec = f' · {camera.format_name}' if camera.format_name else ''
            self.feed.set(f'设备 {camera.index} · {w} × {h} · {backend}{codec}{fps}{note}')
            if camera.fps is not None and camera.fps < MIN_TRACKING_FPS:
                self.hint.set('取景帧率较低，建议选自动或降低一档分辨率。')
            else:
                self.hint.set('广角镜头可先框选纸面。待对焦稳定后，可点「锁定当前」。')
            if camera.control_result is not self.result:
                self.result = camera.control_result
                self.pending = False
                self.message.set(self.result[2])
                if self.result[1]:
                    updated = self.result[0]
            elif not self.result and not self.pending and self.message.get() == '正在连接并应用设备设置…':
                self.message.set('已连接，请按实际画面调整参数。')
        else:
            self.hint.set('')
            if camera is None:
                self.feed.set('尚未连接摄像头')
            elif camera.resolution == NATIVE:
                self.feed.set('正在连接并应用设备设置…')
            else:
                self.feed.set('正在检测分辨率…')
            if changed and not camera:
                self.message.set('未连接，请检查摄像头编号和采集后端。')
        for key, reading in self.readings.items():
            value, auto = camera.controls.get(key, (None, None)) if ready else (None, None)
            suffix = '' if auto is None else (' · 自动' if auto else ' · 手动')
            reading.set(('无读数' if ready else '—') if value is None else f'{value:g}{suffix}')
            if changed:
                self.inputs[key].set('')
            if value is not None and (not self.loaded or updated == key):
                self.inputs[key].set(f'{value:g}')
        self.loaded = ready
        for button, key, action in self.buttons:
            lock_available = (action != 'lock' or
                              (camera is not None and camera.controls.get(key, (None, None))[0] is not None))
            button.configure(state='normal' if ready and not self.pending and lock_available else 'disabled')
        self.refresh_id = self.after(200, self.refresh)

    def destroy(self):
        if self.refresh_id is not None:
            self.after_cancel(self.refresh_id)
            self.refresh_id = None
        super().destroy()
