import hashlib, json, math, os, sqlite3, subprocess, time, threading, uuid, tkinter as tk
from collections import deque
from queue import Empty, Full, Queue
from .capture import AUTO, CAMERA_BACKENDS, NATIVE, RESOLUTIONS, Camera
from .camera_controls import CONTROLS
from .camera_settings import CameraSettings
from .capture_lighting import clipped_edges, ink_density, recognition_tones
from .roi_picker import pick_roi
from .numbered_reference import (DEFAULT_REFERENCE_INTERVAL, REFERENCE_INTERVALS, ReferenceTimer,
                                browse_all_positions,
                                center_original, load_glyph, load_position, open_numbered_picker,
                                numbered_index, read_numbered_entries, reference_page_label)
from .qinli_crop import QINLI_CROP_METHOD, TEXTURED_RUBBING_METHOD
from .speech_output import speak, summary_for
from .study_scoring import study_overlay
from .automatic_tutor import StablePage, assess_page, read_live_character, recognition_model
from .writing_tracker import WritingTracker, find_paper, find_preview_paper, isolate_new_ink, hand_color
from .settled_glyph import SettledGlyphDetector
from .windows_camera import camera_roll, launch_camera, new_photos, photo_snapshot
from .recording import verify_recording
from .history import (add_feedback, compare_reports, list_feedback, practice_history,
                      merge_practice_record, read_json_object, recent_live_practice, write_json_atomic)
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from datetime import date
import cv2
import numpy as np
from PIL import Image, ImageTk
from .profiles import PROFILES
from .engine import OLLAMA_MODELS, WORKS, read_image, resize, evaluate, save_image
from .library import Library
from .ui_theme import (INK, JADE, LINE, MOUNT, PAPER, UI_FONT, ImageView,
                      add_masthead, apply_theme, image_surface, register_desktop_app, style_report)
from .vision_adapter import DEFAULT_ENGINE, DEFAULT_MODEL

from .paths import PROJECT_ROOT
from .platform_support import IS_LINUX, IS_WINDOWS, choose_backend, open_local, video_indices

DATA=PROJECT_ROOT/'data'/'sessions'
MAX_PREVIEW_ZOOM = 2.5


class App:
    camera_resolution = AUTO
    camera_zoom_scale = None
    camera_zoom_pending = False
    camera_zoom_target = None
    camera_preview_zoom = 1.0
    settings_window = None
    last_control_result = None
    camera_startup_shown = False
    camera_error = ''
    camera_mode_key = None
    camera_save_preference = False
    paper_preview_box = None
    paper_preview_scan = 0.0
    paper_zoom_requested_box = None
    paper_zoom_stable = 0
    manual_preview_until = 0.0
    manual_preview_box = None

    def __init__(self,root):
        cv2.setNumThreads(1)
        prefs = read_json_object(DATA.parent / 'camera-settings.json')
        index = os.getenv('CALLIGRAPHY_CAMERA_INDEX', str(prefs.get('preferred_camera', 0)))
        if not index.isdecimal():
            index = '0'
        self.camera_resolution = self.preferred_resolution(int(index))
        self.roi_window = None
        self.recapture_window = None
        self.preview_time = 0
        self.paper_area = None
        self.paper_scan_time = 0
        self.live_tracker = WritingTracker()
        self.live_enabled = False
        self.last_capture_box = None
        self.live_result = None
        self.live_pending = deque()
        self.live_sample_time = 0
        self.live_preview_count = None
        self.live_visual_time = 0
        self.live_capture_visible = False
        self.overlay_hold_until = 0.0
        self.held_overlay = None
        self.pending_page = None
        self.page_batch_active = False
        self.library=Library(DATA.parent/'references');self.root=root; root.title('AI 书法导师'); root.geometry('1180x840'); root.minsize(960,710)
        self.bind_reference_keys()
        apply_theme(root)
        self.masthead = add_masthead(root)
        self.cap=None; self.frame_time=None; self.results=Queue(maxsize=1); self.recording_results=Queue(maxsize=8); self.frame=None; self.roi=None; self.writer=None; self.folder=None; self.frames=[]; self.final=None; self.reference=None; self.reference_meta={}; self.busy=False
        backend = os.getenv('CALLIGRAPHY_ENGINE', DEFAULT_ENGINE)
        default_model = DEFAULT_MODEL if backend == DEFAULT_ENGINE else 'local'
        self.cam=tk.StringVar(value=index); self.work=tk.StringVar(value='颜勤礼碑' if '颜勤礼碑' in WORKS else WORKS[0]); self.char=tk.StringVar(); self.source=tk.StringVar(); self.model=tk.StringVar(value=os.getenv('CALLIGRAPHY_MODEL', default_model)); self.status=tk.StringVar(value='摄像头未开启；录像仅在点击开始后保存。')
        bar = ttk.Frame(root, padding=(12, 5))
        bar.pack(fill='x', padx=16)
        for label,var,width in [('摄像头编号',self.cam,4),('目标字',self.char,5),('参考来源/页码',self.source,19)]:
            ttk.Label(bar,text=label).pack(side='left')
            if IS_LINUX and var is self.cam:
                picker = ttk.Combobox(bar, textvariable=var, width=width)
                picker.configure(postcommand=lambda: picker.configure(values=video_indices()))
                picker.pack(side='left', padx=4)
            else:
                ttk.Entry(bar,textvariable=var,width=width).pack(side='left',padx=4)
        ttk.Label(bar,text='模型').pack(side='left')
        if backend == 'ollama':
            ttk.Combobox(bar,textvariable=self.model,values=OLLAMA_MODELS,state='readonly',width=22).pack(side='left',padx=4)
        else:
            ttk.Entry(bar,textvariable=self.model,width=15).pack(side='left',padx=4)
        self.backend=tk.StringVar(value='自动')
        ttk.Combobox(bar,textvariable=self.backend,values=('自动',*CAMERA_BACKENDS),state='readonly',width=7).pack(side='left')
        work_picker = ttk.Combobox(bar,textvariable=self.work,values=WORKS,state='readonly',width=22)
        work_picker.pack(side='left')
        work_picker.bind('<<ComboboxSelected>>', self.change_work)
        toolbar = ttk.Frame(root, padding=(12, 5, 12, 9))
        toolbar.pack(fill='x', padx=16)
        ttk.Button(toolbar, text='选原帖字', command=self.choose_numbered_glyph).pack(side='left', padx=(0, 7))
        self.live_button = ttk.Button(toolbar, text='开启实时临写', command=self.toggle_live,
                                      style='Live.TButton')
        self.live_button.pack(side='left', padx=(0, 6))
        ttk.Button(toolbar, text='识字并对照', command=self.capture_page,
                   style='Primary.TButton').pack(side='left', padx=(0, 9))
        for label, action in (
            ('框选书写区', self.select_roi), ('停止点评', self.stop_auto),
            ('录制书写', self.start), ('结束并点评', self.stop_and_analyze),
        ):
            ttk.Button(toolbar, text=label, command=action).pack(side='left', padx=(0, 6))
        more = ttk.Menubutton(toolbar,text='手动工具')
        menu = tk.Menu(more, tearoff=False, background=PAPER, foreground=INK,
                       activebackground=JADE, activeforeground='white')
        for label, action in (
            ('整页自动识别',self.start_auto), ('恢复自动纸区',self.reset_writing_area),
            ('同字历史',self.open_history),
            ('开启摄像头',self.open_cam),
            *((('用 Windows 相机拍照',self.open_windows_camera),
               ('导入本次照片',self.import_windows_photo)) if IS_WINDOWS else ()),
            ('导入习作图片',self.load_final),
            ('导入参考单字',self.load_ref), ('整页裁参考字',self.crop_reference),
            ('参考入库',self.add_ref), ('检索同字参考',self.find_ref),
            ('开始录像',self.start), ('停止录像并取最终图',self.stop),
            ('重拍最终图',self.retake), ('开始 AI 点评',self.analyze),
            ('取消点评',self.cancel_analysis), ('打开练习目录',self.open_folder),
        ):
            menu.add_command(label=label,command=action)
        more.configure(menu=menu)
        more.pack(side='left')
        ttk.Button(toolbar, text='练习历史', command=lambda: self.open_history(all_records=True)).pack(side='left', padx=6)
        status_line = ttk.Label(root, textvariable=self.status, padding=(3, 6), style='Status.TLabel')
        status_line.pack(fill='x', padx=16)
        status_line.bind('<Configure>', lambda event: status_line.configure(wraplength=event.width - 8))
        pane = ttk.Panedwindow(root, orient='horizontal')
        pane.pack(fill='both', expand=True, padx=16, pady=(0, 14))
        left = ttk.Frame(pane, style='Desk.TFrame')
        right = ttk.Frame(pane, style='Desk.TFrame')
        pane.add(left, weight=1)
        pane.add(right, weight=3)
        pane.bind('<Map>', lambda _: pane.sashpos(0, max(305, round(pane.winfo_width() * .29))))
        self.auto_enabled = False
        self.auto_cancel = None
        self.advance_character = threading.Event()
        self.speech_requested = tk.BooleanVar(value=False)
        self.speech_results = Queue(maxsize=1)
        self.speech_cancel = threading.Event()
        self.speech_active = False
        self.auto_events = Queue()
        self.live_review_active = False
        self.manual_live_review = False
        self.live_review_entry = None
        self.page_gate = StablePage()
        self.auto_sample_time = 0
        self.auto_items = []
        self.windows_photo_request = None
        self.rotate_preview = os.getenv('CALLIGRAPHY_ROTATE_CAMERA') == '1'
        self.rotation = tk.BooleanVar(value=self.rotate_preview)
        panel_gap = 8
        left.columnconfigure(0,weight=1)
        left.rowconfigure(0, weight=5, minsize=214)
        left.rowconfigure(1, weight=4, minsize=202)
        reference_panel = ttk.LabelFrame(left, text='原帖样字', padding=11, style='Card.TLabelframe')
        reference_panel.grid(row=0,column=0,sticky='nsew',pady=(0,panel_gap))
        reference_image, self.refview = image_surface(reference_panel, '等待匹配原帖样字')
        reference_image.pack(fill='both', expand=True)
        self.refview.bind('<Button-1>', lambda _: self.refview.focus_set(), add='+')
        self.reference_caption=tk.StringVar(value='')
        reference_caption = ttk.Label(reference_panel, textvariable=self.reference_caption, justify='center',
                                      anchor='center', style='Muted.TLabel')
        reference_caption.pack(fill='x', pady=(4, 0))
        reference_caption.bind('<Configure>', lambda event: reference_caption.configure(wraplength=event.width))
        self.numbered_entries = {}
        self.numbered_entry = None
        self.reference_timer = ReferenceTimer()
        self.reference_timer_paused = False
        self.manual_recapture_at = None
        self.reference_auto_enabled = tk.BooleanVar(value=False)
        self.reference_interval = tk.StringVar(value=f'{DEFAULT_REFERENCE_INTERVAL} 秒')
        self.reference_countdown = tk.StringVar()
        navigation = ttk.Frame(reference_panel)
        navigation.pack(fill='x',pady=(5,0))
        self.previous_reference_button = ttk.Button(navigation,text='上一字',width=5,state='disabled',
                                                    command=lambda: self.step_reference(-1))
        self.next_reference_button = ttk.Button(navigation,text='下一字',width=5,state='disabled',
                                                command=lambda: self.step_reference(1))
        ttk.Checkbutton(navigation, text='自动换字', variable=self.reference_auto_enabled,
                        command=self.reset_reference_timer).pack(side='left')
        self.reference_duration = ttk.Combobox(navigation, textvariable=self.reference_interval,
                                               state='readonly', width=6,
                                               values=tuple(f'{sec} 秒' for sec in REFERENCE_INTERVALS))
        self.reference_duration.pack(side='left', padx=(4, 0))
        self.reference_duration.bind('<<ComboboxSelected>>', lambda _: self.reset_reference_timer())
        self.previous_reference_button.pack(side='left', padx=(6, 0))
        self.next_reference_button.pack(side='left', padx=(4, 0))
        ttk.Label(navigation, textvariable=self.reference_countdown, style='Muted.TLabel',
                  anchor='e', width=-11).pack(side='right', padx=(6, 0))

        camera_panel = ttk.LabelFrame(left, text='摄像头取景', padding=11, style='Card.TLabelframe')
        self.camera_panel = camera_panel
        camera_panel.grid(row=1,column=0,sticky='nsew')
        camera_controls=ttk.Frame(camera_panel)
        camera_controls.pack(fill='x')
        ttk.Checkbutton(camera_controls,text='旋转 180°',variable=self.rotation,command=self.change_rotation).pack(side='left')
        ttk.Button(camera_controls,text='关闭',width=5,command=self.close_camera).pack(side='right')
        ttk.Button(camera_controls,text='连接 / 重试',width=9,command=self.open_cam).pack(side='right',padx=(0,5))
        self.camera_settings_button = ttk.Button(camera_controls, text='设置', width=5,
                                                 command=self.show_camera_settings)
        self.camera_settings_button.pack(side='right', padx=(0, 5))
        self.camera_zoom_camera = self.camera_zoom_result = self.camera_zoom_readback = None
        zoom_controls = ttk.Frame(camera_controls)
        zoom_controls.pack(side='left', fill='x', expand=True, padx=(5, 8))
        self.camera_zoom_label = ttk.Label(zoom_controls, text='变焦')
        self.camera_zoom_label.pack(side='left', padx=(0, 4))
        self.camera_zoom_value = tk.DoubleVar(root)
        self.camera_zoom_scale = ttk.Scale(zoom_controls, orient='horizontal', from_=0, to=100, length=40,
                                           variable=self.camera_zoom_value,
                                           command=self.queue_camera_zoom, state='disabled')
        self.camera_zoom_scale.pack(side='left', fill='x', expand=True)
        self.camera_zoom_scale.bind('<Button-1>', self.drag_camera_zoom)
        self.camera_zoom_scale.bind('<B1-Motion>', self.drag_camera_zoom)
        self.camera_zoom_scale.bind('<ButtonRelease-1>', self.drag_camera_zoom)
        camera_image, self.preview = image_surface(camera_panel, '连接摄像头后显示取景')
        camera_image.pack(fill='both', expand=True, pady=(5, 0))
        for widget in (self.camera_zoom_scale, self.camera_zoom_label, self.preview):
            for event in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                widget.bind(event, self.wheel_camera_zoom)

        def fit_left_toolbars(_):
            minimum = max(305, navigation.winfo_reqwidth()+24, camera_controls.winfo_reqwidth()+24)
            if pane.sashpos(0) < minimum:
                pane.sashpos(0, minimum)

        navigation.bind('<Configure>', fit_left_toolbars)
        camera_controls.bind('<Configure>', fit_left_toolbars)

        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        # Match the actual reference panel height, not its grid weight.
        reference_panel.bind('<Configure>',
                             lambda event: right.rowconfigure(0, minsize=event.height + panel_gap))
        pictures = ttk.Frame(right, style='Desk.TFrame')
        pictures.grid(row=0, column=0, sticky='nsew', pady=(0, panel_gap))
        pictures.columnconfigure((0, 1), uniform='comparison', weight=1)
        pictures.rowconfigure(0, weight=1)

        practice_panel = ttk.LabelFrame(pictures, text='习作', padding=11, style='Card.TLabelframe')
        practice_panel.grid(row=0, column=0, sticky='nsew', padx=(0, 4))
        self.practice_status = tk.StringVar()
        practice_bar = ttk.Frame(practice_panel)
        practice_bar.pack(side='bottom', fill='x', pady=(5, 0))
        self.recapture_button = ttk.Button(practice_bar, text='框取本字', width=9,
                                           command=self.recapture_glyph, state='disabled')
        self.recapture_button.pack(side='right')
        self.practice_detail = tk.BooleanVar(value=False)
        ttk.Checkbutton(practice_bar, text='清晰显示', variable=self.practice_detail,
                        command=lambda: self.finalview.set_detail(self.practice_detail.get())
                        ).pack(side='right', padx=(0, 5))
        ttk.Label(practice_bar, textvariable=self.practice_status, style='Muted.TLabel',
                  anchor='w', width=1).pack(side='left', fill='x', expand=True)
        practice_image, self.finalview = image_surface(practice_panel, '放好习作，停笔后自动截取', practice=True)
        self.finalview.set_detail(self.practice_detail.get())
        practice_image.pack(fill='both', expand=True)

        overlay_panel = ttk.LabelFrame(pictures, padding=11, style='Card.TLabelframe')
        overlay_panel.grid(row=0, column=1, sticky='nsew', padx=(4, 0))
        legend = ttk.Frame(overlay_panel)
        self.overlay_heading = ttk.Label(legend, text='同字叠图', font=(UI_FONT, 10, 'bold'))
        self.overlay_heading.pack(side='left', padx=(0, 12))
        ttk.Label(legend, text='黑：原帖　浅蓝：习作', style='Muted.TLabel').pack(side='left')
        overlay_panel.configure(labelwidget=legend)
        overlay_image, self.overlayview = image_surface(overlay_panel, '等待同字对照')
        overlay_image.pack(fill='both', expand=True)

        review_panel = ttk.LabelFrame(right, text='点评与复练建议', padding=(11, 8), style='Card.TLabelframe')
        review_panel.grid(row=1, column=0, sticky='nsew')
        review_panel.columnconfigure(1,weight=1)
        review_panel.rowconfigure(0,weight=1)
        results_panel=ttk.Frame(review_panel)
        results_panel.grid(row=0,column=0,sticky='ns',padx=(0,8))
        self.result_heading = ttk.Label(results_panel,text='本轮识字',font=(UI_FONT, 10, 'bold'))
        self.result_heading.pack(anchor='w')
        self.next_button=ttk.Button(results_panel,text='下一字',command=self.next_character,state='disabled')
        self.next_button.pack(fill='x',pady=(3,0))
        # Share one row so large CJK line metrics leave room for the history.
        self.speech_bar = ttk.Frame(results_panel)
        self.speech_bar.pack(fill='x')
        self.auto_speech_control = ttk.Checkbutton(self.speech_bar, text='自动朗读', variable=self.speech_requested)
        self.auto_speech_control.pack(side='left')
        ttk.Button(self.speech_bar, text='朗读点评', width=8,
                   command=self.speak_selected).pack(side='right', fill='x', expand=True)
        self.auto_list = tk.Listbox(results_panel, height=4, width=21, exportselection=False,
                                    background=MOUNT, foreground=INK, selectbackground=JADE,
                                    selectforeground='white', relief='flat', borderwidth=0,
                                    highlightthickness=1, highlightbackground=LINE,
                                    highlightcolor=JADE, activestyle='none', font=(UI_FONT, 10))
        self.result_detail_button = ttk.Button(results_panel,text='打开完整对照',command=self.open_auto_result)
        self.result_detail_button.pack(side='bottom',fill='x')
        self.auto_list.pack(fill='both',expand=True,pady=2)
        self.history_review = None
        self.live_history = recent_live_practice(DATA)
        self.live_history_panel = ttk.Frame(results_panel)
        history_scroll = ttk.Scrollbar(self.live_history_panel, orient='vertical')
        history_scroll.pack(side='right', fill='y')
        self.live_history_list = tk.Listbox(self.live_history_panel, height=4, width=21,
                                            exportselection=False, background=MOUNT, foreground=INK,
                                            selectbackground=JADE, selectforeground='white',
                                            activestyle='none', font=(UI_FONT, 10),
                                            yscrollcommand=history_scroll.set)
        self.live_history_list.pack(side='left', fill='both', expand=True)
        history_scroll.configure(command=self.live_history_list.yview)
        self.live_history_list.bind('<<ListboxSelect>>', lambda _: self.open_live_history_result())
        self.live_history_list.bind('<Return>', lambda _: self.open_live_history_result())
        self.history_switch = ttk.Button(results_panel, text='最近临写',
                                         command=lambda: self.show_live_history_panel(not self.live_history_panel.winfo_manager()))
        self.history_switch.pack(side='bottom', fill='x')
        self.refresh_live_history_list()
        if self.live_history:
            self.show_live_history_panel(True)
        note_panel = ttk.Frame(review_panel)
        note_panel.grid(row=0, column=1, sticky='nsew', padx=(6, 0))
        self.history_actions = ttk.Frame(note_panel)
        self.history_return_button = ttk.Button(self.history_actions, text='返回当前练习',
                                                command=self.leave_history_review)
        self.history_return_button.pack(side='left')
        self.history_repeat_button = ttk.Button(self.history_actions, text='复练此字',
                                                command=self.repeat_history_review)
        self.history_repeat_button.pack(side='left', padx=(6, 0))
        self.history_video_button = ttk.Button(self.history_actions, text='回放录像')
        scrollbar=ttk.Scrollbar(note_panel)
        scrollbar.pack(side='right',fill='y')
        self.output=tk.Text(note_panel,wrap='word',height=8,width=36,padx=10,pady=8,
                            yscrollcommand=scrollbar.set,font=(UI_FONT,11))
        style_report(self.output)
        self.output.pack(fill='both',expand=True)
        scrollbar.configure(command=self.output.yview)
        self.output.insert('end','纸面稳定后，这里会显示所选字的点评和下一遍的改法。')
        self.auto_list.bind('<Double-Button-1>',lambda _:self.open_auto_result())
        self.auto_list.bind('<<ListboxSelect>>',lambda _:self.show_auto_result())
        sample = os.getenv('CALLIGRAPHY_REVIEW_SAMPLE')
        self.remember_position = not bool(sample)
        if self.remember_position:
            self.restore_practice_position()
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.tick_id = None
        self.root.bind('<Destroy>', self.cancel_tick, add='+')
        self.tick()
        if sample:
            self.root.after(50,lambda:self.load_review_sample(Path(sample)))
        elif os.getenv('CALLIGRAPHY_AUTO_TUTOR') == '1':
            self.root.after(50,self.start_auto)
        elif IS_WINDOWS and os.getenv('CALLIGRAPHY_WINDOWS_CAMERA') == '1':
            self.root.after(50,self.open_windows_camera)
        elif os.getenv('CALLIGRAPHY_CAMERA_PREVIEW') == '1':
            self.root.after(50,self.open_cam)
        self.root.focus_set()

    def restore_practice_position(self):
        state = read_json_object(DATA.parent / 'practice-position.json')
        work = state.get('work')
        if work not in WORKS:
            return
        self.work.set(work)
        character = state.get('character')
        if isinstance(character, str):
            self.char.set(character)
        number = state.get('number')
        if type(number) is not int:
            return
        try:
            entries = {entry['number']: entry for entry in read_numbered_entries(self.library, work)}
            entry = entries.get(number)
            if entry is None or entry.get('character') != character:
                raise ValueError('上次的字位已变更')
            reference, original, source = load_position(self.library, entry)
        except (OSError, ValueError, cv2.error):
            self.status.set('已恢复上次帖本。上次的原帖字位无法打开，请重新选字。')
            return
        self.numbered_entries = entries
        self.use_numbered_glyph(entry, reference, original, source)
        self.status.set(f'已恢复上次字位 #{number:04d}「{character}」。')

    def save_practice_position(self):
        entry = self.active_numbered_entry()
        write_json_atomic(DATA.parent / 'practice-position.json', {
            'work': self.work.get(),
            'character': self.char.get().strip(),
            'number': entry['number'] if entry else None,
        })

    def load_review_sample(self, folder):
        try:
            folder = folder.resolve()
            if not folder.is_relative_to(DATA.parent.resolve()):
                raise ValueError('点评目录须位于当前项目的数据目录')
            report = json.loads((folder/'report.json').read_text(encoding='utf-8'))
            if not isinstance(report,dict) or not report.get('character'):
                raise ValueError('点评报告无法读取')
            self.auto_items = [{'char':report['character'],'folder':folder,'report':report,
                                'has_reference':(folder/'reference.jpg').is_file()}]
            self.auto_list.delete(0,'end')
            self.auto_list.insert('end',f"1. {report['character']} · 本地验收样例")
            self.auto_list.selection_set(0)
            self.show_auto_result()
            self.status.set('正在查看本地验收样例。摄像头尚未开启。')
        except (ValueError, OSError) as error:
            self.status.set(f'验收样例未打开：{error}')

    def start_auto(self):
        if self.writer is not None or self.busy:
            return
        if self.auto_enabled:
            if self.cap is None:
                self.open_cam()
            return
        if self.live_enabled:
            self.stop_auto()
        self.leave_history_review()
        self.page_gate = StablePage()
        self.auto_enabled = True
        self.auto_cancel = threading.Event()
        self.advance_character.clear()
        if self.cap is None:
            self.open_cam()
        self.status.set('已准备自动截取一轮。将书写区域留在画面内，停笔并移开手。')

    def cancel_live_review(self):
        # Each worker owns its queue. Even an in-flight model response or its
        # final "complete" must never reach the next target or a frozen screen.
        if self.auto_cancel is not None:
            self.auto_cancel.set()
        self.auto_events = Queue()
        # A manually started analysis uses the separate single-result queue.
        if self.busy and hasattr(self, 'cancel_token'):
            self.cancel_token.set()
            self.results = Queue(maxsize=1)
        if getattr(self, 'speech_active', False):
            self.speech_cancel.set()
            self.speech_results = Queue(maxsize=1)
            self.speech_active = False
        self.live_review_active = False
        self.manual_live_review = False
        self.live_review_entry = None
        self.busy = False

    def stop_auto(self, *, keep_sheet=False):
        was_live = self.live_enabled
        self.last_capture_box = None
        self.live_epoch = object()
        self.manual_preview_box = None
        if getattr(self, 'recapture_window', None) is not None:
            self.recapture_window.destroy()
            self.recapture_window = self.roi_window = None
        self.recapture_button.configure(state='disabled')
        self.auto_enabled = False
        self.pending_page = None
        self.live_enabled = False
        self.live_pending.clear()
        self.live_result = None
        self.live_tracker.reset(keep_sheet=keep_sheet)
        if was_live:
            if getattr(self, 'reference_auto_enabled', None) and self.reference_auto_enabled.get():
                self.reference_timer_paused = True
                self.reference_countdown.set('已暂停')
            self.cancel_live_review()
            self.page_batch_active = False
            self.live_preview_count = None
        else:
            self.practice_status.set('')
        self.live_button.configure(text='开启实时临写')
        if not was_live and self.auto_cancel is not None:
            self.auto_cancel.set()
        self.next_button.configure(state='disabled')
        self.status.set('实时临写已停止，已保留当前画面。' if was_live else '已停止自动提交新画面。')

    def toggle_live(self):
        if self.live_enabled:
            self.stop_auto()
            self.status.set('已保留当前字及对照，可继续临摹。再次开启实时临写将重新计时。')
            return
        if self.busy or self.writer is not None:
            self.status.set('请先结束当前点评或录像。')
            return
        self.arm_live()
        if self.cap is None:
            self.open_cam()

    def arm_live(self, *, restart_timer=True):
        self.leave_history_review()
        self.stop_auto(keep_sheet=self.live_enabled and not restart_timer)
        self.live_enabled = True
        self.recapture_button.configure(state='normal')
        if hasattr(self, 'live_history_panel'):
            self.show_live_history_panel(True)
        self.live_preview_count = None
        self.overlay_hold_until = 0.0
        self.practice_status.set('露出纸面后开始书写')
        self.live_button.configure(text='停止实时临写')
        if restart_timer:
            self.reset_reference_timer()
        self.status.set('实时临写已开启。先露出纸面再落笔，停笔移开手和笔后自动识字。深色纸请先框选书写区。')

    def reset_writing_area(self):
        if self.writer is not None or self.busy:
            return
        self.clear_camera_tracking()

    def clear_camera_tracking(self):
        self.reset_paper_zoom()
        self.roi = None
        self.paper_area = None
        self.paper_scan_time = 0
        self.last_capture_box = None
        self.live_tracker.reset()
        self.live_result = None
        self.live_pending.clear()
        self.live_preview_count = None
        self.overlay_hold_until = 0.0
        self.held_overlay = None

    def update_writing(self, stamp):
        if self.roi_window is not None or self.page_batch_active or self.pending_page is not None:
            return
        if not self.live_enabled:
            if self.roi is None and self.writer is None and stamp-self.paper_scan_time >= .7:
                self.paper_scan_time = stamp
                self.paper_area = self.detect_camera_paper()
        else:
            if stamp-self.live_sample_time < .075:
                return
            self.live_sample_time = stamp
            entry = self.active_numbered_entry()
            result = self.live_tracker.update(self.frame,stamp,self.roi,
                expected_aspect=getattr(self,'numbered_aspect',None) if entry else None,
                expected_base=getattr(self,'numbered_base',0) if entry else 0,
                expected_marks=self.numbered_marks if entry else (),
                expected_sides=self.numbered_sides if entry else False)
            review_visible = ((self.busy and not self.review_is_for_previous_reference())
                              or time.monotonic() < self.overlay_hold_until
                              or (entry and getattr(self, 'live_capture_visible', False)))
            if not review_visible and self.practice_status.get() != result.status:
                self.practice_status.set(result.status)
            self.live_result = result
            self.paper_area = result.paper
            preview_key = (result.count,result.glyph) if result.glyph else None
            # A tip or cuff fragment must not replace the whole study panel.
            visible = (not review_visible and not result.completed and preview_key is not None
                       and result.ink_mask is not None and self.substantial_preview(result))
            if visible and (preview_key != self.live_preview_count or stamp-self.live_visual_time >= .10):
                self.live_visual_time = stamp
                x,y,w,h = result.glyph
                current = self.frame[y:y+h,x:x+w]
                if self.live_preview_count is None or self.held_overlay is not None:
                    self.held_overlay = None
                    self.overlayview.configure(image='',text='等待当前字完成')
                    self.overlayview.image = None
                self.show_study_image(self.finalview, current, 260)
            elif not visible and not review_visible and self.live_preview_count is not None and not result.completed:
                self.finalview.configure(image='',text='移开手和笔，等待完整字形')
                self.finalview.image = None
            self.live_preview_count = preview_key if visible else None
            if result.glyph and result.completed:
                # Don't enqueue a fragment of the same character behind a
                # manual correction. A different writing position is still valid.
                if (self.manual_preview_box is not None
                        and (self.manual_live_review or time.monotonic() < self.manual_preview_until)):
                    mx, my, mw, mh = self.manual_preview_box
                    x, y, w, h = result.glyph
                    if mx <= x + w/2 < mx + mw and my <= y + h/2 < my + mh:
                        return
                if entry is not None and not entry['ref_id']:
                    self.status.set('此字位仅供查看，实时临写仍开启。')
                    return
                x,y,w,h = result.glyph
                finished = result.capture if result.capture is not None else self.frame[y:y+h,x:x+w].copy()
                if min(finished.shape[:2]) >= 24:
                    self.last_capture_box = (stamp, result.glyph)
                    cleaned = isolate_new_ink(finished, result.ink_mask)
                    event = {'source':'persistent_ink', 'glyph_bbox_xywh':result.glyph,
                             'camera_size_wh':self.frame.shape[1::-1],
                             'shadow_compensated':result.shadow_compensated,
                             'clipped_sides':result.clipped_sides,
                             'ink_events':result.count, 'finish_event':result.finish_event,
                             'brush_tracks':result.stroke_tracks, 'last_brush_path':result.trajectory}
                    prepared = self.prepare_live_attempt(cleaned, finished, event, self.selected_numbered_entry())
                    self.live_pending.append((cleaned, finished, event, prepared))
                    if self.busy:
                        self.status.set(f'已保存新习作，{len(self.live_pending)} 份等待识别。')
            if self.live_pending and not self.busy and (entry or not review_visible) and self.writer is None:
                finished, original, event, prepared = self.live_pending.popleft()
                self.auto_cancel = threading.Event()
                self.submit_auto(finished, tracking=event, capture_source=original, prepared=prepared)
                self.status.set(f'正在复核当前习作，另有 {len(self.live_pending)} 份排队。'
                                if self.live_pending else '正在复核当前习作。')

    def substantial_preview(self, result):
        _, _, w, h = result.glyph
        area = self.roi[2:] if self.roi else self.frame.shape[:2]
        minimum = max(16, round(.055 * min(area)))
        if min(w, h) < minimum:
            return False
        x,y,_,_ = result.glyph
        crop = self.frame[y:y+h,x:x+w]
        if min(crop.shape[:2]) < minimum or hand_color(crop).mean() > .035:
            return False
        gray = cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
        edge = np.concatenate((gray[0],gray[-1],gray[:,0],gray[:,-1]))
        if (edge < 95).mean() > .045:
            return False
        _, _, mw, mh = cv2.boundingRect(result.ink_mask.astype(np.uint8))
        return min(mw, mh) >= minimum * .65 and np.count_nonzero(result.ink_mask) >= minimum**2 * .18

    def sample_auto(self, frame, timestamp):
        if not self.auto_enabled or self.busy or self.writer is not None or self.roi_window is not None:
            return
        if timestamp-self.auto_sample_time < .25:
            return
        self.auto_sample_time = timestamp
        if self.page_gate.sample(frame,timestamp):
            self.submit_auto(frame)
        elif self.page_gate.last_saved is None and self.status.get() != self.page_gate.reason:
            self.status.set(self.page_gate.reason)

    def detect_camera_paper(self, *, preview=False):
        mini = resize(self.frame,352)
        paper = find_preview_paper(mini) if preview else find_paper(mini)
        if paper is None:
            return None
        sx,sy = self.frame.shape[1]/mini.shape[1],self.frame.shape[0]/mini.shape[0]
        x,y,w,h = paper
        return round(x*sx),round(y*sy),round(w*sx),round(h*sy)

    def capture_page(self):
        if self.writer is not None:
            self.status.set('请先结束录像，再识别整页。')
            return
        if self.page_batch_active or self.pending_page is not None:
            self.status.set('整页点评已在队列中。')
            return
        try:
            paper = self.detect_camera_paper() if self.frame is not None else None
            if paper is not None:
                x,y,w,h = paper
                pad = max(12, round(min(w,h)*.04))
                left,top = max(0,x-pad),max(0,y-pad)
                right = min(self.frame.shape[1],x+w+pad)
                bottom = min(self.frame.shape[0],y+h+pad)
                paper = left,top,right-left,bottom-top
            frame = self.crop(region=paper)
        except ValueError as error:
            self.status.set(str(error))
            return
        self.live_pending.clear()
        self.live_result = None
        self.live_tracker.reset()
        self.live_preview_count = None
        self.pending_page = frame
        if self.busy:
            self.auto_enabled = False
            if self.auto_cancel is not None:
                self.auto_cancel.set()
            self.advance_character.set()
            self.status.set('已截取整页，等待当前点评退出后开始。')
        else:
            self.start_pending_page()

    def start_pending_page(self):
        if self.pending_page is None or self.busy or self.writer is not None:
            return
        frame = self.pending_page
        self.pending_page = None
        self.auto_enabled = False
        self.auto_cancel = threading.Event()
        self.submit_auto(frame, whole_page=True)

    def submit_auto(self, frame, *, tracking=None, whole_page=False, capture_source=None, prepared=None):
        entry = None if whole_page else self.active_numbered_entry()
        if entry is not None and not entry['ref_id']:
            self.stop_auto()
            self.status.set('此字位尚不可评分，请切换到可临摹字位。')
            return
        selected_model = self.model.get()
        self.busy = True
        self.live_review_active = tracking is not None
        self.manual_live_review = tracking is not None and tracking.get('finish_event') == 'manual_glyph'
        self.live_review_entry = entry if self.live_review_active else None
        self.page_batch_active = whole_page
        self.overlay_hold_until = 0.0
        self.held_overlay = None
        if hasattr(self, 'live_history_panel'):
            self.show_live_history_panel(tracking is not None)
        self.auto_list.delete(0,'end')
        self.auto_items = []
        self.current_report = None
        self.next_button.configure(state='disabled')
        self.advance_character.clear()
        selection = None if whole_page else self.selected_numbered_entry()
        if tracking is not None:
            if prepared is None:
                prepared = self.prepare_live_attempt(frame, capture_source, tracking, selection)
            folder, preview, selection = prepared
        else:
            folder = DATA/(time.strftime('%Y%m%d-%H%M%S')+'-auto-'+uuid.uuid4().hex[:6])
            preview = None
        work = selection['work'] if selection else self.work.get()
        args = (frame.copy(),work,folder,self.library,selected_model,self.auto_cancel)
        # The recognition mask is deliberately coarser than the brush edge.
        study = capture_source if capture_source is not None else frame
        self.show_study_image(self.finalview, study, 260)
        if selection is None:
            self.reference_caption.set('')
        for widget, placeholder in ((self.refview,'正在识字，等待同字原帖'),
                                    (self.overlayview,'等待当前字的对照')):
            if widget is self.refview and selection:
                continue
            widget.configure(image='', text=placeholder)
            widget.image = None
        self.live_capture_visible = tracking is not None and selection is not None
        if self.live_capture_visible:
            self.overlay_heading.configure(text='目标字预览 · 未确认，不计分')
            if preview is None:
                self.overlayview.configure(text='笔迹不完整，等待清晰习作')
            else:
                self.show_study_image(self.overlayview, preview, 300)
        self.output.delete('1.0','end')
        message = f"正在定位手写「{selection['character']}」…" if selection else '已截取画面，正在本机识别完整的汉字…'
        if self.manual_live_review:
            message = '已手动框取本字，正在本机复核…'
        self.output.insert('end',message)
        status = '已截取整页，正在本机识字。' if whole_page else '已截取习作，正在本机识字。'
        if selected_model == 'qwen4:35b-a3b' and os.getenv('CALLIGRAPHY_ENGINE', DEFAULT_ENGINE) == 'ollama':
            status += ' Qwen3-VL 识字与复核，Qwen4 点评。'
        if self.manual_live_review:
            self.practice_status.set('已框取 · 正在复核')
            self.status.set(f'已按选框更新习作（{study.shape[1]} × {study.shape[0]} 像素）。')
        elif tracking is not None:
            self.practice_status.set('已截取单字，正在识别…')
        else:
            self.status.set(f'{status} 模型：{selected_model}')
        events = self.auto_events
        advance = self.advance_character
        def publish(kind, item):
            if preview is not None and not item.get('confirmed'):
                item = {**item, 'target_preview': preview}
            events.put((kind, item))

        def job():
            try:
                recognize = verify = None
                if tracking is not None:
                    reading = None if tracking.get('clipped_sides') else read_live_character(
                        frame, capture_source, tracking, selection, recognition_model(selected_model), args[-1])
                    if args[-1].is_set():
                        return
                    def recognize(image):
                        char = (selection['character'] if selection else
                                reading)
                        h,w = image.shape[:2]
                        return [(char,(0,0,w,h),image)] if char else []
                    def verify(_):
                        return reading
                for item in assess_page(*args,advance=None if whole_page else advance,
                                        selection=selection,whole_page=whole_page,
                                        recognize=recognize,verify=verify,tracking=tracking,capture_source=capture_source,
                                        update=lambda item: publish('evidence', item),
                                        review_progress=lambda index, total: events.put(
                                            ('reading', (index, total)))):
                    publish('report', item)
            except Exception as error:
                if not args[-1].is_set():
                    events.put(('error',str(error)))
            finally:
                events.put(('complete',None))
        threading.Thread(target=job,daemon=True).start()

    def prepare_live_attempt(self, frame, original, tracking, selection):
        # Archive the original crop the moment it settles, including while
        # another capture is still being recognized.
        folder = DATA/(time.strftime('%Y%m%d-%H%M%S')+'-auto-'+uuid.uuid4().hex[:6])
        attempt = folder / 'attempts' / '01'
        preview = None
        if selection is not None and not tracking.get('clipped_sides'):
            try:
                preview = study_overlay(frame, self.numbered_reference,
                                        original_practice=original, original_reference=self.numbered_original,
                                        character=selection['character'])
            except (ValueError, cv2.error):
                pass
        try:
            record = self.archive_live_capture(attempt, selection, frame, preview, original, tracking)
            self.remember_live_attempt(attempt, record)
        except (OSError, ValueError, cv2.error) as error:
            self.status.set(f'习作暂未能保存。{error}')
        return folder, preview, selection

    def archive_live_capture(self, attempt, selection, frame, preview, original, tracking):
        attempt.mkdir(parents=True, exist_ok=True)
        if self.cap is not None:
            codec = getattr(self.cap, 'format_name', None)
            fps = getattr(self.cap, 'fps', None)
            if isinstance(codec, str):
                tracking['camera_format'] = codec
            if isinstance(fps, (int, float)):
                tracking['camera_fps'] = round(fps, 1)
        save_image(attempt / 'final.jpg', frame)
        if selection and self.numbered_original is not None:
            save_image(attempt / 'reference-original.jpg', self.numbered_original)
        if original is not None:
            save_image(attempt / 'practice.png', original)
            save_image(attempt.parent.parent / 'capture-original.jpg', original)
        if preview is not None:
            save_image(attempt / 'target-preview.jpg', preview)
        write_json_atomic(attempt.parent.parent / 'tracking.json', tracking)
        captured = {
            'status': 'CAPTURED',
            'live_practice': True,
            'work': selection['work'] if selection else self.work.get(),
            'character': selection['character'] if selection else '待识字',
            'reference_number': selection['number'] if selection else None,
            'reference_id': selection['ref_id'] if selection else None,
            'reference_source': self.source.get() if selection else '',
            'created_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'error': '已保存习作，点评尚未完成。'
        }
        write_json_atomic(attempt / 'capture.json', captured)
        return captured

    def review_is_for_previous_reference(self):
        return (self.live_review_active and self.live_review_entry is not None
                and self.live_review_entry is not self.active_numbered_entry())

    def update_auto(self):
        while True:
            try:
                kind, value = self.auto_events.get_nowait()
            except Empty:
                return
            if kind in ('report','evidence') and isinstance(value.get('folder'), Path):
                folder = value['folder']
                if folder in getattr(self, 'live_history', {}):
                    record = merge_practice_record(self.live_history[folder], value['report'])
                    if kind == 'evidence' and value['report'].get('match_score'):
                        record['match_score'] = value['report']['match_score']
                    self.live_history[folder] = record
                    self.refresh_live_history_list()
            previous_reference = self.review_is_for_previous_reference()
            if kind in ('evidence', 'report', 'error') and previous_reference:
                # The worker still archives the attempt under its original target.
                continue
            if kind in ('evidence','report') and value['report'].get('work', self.work.get()) != self.work.get():
                continue
            if kind == 'reading':
                index, total = value
                self.status.set(f"整页识字复核 {index} / {total}，复核后去重并定位原帖段落。")
            elif kind == 'evidence':
                self.render_auto_item(value)
                if not self.live_review_active:
                    self.status.set(f"第 {value['index']} / {value['total']} 字「{value['char']}」，正在生成点评。")
            elif kind == 'report':
                self.auto_items.append(value)
                resolution = value.get('reference_resolution')
                if value['report'].get('status') == 'PAGE_GLYPH_CLIPPED':
                    label = '笔画触边 · 待重拍'
                elif not value['confirmed']:
                    label = '识字待确认 · 有邻页候选' if value.get('nearby_candidates') else '识字待确认'
                elif resolution == 'passage':
                    label = f"原帖 #{value['reference_number']:04d}"
                elif resolution == 'passage_missing':
                    label = f"#{value['reference_number']:04d} 裁图待补"
                elif value.get('nearby_candidates'):
                    label = '邻页原帖待核'
                elif resolution == 'passage_unresolved':
                    label = '原帖位置未确认'
                else:
                    label = '已有同字原帖' if value['has_reference'] else '暂无同字原帖'
                self.auto_list.insert('end',f"{len(self.auto_items)}. {value['char']} · {label}")
                self.auto_list.selection_clear(0,'end')
                self.auto_list.selection_set(len(self.auto_items)-1)
                self.auto_list.see(len(self.auto_items)-1)
                self.show_auto_result()
                if value['report'].get('status') == 'LIVE_GLYPH_UNCONFIRMED':
                    gap = value['report'].get('capture_gap')
                    self.practice_status.set(f'请核对{gap}' if gap else
                        '已框取 · 字形仍待确认' if self.manual_live_review else '未确认，可补笔或框取本字')
                if self.speech_requested.get():
                    self.speak_selected()
                if self.page_batch_active:
                    self.status.set(f"整页进度 {value['index']} / {value['total']}，已完成「{value['char']}」。")
                elif self.auto_enabled and value['index'] < value['total']:
                    self.next_button.configure(state='normal')
                    self.status.set(f"第 {value['index']} / {value['total']} 字已完成，查看后可点下一字。")
            elif kind == 'error':
                if self.live_review_active:
                    self.practice_status.set('已保留习作，自动识字或点评失败')
                    self.output.insert('end',f'\n识字或点评未完成，已保留当前画面。{value}')
                self.status.set(f'自动点评出错：{value}')
                self.auto_enabled = False
            else:
                self.busy = False
                live_review = self.live_review_active
                self.live_review_active = False
                manual_review = self.manual_live_review
                self.manual_live_review = False
                if manual_review:
                    self.manual_preview_until = time.monotonic() + 5
                self.live_review_entry = None
                self.next_button.configure(state='disabled')
                if previous_reference:
                    continue
                if self.page_batch_active:
                    self.page_batch_active = False
                    self.live_tracker.reset()
                    if self.auto_cancel.is_set():
                        self.status.set(f'已停止整页点评，已完成 {len(self.auto_items)} 字。')
                    elif not self.status.get().startswith('自动点评出错'):
                        count = len(self.auto_items)
                        if count:
                            detected = self.auto_items[0]['detection_count']
                            self.status.set(f'检测到 {detected} 个字框，去重后处理 {count} 个字，可点击列表回看。')
                        else:
                            self.status.set('整页未取得清晰的单字，请把整页铺平、移开遮挡后重试。')
                elif self.auto_enabled:
                    if self.auto_items:
                        self.status.set(f'本轮归档 {len(self.auto_items)} 字。点击「识字并对照」开始下一轮。')
                    else:
                        selection = self.selected_numbered_entry()
                        target = f"「{selection['character']}」" if selection else '完整单字'
                        message = f'没有取得清晰的{target}。请靠近镜头或缩小框选范围，保留完整笔画，再点「识字并对照」。'
                        self.status.set(message)
                        self.output.delete('1.0','end')
                        self.output.insert('end',message)
                        if self.selected_numbered_entry() is None:
                            self.refview.configure(text='未识别到可检索的单字')
                        self.overlayview.configure(text='暂无同字对照')
                    self.auto_enabled = False
                elif self.live_enabled and not self.auto_items and not self.auto_cancel.is_set():
                    if self.practice_status.get() in ('已截取单字，正在识别…', '已框取 · 正在复核'):
                        if manual_review:
                            message = '已保留手动框取的习作，但未认出单字。请核对画面后再框取。'
                            self.practice_status.set('已框取 · 未认出单字')
                            self.output.delete('1.0','end')
                            self.output.insert('end',message)
                        else:
                            self.practice_status.set('未识别到完整单字，请移开手后重试')
                if live_review and self.status.get().startswith('正在复核当前习作'):
                    self.status.set(f'还有 {len(self.live_pending)} 份已保存的习作等待复核。'
                                    if self.live_pending else '本次习作复核结束，可继续临写。')

    def next_character(self):
        self.next_button.configure(state='disabled')
        self.advance_character.set()
        self.status.set('正在对照下一字…')

    def speak_selected(self):
        selected = self.auto_list.curselection()
        report = (getattr(self, 'history_review', None)
                  or (self.auto_items[selected[0]]['report'] if selected else getattr(self,'current_report',None)))
        if not report or self.speech_active:
            return
        message = summary_for(report)
        if not message:
            return
        self.speech_active = True
        cancel = self.speech_cancel = threading.Event()
        results = self.speech_results
        def job():
            try:
                speak(message, cancel=cancel)
                results.put(None)
            except (RuntimeError, OSError, TimeoutError, subprocess.SubprocessError) as error:
                results.put(str(error))
        threading.Thread(target=job,daemon=True).start()

    def show_auto_result(self):
        selected = self.auto_list.curselection()
        if not selected:
            return
        self.render_auto_item(self.auto_items[selected[0]])

    def render_auto_item(self, item):
        self.leave_history_review()
        self.output.delete('1.0','end')
        self.output.insert('end',f"识别候选：{item['char']}\n\n", 'report-title')
        context = item.get('context_review')
        if context:
            readings = f"{context['candidate']}／{context['reading'] or '未读出'}"
            self.output.insert('end',f"初读 {readings}，经原帖 #{context['reference_number']:04d} 对照复核。\n\n")
        if not item.get('confirmed', True):
            detected = item.get('detected')
            readout = f'单字复核读作「{detected}」' if detected else '单字复核未能确认字形'
            if item['report'].get('status') != 'PAGE_GLYPH_CLIPPED':
                self.output.insert('end',f"{readout}。当前目标或候选为「{item['char']}」，暂停同字评分。\n\n")
            if self.live_enabled and item.get('pinned') and detected and detected != item['char']:
                for direction,button in ((1,'下一字'),(-1,'上一字')):
                    adjacent = self.adjacent_reference(direction)
                    if adjacent and adjacent.get('character') == detected:
                        self.output.insert('end',f'读到的字与「{button}」相同。若换字节奏与书写不同步，'
                                           f'可点「{button}」，再用「框取本字」复核纸上的字。\n\n')
                        break
        elif not item.get('has_reference', True):
            resolution = item.get('reference_resolution')
            if resolution == 'passage_missing':
                explanation = f"已定位原帖 #{item['reference_number']:04d}，该位置的拓片暂不可用。"
            elif resolution == 'passage_unresolved':
                explanation = '未能从本页识字结果确认这个字对应的原帖编号。'
            else:
                explanation = f"当前帖本没有可用的「{item['char']}」参考图。"
            self.output.insert('end', explanation + ' 仅点评习作。\n\n')
        hints = item.get('nearby_candidates', [])
        candidate_overlay = item['folder']/'nearby-overlay.jpg'
        show_candidate_overlay = len(hints) == 1 and not item.get('has_reference') and candidate_overlay.is_file()
        self.overlay_heading.configure(text='候选叠图 · 不计分' if show_candidate_overlay else '同字叠图')
        if hints:
            labels = '；'.join(f"第 {h['page']} 册页 #{h['number']:04d}「{h['character']}」"
                              + ('（裁图不可评分）' if not h['ref_id'] else '') for h in hints)
            self.output.insert('end',f'根据同页或邻页的已定位字找到：{labels}。仅供核对，不计同字分。\n\n')
        confirmed = item.get('confirmed', True)
        if item['report'].get('status') == 'PAGE_GLYPH_CLIPPED':
            self.practice_status.set('笔画触边 · 待重拍')
        elif confirmed:
            suffix = ' · 点评生成中' if item['report'].get('status') == 'PENDING' else ''
            self.practice_status.set(f"已识别「{item['char']}」{suffix}")
        else:
            detected = item.get('detected')
            self.practice_status.set(f'识别待确认 · 读作「{detected}」' if detected else '识别待确认')
        self.current_report=item['report']
        if item['report'].get('status') == 'PENDING':
            if item['report'].get('quick_feedback'):
                self.output.insert('end','先看字形\n','report-section')
                self.output.insert('end',item['report']['quick_feedback']+'\n\n')
            self.output.insert('end','已显示当前字的图像，正在生成点评…\n')
        else:
            self.render_report(self.output,item['report'])
        keep_reference = item.get('pinned') and not item.get('confirmed')
        if not keep_reference:
            self.reference_caption.set(item['report'].get('reference_source') or '')
        for name, widget, placeholder in (
            ('final.jpg',self.finalview,'暂无习作图'),
            ('reference.jpg',self.refview,'未确认单字' if not item.get('confirmed', True) else '暂无已定位的原帖图'),
            ('overlay.jpg',self.overlayview,'暂无同字叠图'),
        ):
            if widget is self.refview and keep_reference:
                continue
            path = item['folder']/name
            if name == 'final.jpg' and (item['folder']/'practice.png').is_file():
                path = item['folder']/'practice.png'
            original = item['folder']/'reference-original.jpg'
            study_overlay = item['folder']/'comparison.jpg'
            if name == 'overlay.jpg' and item.get('target_preview') is not None:
                self.overlay_heading.configure(text='目标字预览 · 未确认，不计分')
                self.show_study_image(widget, item['target_preview'], 300)
                continue
            if name == 'overlay.jpg' and study_overlay.is_file():
                path = study_overlay
            elif name == 'overlay.jpg' and show_candidate_overlay:
                path = candidate_overlay
            elif name == 'overlay.jpg' and hints:
                placeholder = '多个原帖候选，未生成叠图' if len(hints) > 1 else '候选图不可叠加'
            if name == 'reference.jpg' and original.is_file():
                path = original
            if name == 'reference.jpg' and hints and not path.is_file():
                placeholder = '多个邻页候选，见点评区' if len(hints) > 1 else '邻页候选暂无可显示裁图'
                hint_image = item['folder']/'nearby-reference.jpg'
                if len(hints) == 1 and hint_image.is_file():
                    path = hint_image
                    self.reference_caption.set(f"邻页候选 #{hints[0]['number']:04d} · 不计分")
            if path.is_file():
                image = read_image(path)
                scoring_file = item['folder']/'reference.jpg'
                if widget is self.refview and path == original and scoring_file.is_file():
                    image = center_original(image,read_image(scoring_file))
                self.show_study_image(widget, image, 300)
                if self.live_enabled and widget is self.overlayview and self.held_overlay != path:
                    self.held_overlay = path
                    self.overlay_hold_until = time.monotonic() + 15.0
            else:
                widget.configure(image='',text=placeholder)
                widget.image = None

    def show_live_history_panel(self, visible):
        if visible:
            self.next_button.pack_forget()
            self.auto_list.pack_forget()
            self.live_history_panel.pack(fill='both', expand=True, pady=2)
        else:
            self.next_button.pack(fill='x', pady=(3,0), before=self.speech_bar)
            self.live_history_panel.pack_forget()
            self.auto_list.pack(fill='both', expand=True, pady=2)
        if not visible:
            self.leave_history_review()
        self.history_switch.configure(text='返回本轮识字' if visible else '最近临写')
        self.result_heading.configure(text='最近临写' if visible else '本轮识字')
        self.result_detail_button.configure(
            text='在主界面复盘' if visible else '打开完整对照',
            command=self.open_live_history_result if visible else self.open_auto_result)

    def remember_live_attempt(self, folder, report):
        self.live_history = dict(list({folder: report, **self.live_history}.items())[:30])
        self.refresh_live_history_list()

    def refresh_live_history_list(self):
        box = self.live_history_list
        selection = box.curselection()
        prior = getattr(self, 'live_history_folders', ())
        selected = prior[selection[0]] if selection and selection[0] < len(prior) else None
        self.live_history_folders = list(self.live_history)
        box.delete(0, 'end')
        if not self.live_history:
            box.insert('end', '收笔后显示习作')
        for folder, report in self.live_history.items():
            status = report.get('status')
            score = (report.get('match_score') or {}).get('value')
            if status == 'LIVE_GLYPH_UNCONFIRMED':
                label = '检查截字' if report.get('capture_gap') else '识字待确认'
            elif score is not None:
                label = f'{score} 分'
            elif status == 'CAPTURED':
                label = '已保存'
            else:
                label = '查看复盘'
            number = report.get('reference_number')
            position = f' #{number:04d}' if isinstance(number, int) else ''
            clock = report.get('created_at', '')[11:19]
            box.insert('end', f"{report['character']}{position} · {label}" + (f'  {clock}' if clock else ''))
        if selected in self.live_history:
            index = self.live_history_folders.index(selected)
            box.selection_set(index)
            box.see(index)

    def open_live_history_result(self):
        selected = self.live_history_list.curselection()
        if not selected or selected[0] >= len(self.live_history_folders):
            return
        folder = self.live_history_folders[selected[0]]
        self.open_inline_history(folder, self.live_history[folder])

    def open_inline_history(self, folder, report):
        if self.writer is not None or self.busy or self.pending_page is not None or self.auto_enabled:
            self.status.set('请先停止实时临写，或等待当前录制、点评结束，再查看历史习作。')
            return
        if not folder.resolve().is_relative_to(DATA.resolve()):
            return
        # Freeze live capture/advance before borrowing the three display panes.
        if self.live_enabled:
            self.toggle_live()
        report = merge_practice_record(report, read_json_object(folder / 'report.json'))
        if self.history_review is None:
            self.history_display = (
                [(view._source, view._limit, view.cget('text'))
                 for view in (self.refview, self.finalview, self.overlayview)],
                self.reference_caption.get(), self.practice_status.get(), self.overlay_heading.cget('text'),
                tuple(self.output.dump('1.0', 'end-1c', text=True, tag=True)), self.output.yview()[0],
            )
        self.history_review = report
        reference, practice, overlay, heading = self.practice_review_assets(folder)
        for view, path, limit, missing in (
            (self.refview, reference, 245, '这次未保存原帖图'),
            (self.finalview, practice, 260, '这次未保存习作图'),
            (self.overlayview, overlay, 300, '这次未生成叠图'),
        ):
            if path is not None:
                try:
                    self.show_study_image(view, read_image(path), limit)
                    continue
                except (OSError, ValueError, cv2.error):
                    missing = '历史图片无法读取'
            view.configure(image='', text=missing)
        character = report['character']
        self.reference_caption.set(f"历史原帖 · {report['work']} · 「{character}」"
                                   + (f" · {report['reference_source']}" if report.get('reference_source') else ''))
        self.practice_status.set(f"历史习作 · 「{character}」 {report.get('created_at', '')}".rstrip())
        self.overlay_heading.configure(text=heading)
        self.output.delete('1.0', 'end')
        self.output.insert('end', f"历史复盘 · {report['work']} · 「{character}」\n\n", 'report-title')
        self.render_report(self.output, report)
        self.render_practice_feedback(self.output, folder)
        self.output.yview_moveto(0)
        self.history_repeat_button.configure(state='normal' if type(report.get('reference_number')) is int else 'disabled')
        video = self.practice_video(folder)
        if video:
            self.history_video_button.configure(command=lambda: self.open_local_file(video))
            self.history_video_button.pack(side='left', padx=(6, 0))
        else:
            self.history_video_button.pack_forget()
        self.history_actions.pack(side='top', fill='x', before=self.output, pady=(0, 4))
        return True

    def leave_history_review(self):
        if getattr(self, 'history_review', None) is None:
            return
        images, caption, status, heading, content, scroll = self.history_display
        self.history_review = self.history_display = None
        self.history_actions.pack_forget()
        for view, (image, limit, text) in zip((self.refview, self.finalview, self.overlayview), images):
            view.configure(image='', text=text)
            if image is not None:
                view.display(image, limit)
        self.reference_caption.set(caption)
        self.practice_status.set(status)
        self.overlay_heading.configure(text=heading)
        self.output.delete('1.0', 'end')
        tags = set()
        for kind, value, _ in content:
            if kind == 'tagon':
                tags.add(value)
            elif kind == 'tagoff':
                tags.discard(value)
            elif kind == 'text':
                self.output.insert('end', value, tuple(tags))
        self.output.yview_moveto(scroll)

    def repeat_history_review(self):
        if self.history_review is not None:
            self.repeat_practice(self.root, self.history_review)

    def open_auto_result(self):
        selected = self.auto_list.curselection()
        if selected:
            item = self.auto_items[selected[0]]
            self.view_practice(self.root,item['folder'],item['report'])

    def show_camera_settings(self):
        if self.settings_window is None or not self.settings_window.winfo_exists():
            self.settings_window = CameraSettings(self)
        self.settings_window.lift()

    @staticmethod
    def preferred_resolution(index):
        prefs = read_json_object(DATA.parent / 'camera-settings.json')
        sizes = prefs.get('resolutions')
        # Older versions stored a single preference for the default camera.
        size = sizes.get(str(index)) if isinstance(sizes, dict) else None
        if size is None and index == 0:
            size = prefs.get('resolution')
        return size if isinstance(size, str) and size in RESOLUTIONS else AUTO

    def camera_defaults(self, index):
        prefs = read_json_object(DATA.parent / 'camera-settings.json')
        stored = prefs.get('controls')
        device = stored.get(str(index)) if isinstance(stored, dict) else None
        defaults = {}
        if isinstance(device, dict):
            for name, backend in CAMERA_BACKENDS.items():
                values = device.get(name)
                if isinstance(values, dict):
                    defaults[backend] = {
                        key: value for key, value in values.items()
                        if key in CONTROLS and type(value) in (float, int)
                        and abs(value) <= 100000 and math.isfinite(value)
                    }
        return defaults

    def save_camera_defaults(self):
        camera = self.cap
        if camera is None or self.frame is None or camera.active_backend not in CAMERA_BACKENDS.values():
            raise ValueError('请等摄像头连接完成后再保存默认参数。')
        index = str(camera.index)
        name = next(name for name, code in CAMERA_BACKENDS.items() if code == camera.active_backend)
        path = DATA.parent / 'camera-settings.json'
        prefs = read_json_object(path)
        all_controls = prefs.get('controls')
        if not isinstance(all_controls, dict):
            all_controls = {}
        device = all_controls.get(index)
        if not isinstance(device, dict):
            device = {}
        device[name] = camera.overrides.copy()
        all_controls[index] = device
        prefs['controls'] = all_controls
        prefs['preferred_camera'] = camera.index
        enabled = prefs.get('manual_defaults')
        if not isinstance(enabled, dict):
            enabled = {}
        selection = enabled.get(index)
        if not isinstance(selection, dict):
            selection = {}
        selection[name] = bool(camera.overrides)
        enabled[index] = selection
        prefs['manual_defaults'] = enabled
        write_json_atomic(path, prefs)

    def open_cam(self, *, resolution=None, automatic_controls=False, reprobe=False):
        if self.writer is not None:
            self.status.set('请先停止录像，再连接或重试摄像头。')
            return
        try:
            index=int(self.cam.get())
            if index < 0:
                raise ValueError('请填写非负数摄像头编号')
            chosen = resolution or self.preferred_resolution(index)
            if chosen not in RESOLUTIONS:
                raise ValueError('请选择可用的分辨率')
            controls = {}
            if not automatic_controls:
                prefs = read_json_object(DATA.parent / 'camera-settings.json')
                enabled = prefs.get('manual_defaults')
                selection = enabled.get(str(index)) if isinstance(enabled, dict) else None
                if isinstance(selection, dict):
                    controls = {code: values for code, values in self.camera_defaults(index).items()
                                if any(code == backend and selection.get(name) is True
                                       for name, backend in CAMERA_BACKENDS.items())}
            if (not automatic_controls and self.cap and getattr(self.cap, 'index', None) == index
                    and self.cap.active_backend is not None):
                controls[self.cap.active_backend] = self.cap.overrides
            if self.cap and not self.cap.close(timeout=0.25):
                raise ValueError('正在释放旧设备，请稍后重试')
            self.frame=None;self.frame_time=None
            self.clear_camera_tracking()
            mode = self.backend.get()
            backend, fallback = choose_backend(mode, CAMERA_BACKENDS)
            self.camera_mode_key = f'{index}/{mode}/{chosen}'
            self.camera_save_preference = resolution is not None or RESOLUTIONS[chosen] is not None
            prefs = read_json_object(DATA.parent / 'camera-settings.json')
            stored_modes = prefs.get('stream_modes')
            candidates = (stored_modes.items() if isinstance(stored_modes, dict) else ())
            known = {key: item for key,item in candidates
                     if key.startswith(f'{index}/{mode}/') and isinstance(item, dict)
                     and item.get('backend') in CAMERA_BACKENDS.values()
                     and item.get('backend') in (backend, fallback)
                     and all(type(item.get(axis)) is int and 1 <= item[axis] <= 16384
                             for axis in ('width','height'))}
            cached = known.get(self.camera_mode_key) if not reprobe and chosen != NATIVE else None
            requested = RESOLUTIONS[chosen]
            if cached and requested and (cached['width'], cached['height']) != requested:
                cached = None
            fallback_mode = next((item for key,item in reversed(known.items())
                                  if key != self.camera_mode_key), None)
            probe = reprobe or (resolution is not None and requested is not None)
            self.last_control_result = None
            self.camera_error = ''
            self.camera_startup_shown = False
            self.cap = Camera(index, backend, fallback_backend=fallback,
                              resolution=chosen, initial_controls=controls,
                              automatic_controls=automatic_controls, cached_mode=cached,
                              fallback_mode=fallback_mode, probe_resolution=probe,
                              use_system_picture=not automatic_controls)
            self.camera_panel.configure(text='摄像头取景')
            self.preview.configure(image='', text=('正在检测所选档位…' if probe and not cached
                                                   else '正在连接摄像头…'))
            self.camera_resolution = chosen
            return True
        except Exception as e:
            messagebox.showerror('摄像头',str(e))
            return False

    def remember_camera_mode(self, size):
        if not self.camera_mode_key:
            return
        mode = getattr(self.cap, 'stream_mode', None)
        index, backend, chosen = self.camera_mode_key.split('/', 2)
        effective = chosen
        requested = RESOLUTIONS[chosen]
        if requested and requested != size:
            effective = next((label for label, dimensions in RESOLUTIONS.items() if dimensions == size), NATIVE)
            self.status.set(f'所选分辨率未生效，已回退到 {size[0]} × {size[1]}。')
        self.camera_resolution = effective
        path = DATA.parent / 'camera-settings.json'
        try:
            prefs = read_json_object(path)
            changed = False
            if isinstance(mode, dict) and effective != NATIVE:
                modes = prefs.get('stream_modes')
                if not isinstance(modes, dict):
                    modes = {}
                key = f'{index}/{backend}/{effective}'
                if modes.get(key) != mode:
                    modes[key] = mode
                    prefs['stream_modes'] = modes
                    changed = True
            if self.camera_save_preference:
                sizes = prefs.get('resolutions')
                if not isinstance(sizes, dict):
                    sizes = {}
                if sizes.get(index) != effective:
                    sizes[index] = effective
                    prefs['resolutions'] = sizes
                    changed = True
                if index == '0' and prefs.get('resolution') != effective:
                    prefs['resolution'] = effective
                    changed = True
            if changed:
                write_json_atomic(path, prefs)
        except OSError:
            self.status.set('摄像头已连接，未能保存取景档位。')

    def change_rotation(self):
        if self.writer is not None or self.busy:
            self.rotation.set(self.rotate_preview)
            self.status.set('请先结束录像或点评，再旋转画面。')
            return
        self.rotate_preview = self.rotation.get()
        self.reset_writing_area()
        self.frame = None
        self.frame_time = None
        self.status.set('画面方向已调整，请重新框选书写区。')

    def close_camera(self):
        if self.writer is not None:
            self.status.set('请先停止录像，再关闭摄像头。')
            return
        if self.cap and not self.cap.close(timeout=0.25):
            self.preview.configure(image='', text='正在释放摄像头，请稍后重试。')
            return
        self.cap = None
        self.frame = None
        self.frame_time = None
        self.reset_writing_area()
        self.stop_auto()
        self.camera_panel.configure(text='摄像头取景')
        self.preview.configure(image='',text='摄像头已关闭')

    def recapture_glyph(self):
        # Freeze one camera frame. This is a one-off correction, independent
        # of the persistent writing area and the automatic reference timer.
        entry = self.active_numbered_entry()
        if not self.live_enabled or self.writer is not None or (self.busy and not self.live_review_active):
            self.status.set('请在实时临写时框取单字。')
            return
        if entry and not entry['ref_id']:
            self.status.set('此字位仅供查看，请先切换到可临摹字位。')
            return
        if self.frame is None or time.monotonic()-self.frame_time > 1:
            self.status.set('等待摄像头更新，请移开手和笔再框取。')
            return
        if self.roi_window is not None:
            self.roi_window.lift()
            return
        snapshot = self.frame.copy()
        epoch = self.live_epoch

        def selected(x, y, w, h):
            if (epoch is not self.live_epoch or not self.live_enabled
                    or entry is not self.active_numbered_entry()):
                self.status.set('临写已停止或已换字，本次框选已取消。')
                return
            crop = snapshot[y:y+h,x:x+w].copy()
            if min(w,h) < 24:
                return '选框太小，请重新框住完整单字。'
            density = ink_density(crop)
            ink = density >= .25
            if not .015 <= ink.mean() <= .7 or np.mean((hand_color(crop) != 0) & (density > .12) & (density < .5)) > .12:
                return '未找到清晰单字。请重新框选，或取消后移开手和笔再试。'
            clipped = clipped_edges(ink)
            if clipped:
                return f"笔画可能被截断，请向{'、'.join(clipped)}侧扩大选框后确认。"
            if self.live_review_active:
                self.cancel_live_review()
            # Keep pending copies at other positions when correcting one glyph.
            for pending in list(self.live_pending):
                px, py, pw, ph = pending[2]['glyph_bbox_xywh']
                if x <= px+pw/2 < x+w and y <= py+ph/2 < y+h:
                    self.live_pending.remove(pending)
            self.live_tracker.reset(keep_sheet=True)
            self.live_result = None
            self.manual_preview_box = (x,y,w,h)
            self.last_capture_box = (time.monotonic(), self.manual_preview_box)
            self.auto_cancel = threading.Event()
            cleaned = recognition_tones(crop, np.ones(ink.shape, dtype=bool), density=density)
            self.submit_auto(cleaned, tracking={'source':'manual_crop', 'finish_event':'manual_glyph',
                             'glyph_bbox_xywh':(x,y,w,h), 'camera_size_wh':snapshot.shape[1::-1]}, capture_source=crop)

        self.choose_roi(snapshot, '框取本字 · 只选一个字，四周留白后确认', selected)
        self.recapture_window = self.roi_window
        if self.recapture_window is not None:
            self.update_reference_timer()

    def select_roi(self):
        if self.frame is None or self.writer is not None or self.busy:return
        def selected(x, y, w, h):
            self.roi = (x, y, w, h)
            self.reset_paper_zoom()
            self.live_tracker.reset()
            self.live_result = None
            self.live_pending.clear()
            self.status.set('书写区已设置；可点击「识字并对照」。')
        self.choose_roi(self.frame, '框选书写区 · 可框住整块书写垫', selected)

    def choose_roi(self, image, title, on_selected):
        if self.camera_zoom_pending:
            self.status.set('正在调整变焦，请等画面稳定后再框选。')
            return
        if self.roi_window is not None:
            self.roi_window.lift()
            return
        def finished(bounds):
            if bounds is not None:
                try:
                    problem = on_selected(*bounds)
                except (ValueError, OSError, cv2.error) as error:
                    problem = str(error) or '无法处理选区，请重新框选。'
                if problem:
                    return problem
            self.recapture_window = self.roi_window = None
        self.roi_window = pick_roi(self.root, image, title, finished)
    def crop(self, *, region=None):
        region = region or self.roi or self.paper_area
        if self.frame is None or region is None or time.monotonic()-self.frame_time>1:
            raise ValueError('请先让纸张进入取景画面，或框选书写区。')
        x,y,w,h=region
        return self.frame[y:y+h,x:x+w].copy()
    def load_ref(self):
        if self.busy or self.writer is not None:return
        p=filedialog.askopenfilename(filetypes=[('Images','*.png *.jpg *.jpeg *.bmp'),('All','*.*')])
        if p:
            try:
                self.leave_history_review()
                self.reference=read_image(p);self.reference_meta={'original_sha256':hashlib.sha256(Path(p).read_bytes()).hexdigest()};self.show(self.refview,resize(self.reference,240));self.status.set('参考图已导入；请确认是同一汉字的单字裁剪。')
            except Exception as e:messagebox.showerror('参考图',str(e))
    def open_windows_camera(self):
        if self.writer is not None or self.busy:
            return
        try:
            if self.cap and not self.cap.close(timeout=0.25):
                self.status.set('正在释放摄像头，请稍后再点击。')
                return
            self.close_camera()
            folder = camera_roll()
            previous = photo_snapshot(folder)
            launch_camera()
            self.windows_photo_request = (folder, previous)
            self.status.set('在 Windows 相机中按快门，然后返回并点击「导入本次照片」。')
        except (OSError, ValueError) as error:
            messagebox.showerror('Windows 相机', str(error), parent=self.root)

    def import_windows_photo(self):
        if self.writer is not None or self.busy:
            return
        if self.windows_photo_request is None:
            messagebox.showinfo('照片导入','请先点击「用 Windows 相机拍照」。',parent=self.root)
            return
        folder, previous = self.windows_photo_request
        try:
            photos = new_photos(folder, previous)
            if len(photos) == 1:
                path = photos[0]
                if not messagebox.askyesno('确认照片', f'使用这次拍摄的 {path.name}？', parent=self.root):
                    return
            else:
                if not photos:
                    self.status.set('相机胶卷中没有发现新照片。可以手动选择刚拍的文件。')
                path = filedialog.askopenfilename(
                    parent=self.root, initialdir=str(folder) if folder.is_dir() else None,
                    filetypes=[('Photos','*.jpg *.jpeg *.png *.bmp')],
                )
                if not path:
                    return
            final = read_image(path)
            if self.rotate_preview:
                final = cv2.rotate(final, cv2.ROTATE_180)
            def selected(x, y, w, h):
                self.use_imported_photo(final[y:y+h, x:x+w])
                self.windows_photo_request = None
            self.choose_roi(final, '框选习作单字', selected)
        except (OSError, ValueError, cv2.error) as error:
            messagebox.showerror('照片导入',str(error),parent=self.root)

    def use_imported_photo(self, final):
        self.leave_history_review()
        self.freeze_capture_target()
        folder = DATA/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
        folder.mkdir(parents=True)
        self.final = final.copy()
        self.frames = []
        self.folder = folder
        self.show_study_image(self.finalview,self.final,275)
        self.status.set('已导入静态习作；可以开始 AI 点评。')

    def load_final(self):
        if self.busy or self.writer is not None:return
        p=filedialog.askopenfilename(filetypes=[('Images','*.png *.jpg *.jpeg *.bmp')])
        if not p:return
        try:
            self.use_imported_photo(read_image(p))
        except (ValueError, OSError, cv2.error) as error:
            messagebox.showerror('习作',str(error),parent=self.root)

    def crop_reference(self):
        if self.busy or self.writer is not None:
            return
        filename = filedialog.askopenfilename(filetypes=[('Images','*.png *.jpg *.jpeg *.bmp')])
        if not filename:
            return
        try:
            original = read_image(filename)
            def selected(x, y, w, h):
                self.leave_history_review()
                self.reference = original[y:y+h, x:x+w].copy()
                self.reference_meta = {
                    'bbox': (x, y, w, h),
                    'original_sha256': hashlib.sha256(Path(filename).read_bytes()).hexdigest(),
                }
                self.show(self.refview, resize(self.reference, 240))
                self.status.set('已从原页裁出参考字。入库时请填写版本、页码及来源。')
            self.choose_roi(original, '裁剪原帖单字', selected)
        except Exception as error:
            messagebox.showerror('整页裁字', str(error))

    def add_ref(self):
        if self.busy or self.writer is not None or self.reference is None:return
        if not messagebox.askyesno('确认入库','确认所选图与当前目标字、帖本相符，且你有权使用该图？'):
            return
        edition=simpledialog.askstring('图版','填写版本或出版信息')
        page=simpledialog.askstring('页码','填写原页页码或图版号')
        if not edition or not page:
            return
        try:
            rid=self.library.add(self.work.get(),self.char.get().strip(),self.source.get(),self.reference, edition=edition, page_label=page, license_status='user_attested', **self.reference_meta);self.status.set('参考已入库（用户确认来源及同字） '+rid)
        except Exception as e:messagebox.showerror('参考入库',str(e))
    def find_ref(self):
        if self.busy or self.writer is not None:return
        rows=self.library.find(self.work.get(),self.char.get().strip())
        if not rows:messagebox.showinfo('字库','没有对应帖本及目标字的参考');return
        win=tk.Toplevel(self.root);win.title('选择同字参考');box=tk.Listbox(win,width=65);box.pack(fill='both',expand=True)
        for rid,source in rows:box.insert('end',source+' | '+rid[:8])
        def choose():
            if not box.curselection() or self.busy or self.writer is not None:return
            try:
                ref_id = rows[box.curselection()[0]][0]
                self.use_library_reference(ref_id)
                win.destroy()
            except Exception as e:messagebox.showerror('字库',str(e))
        ttk.Button(win,text='使用选中参考',command=choose).pack()
    def use_library_reference(self, ref_id):
        self.leave_history_review()
        work = self.work.get()
        if numbered_index(self.library.root, work).is_file():
            entries = read_numbered_entries(self.library, work)
            entry = next((entry for entry in entries if entry.get('ref_id') == ref_id
                          and entry.get('native_source_preview')), None)
            if entry is not None:
                reference, original, source = load_glyph(self.library, entry)
                self.numbered_entries = {row['number']: row for row in entries}
                self.use_numbered_glyph(entry, reference, original, source)
                return
        self.reference, source = self.library.load(ref_id)
        self.reference_meta = {}
        self.source.set(source)
        self.show(self.refview, resize(self.reference, 240))

    def open_history(self, *, all_records=False):
        character = self.char.get().strip()
        if not all_records and len(character) != 1:
            messagebox.showinfo('同字历史','请先填写一个目标字')
            return
        rows = practice_history(DATA) if all_records else practice_history(DATA, self.work.get(), character)
        if not rows:
            messagebox.showinfo('练习历史','暂无符合条件的练习记录')
            return
        window = tk.Toplevel(self.root)
        window.title('练习历史' if all_records else '同字练习历史')
        filter_bar = ttk.Frame(window, padding=6)
        filter_bar.pack(fill='x')
        ttk.Label(filter_bar, text='练习日期（YYYY-MM-DD，留空查看全部）').pack(side='left')
        date_value = tk.StringVar()
        ttk.Entry(filter_bar, textvariable=date_value, width=14).pack(side='left', padx=4)
        history_list = ttk.Frame(window)
        history_list.pack(fill='both', expand=True)
        scrollbar = ttk.Scrollbar(history_list, orient='vertical')
        scrollbar.pack(side='right', fill='y')
        entries = tk.Listbox(history_list, width=90, selectmode='extended',
                             yscrollcommand=scrollbar.set)
        entries.pack(side='left', fill='both', expand=True)
        scrollbar.configure(command=entries.yview)
        all_rows = rows

        def refresh():
            nonlocal rows
            query = date_value.get().strip()
            try:
                if query:
                    query = date.fromisoformat(query).isoformat()
            except ValueError:
                messagebox.showinfo('练习日期','请按 YYYY-MM-DD 输入日期。',parent=window)
                return
            rows = [row for row in all_rows if not query or
                    row[0][:10] == query or row[0][:8] == query.replace('-', '')]
            entries.delete(0,'end')
            for created, _, report in rows:
                status = {
                    'CAPTURED': '已保存习作',
                    'CANCELLED': '点评已取消',
                    'MODEL_REPORT_VALIDATED': '已有点评',
                    'LIVE_GLYPH_UNCONFIRMED': '检查截字' if report.get('capture_gap') else '识字待确认',
                    'MODEL_FAILED': '点评未完成',
                    'QUALITY_REJECTED': '图像需重拍',
                }.get(report.get('status'), '查看记录')
                entries.insert('end', f"{created}  {report['work']} · {report['character']}  "
                                      f"{status}  {report.get('reference_source','')}")
            if rows:
                entries.selection_set(0)

        ttk.Button(filter_bar, text='筛选', command=refresh).pack(side='left')

        def summarize():
            from .practice_review import write_review
            if not rows:
                messagebox.showinfo('临写总结','当前筛选范围内没有记录。',parent=window)
                return
            try:
                path = write_review(rows, DATA.parent.parent / 'reports')
                self.open_local_file(path)
            except OSError as error:
                messagebox.showerror('临写总结',str(error),parent=window)

        ttk.Button(filter_bar, text='临写总结与叠图', command=summarize).pack(side='left',padx=8)
        refresh()
        def open_selected():
            selected = entries.curselection()
            if selected:
                self.open_local_file(rows[selected[0]][1])
        def compare_selected():
            selected = entries.curselection()
            if len(selected) != 2:
                messagebox.showinfo('比较', '按 Ctrl 选择两次临写。', parent=window)
                return
            newer, older = (rows[index][2] for index in selected)
            changes = compare_reports(older, newer)
            if not changes:
                messagebox.showinfo('比较','两次临写需使用相同原帖裁图与算法版本。',parent=window)
                return
            rows_text = '\n'.join(f'{label} {value:+.4f}' for label,value in changes.items())
            messagebox.showinfo('测量变化','新一次减去旧一次的字形测量值。\n'+rows_text,parent=window)

        def view_report():
            selected = entries.curselection()
            if len(selected) != 1:
                messagebox.showinfo('复盘','请选择一条练习记录。',parent=window)
                return
            _, folder, report = rows[selected[0]]
            if self.open_inline_history(folder, report):
                self.root.lift()

        entries.bind('<Double-Button-1>', lambda _: view_report())
        ttk.Button(window, text='查看习作、叠图和点评', command=view_report).pack()
        ttk.Button(window, text='打开选中的报告目录', command=open_selected).pack()
        ttk.Button(window, text='比较两次同字临写', command=compare_selected).pack()

        def save_feedback(role):
            selected = entries.curselection()
            if len(selected) != 1:
                messagebox.showinfo('反馈','请选中一条练习报告。',parent=window)
                return
            note = simpledialog.askstring('反馈','填写有用之处、需要纠正的地方或老师建议',parent=window)
            if not note or not note.strip():
                return
            try:
                add_feedback(DATA, rows[selected[0]][1], role, note)
            except (OSError, ValueError, sqlite3.Error) as error:
                messagebox.showerror('反馈',str(error),parent=window)
                return
            self.status.set('反馈已单独保存，原点评保留。')

        ttk.Button(window, text='添加自评', command=lambda:save_feedback('learner')).pack()
        ttk.Button(window, text='添加老师反馈', command=lambda:save_feedback('teacher')).pack()

    @staticmethod
    def practice_review_assets(folder):
        root = folder.resolve()

        def find(*names):
            return next((path for name in names if (path := folder / name).is_file()
                         and path.resolve().is_relative_to(root)), None)

        overlay = find('comparison.jpg', 'overlay.jpg', 'target-preview.jpg')
        heading = ('目标字预览 · 不计分' if overlay and overlay.name == 'target-preview.jpg'
                   else '同字叠图')
        return find('reference-original.jpg', 'reference.jpg'), find('practice.png', 'final.jpg'), overlay, heading

    def view_practice(self, parent, folder, report):
        window = tk.Toplevel(parent)
        window.title(f"{report['work']} · {report['character']} · 练习复盘")
        panel = ttk.Frame(window, padding=10)
        panel.pack(fill='both', expand=True)
        reference, practice, overlay, heading = self.practice_review_assets(folder)
        for index, (path, caption) in enumerate(((practice, '习作'), (reference, '原帖'), (overlay, heading))):
            cell = ttk.Frame(panel)
            cell.grid(row=0, column=index, padx=6, sticky='n')
            ttk.Label(cell, text=caption).pack()
            thumbnail = ttk.Label(cell, text='无图片')
            thumbnail.pack()
            if path is not None:
                try:
                    self.show(thumbnail, resize(read_image(path), 185))
                except (ValueError, OSError, cv2.error):
                    thumbnail.configure(text='无法读取')
        text_frame = ttk.Frame(window, padding=10)
        text_frame.pack(fill='both', expand=True)
        scrollbar = ttk.Scrollbar(text_frame)
        scrollbar.pack(side='right', fill='y')
        text = tk.Text(text_frame, width=65, height=15, wrap='word', padx=10, pady=8,
                       yscrollcommand=scrollbar.set)
        style_report(text)
        scrollbar.configure(command=text.yview)
        text.pack(side='left', fill='both', expand=True)
        self.render_report(text, report)
        self.render_practice_feedback(text, folder)
        text.configure(state='disabled')
        video = self.practice_video(folder)
        if video:
            ttk.Button(window, text='回放录像', command=lambda:self.open_local_file(video)).pack(pady=8)
        if type(report.get('reference_number')) is int:
            ttk.Button(window, text='复练此字',
                       command=lambda: self.repeat_practice(window, report)).pack(pady=(4, 8))
        return window

    @staticmethod
    def practice_video(folder):
        session = folder.parent.parent if folder.parent.name == 'attempts' else folder
        video = session / 'practice.avi'
        if video.is_file() and video.resolve().is_relative_to(DATA.resolve()):
            return video

    def render_practice_feedback(self, text, folder):
        try:
            feedback = list_feedback(DATA, folder)
        except (OSError, ValueError, sqlite3.Error):
            feedback = []
        if feedback:
            text.insert('end','\n\n人工反馈\n')
            for role, note, created in feedback:
                label = '老师' if role == 'teacher' else '自评'
                text.insert('end',f'{label} · {created[:10]}\n{note}\n\n')

    def repeat_practice(self, window, report):
        if self.live_enabled or self.busy or self.writer is not None:
            messagebox.showinfo('复练此字', '请先停止实时临写、录像或点评。', parent=window)
            return
        try:
            entries = read_numbered_entries(self.library, report['work'])
            indexed = {entry['number']: entry for entry in entries}
            entry = indexed.get(report['reference_number'])
            saved_id = report.get('reference_id')
            if (not entry or entry['character'] != report['character']
                    or (saved_id and entry.get('ref_id') != saved_id)):
                raise ValueError('当前字库找不到这次练习对应的原帖字位。历史图片仍可查看。')
            reference, original, source = load_position(self.library, entry)
        except (OSError, ValueError, cv2.error) as error:
            messagebox.showinfo('复练此字', str(error), parent=window)
            return
        self.numbered_entries = indexed
        self.use_numbered_glyph(entry, reference, original, source)
        if window is not self.root:
            window.destroy()
        self.root.lift()

    def open_local_file(self, path):
        try:
            open_local(path)
        except OSError as error:
            messagebox.showerror('无法打开文件或目录', str(error), parent=self.root)

    def open_folder(self):
        import os
        if self.folder and self.folder.exists():self.open_local_file(self.folder)
    def show(self,label,img):
        if isinstance(label, ImageView):
            label.display(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
            return
        photo=ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img,cv2.COLOR_BGR2RGB)));label.configure(image=photo,text='');label.image=photo
    def show_study_image(self,label,img,limit):
        if isinstance(label, ImageView):
            label.display(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)), limit)
            return
        height,width = img.shape[:2]
        scale = limit / max(height,width)
        if scale > 1:
            adjusted = cv2.resize(img,(round(width*scale),round(height*scale)),interpolation=cv2.INTER_CUBIC)
        else:
            adjusted = resize(img,limit)
        self.show(label,adjusted)

    def change_work(self, _event=None):
        self.leave_history_review()
        self.stop_auto()
        self.numbered_entries.clear()
        self.numbered_entry = self.numbered_reference = self.numbered_target = None
        self.numbered_aspect = None
        self.held_overlay = None
        self.overlay_hold_until = 0.0
        self.reference = None
        self.reference_meta = {}
        self.char.set('')
        self.source.set('')
        self.reference_caption.set('')
        self.auto_items.clear()
        self.auto_list.delete(0, 'end')
        self.current_report = None
        self.output.delete('1.0', 'end')
        for widget, message in ((self.refview, '请选择本帖原字'),
                                (self.finalview, '等待习作'),
                                (self.overlayview, '等待同字对照')):
            widget.configure(image='', text=message)
            widget.image = None
        for button in (self.previous_reference_button, self.next_reference_button):
            button.configure(state='disabled')
        self.reset_reference_timer()
        self.status.set(f'已切换到《{self.work.get()}》。')

    def choose_numbered_glyph(self):
        if self.writer is not None or self.busy:
            return
        self.stop_auto()
        try:
            entries = read_numbered_entries(self.library,self.work.get())
        except (OSError, ValueError) as error:
            messagebox.showerror('选原帖字', str(error), parent=self.root)
            return
        self.numbered_entries = {entry['number']: entry for entry in entries}
        open_numbered_picker(self.root,self.library,self.use_numbered_glyph,entries=entries,work=self.work.get())

    def use_numbered_glyph(self, entry, reference, original, source, *, keep_live=False):
        self.leave_history_review()
        self.overlay_heading.configure(text='同字叠图')
        if keep_live and self.live_enabled:
            self.arm_live(restart_timer=False)
        else:
            self.stop_auto()
        self.live_preview_count = None
        self.overlay_hold_until = 0.0
        self.held_overlay = None
        self.live_capture_visible = False
        self.work.set(entry['work'])
        self.char.set(entry['character'] or '')
        self.source.set(f"#{entry['number']:04d} · {source}")
        self.reference = reference
        self.numbered_aspect = None
        self.numbered_base = 0
        self.numbered_marks = ()
        self.numbered_sides = False
        if isinstance(reference,np.ndarray):
            from .comparison import ink_mask
            try:
                mask = ink_mask(reference, character=entry.get("character"), reference=True)
                self.numbered_marks = SettledGlyphDetector.side_marks(mask)
                self.numbered_base = SettledGlyphDetector.base_span(mask)
                h,w = mask.shape
                self.numbered_aspect = w/h
                self.numbered_sides = w/h >= .78 and SettledGlyphDetector.has_separate_sides(mask)
            except ValueError:
                pass
        self.reference_meta = {}
        self.numbered_reference = reference
        self.numbered_original = original
        self.numbered_entry = entry
        self.numbered_target = (entry['work'],self.char.get(),self.source.get())
        if entry.get('native_source_preview'):
            self.show_study_image(self.refview, original, min(245, max(original.shape[:2])))
        elif isinstance(reference, np.ndarray):
            shown = center_original(original, reference, character=entry.get("character"))
            method = entry.get('crop_method')
            native_preview = method and method not in (QINLI_CROP_METHOD, TEXTURED_RUBBING_METHOD)
            limit = min(245, max(shown.shape[:2])) if native_preview else 245
            self.show_study_image(self.refview, shown, limit)
        else:
            self.show_study_image(self.refview, original, 245)
        review_tag = " · 原图临写，不计分" if reference is None else ""
        self.reference_caption.set(f"{entry.get('edition', '故宫本')} #{entry['number']:04d} · {reference_page_label(entry)} · {entry['position']}{review_tag}")
        self.auto_list.delete(0,'end')
        self.auto_items = []
        self.current_report = None
        for widget,text in ((self.finalview,'等待本字习作'),(self.overlayview,'等待本字对照')):
            widget.configure(image='',text=text)
            widget.image = None
        self.output.delete('1.0','end')
        message = ('已选定原字。实时临写未开启；可点击「开启实时临写」，或手动识字、录像。' if reference is not None
                   else '此字位尚不可评分，仍可查看原拓或继续切换。')
        if self.live_enabled:
            message = ('已换字。实时临写仍开启，露出纸面后再落笔。' if reference is not None
                       else '实时临写仍开启。此字位仅供查看，换至可评分字位后继续。')
        self.status.set(message)
        self.output.insert('end',message)
        for button, direction in ((self.previous_reference_button, -1),
                                  (self.next_reference_button, 1)):
            button.configure(state='normal' if self.adjacent_reference(direction) else 'disabled')
        self.reset_reference_timer()

    def active_numbered_entry(self):
        if (self.numbered_entry is not None and self.reference is self.numbered_reference
                and (self.work.get(),self.char.get().strip(),self.source.get()) == self.numbered_target):
            return self.numbered_entry
        return None

    def selected_numbered_entry(self):
        entry = self.active_numbered_entry()
        return entry if entry and entry['ref_id'] else None

    def adjacent_reference(self, direction):
        if self.numbered_entry is None:
            return None
        current = self.numbered_entry['number']
        complete_sequence = browse_all_positions(self.numbered_entry['work'])
        numbers = (number for number, entry in self.numbered_entries.items()
                   if (number - current) * direction > 0 and (complete_sequence or entry.get('ref_id')))
        nearest = min(numbers, key=lambda number: abs(number - current), default=None)
        return self.numbered_entries.get(nearest)

    def bind_reference_keys(self):
        # Give unmodified page keys priority over Text/Listbox scrolling.
        tag = 'ReferenceNavigation'

        def bind_mapped(event):
            widget = event.widget
            tags = widget.bindtags()
            if tag not in tags and widget.winfo_toplevel() is self.root:
                widget.bindtags((tag, *tags))

        self.root.bind('<Map>', bind_mapped, add='+')
        for key in ('Prior', 'Next', 'KP_Prior', 'KP_Next', 'Up', 'Down', 'KP_Up', 'KP_Down'):
            self.root.bind_class(tag, f'<KeyPress-{key}>', self.step_reference_from_key)
            # Let Tk resolve modifier keys and lock states on each platform.
            for modifier in ('Shift', 'Control', 'Alt'):
                self.root.bind_class(tag, f'<{modifier}-KeyPress-{key}>', lambda _: None)

    def step_reference_from_key(self, event):
        if self.root.tk.call('grab', 'current', self.root) or self.reference_duration.instate(['pressed']):
            return
        if (event.keysym in ('Up', 'Down', 'KP_Up', 'KP_Down')
                and isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Listbox))):
            return
        if self.numbered_entry is None:
            self.status.set('请先点击「选原帖字」，再用 PgUp / PgDn 或 ↑ / ↓ 换字。')
            return
        previous = event.keysym in ('Prior', 'KP_Prior', 'Up', 'KP_Up')
        button = self.previous_reference_button if previous else self.next_reference_button
        if button.instate(['disabled']):
            self.status.set('已到拓本首字。' if previous else '已到拓本末字。')
        else:
            button.invoke()
        return 'break'

    def step_reference(self, direction, *, timed=False):
        force_live = timed and self.live_enabled
        blocking_job = self.busy and not (self.live_enabled and self.live_review_active)
        if self.writer is not None or (not force_live and (blocking_job or self.root.grab_current() is not None)):
            self.status.set('请在当前录像、点评或弹窗结束后换字。')
            return
        if self.numbered_entry is None:
            return
        entry = self.adjacent_reference(direction)
        if entry is None:
            self.reference_auto_enabled.set(False)
            self.reset_reference_timer()
            self.status.set('已到拓本首字或末字。')
            return
        try:
            loader = load_position if not entry.get("ref_id") else load_glyph
            reference, original, source = loader(self.library, entry)
        except (OSError, ValueError, cv2.error) as error:
            self.reference_auto_enabled.set(False)
            self.reset_reference_timer()
            self.status.set(f'无法打开拓本字位：{error}')
            return
        self.use_numbered_glyph(entry,reference,original,source,keep_live=True)

    def reset_reference_timer(self):
        self.reference_timer_paused = False
        self.manual_recapture_at = None
        seconds = int(self.reference_interval.get().split()[0]) if self.reference_auto_enabled.get() else 0
        self.reference_timer.reset(seconds,time.monotonic())
        self.update_reference_timer()

    def update_reference_timer(self):
        if getattr(self, 'history_review', None) is not None:
            return
        if getattr(self, "reference_timer_paused", False):
            return
        if not self.reference_auto_enabled.get() or self.active_numbered_entry() is None:
            if self.reference_countdown.get():
                self.reference_countdown.set('')
            return
        now = time.monotonic()
        if self.recapture_window is not None or self.manual_live_review:
            if self.manual_recapture_at is None:
                self.manual_recapture_at = now
            self.reference_countdown.set('框取复核中 · 已暂停')
            return
        if self.manual_recapture_at is not None:
            # Keep even a last-second retry visible before advancing.
            remaining = max(5, self.reference_timer.update(self.manual_recapture_at))
            self.reference_timer.reset(remaining, now)
            self.manual_recapture_at = None
        remaining = self.reference_timer.update(now)
        if remaining <= 0:
            # A live deadline takes priority over tracking, pending crops,
            # the overlay hold, modal controls and all live model work.
            if self.writer is None and (self.live_enabled or (
                    not self.reference_duration.instate(['pressed'])
                    and self.root.grab_current() is None and self.pending_page is None
                    and not self.busy)):
                self.step_reference(1, timed=True)
                return
        time_left = f'剩余 {math.ceil(round(remaining, 6))} 秒'
        if time_left != self.reference_countdown.get():
            self.reference_countdown.set(time_left)

    def stop_and_analyze(self):
        if self.writer is None:
            self.status.set('请先框选书写区并点击「录制书写」。')
            return
        self.stop()
        if self.final is not None:
            self.analyze()

    def freeze_capture_target(self):
        character = self.char.get().strip()
        entry = self.active_numbered_entry()
        if entry is not None and not entry['ref_id']:
            raise ValueError('此字位尚不可评分，请切换到可临摹字位。')
        if len(character) != 1:
            raise ValueError('请先填写一个目标字')
        if self.reference is not None and self.reference is getattr(self,'numbered_reference',None):
            if (self.work.get(),character,self.source.get()) != self.numbered_target:
                raise ValueError('目标与已选原帖字不一致，请重新选择拓本字。')
        self.capture_target = {
            'work': self.work.get(), 'character': character, 'source': self.source.get(),
            'selected_reference': self.reference,
            'original_reference': getattr(self,'numbered_original',None) if entry else None,
            'reference': None if self.reference is None else self.reference.copy(),
        }

    def start(self):
        if self.writer is not None or self.busy:return
        if self.camera_zoom_pending:
            self.status.set('正在调整变焦，请等画面稳定后再录像。')
            return
        try:
            self.leave_history_review()
            img=self.crop(); self.freeze_capture_target(); self.stop_auto(); self.folder=DATA/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]);self.folder.mkdir(parents=True)
            h,w=img.shape[:2];self.video_size=(w-w%2,h-h%2)
            self.writer=cv2.VideoWriter(str(self.folder/'practice.avi'),cv2.VideoWriter_fourcc(*'MJPG'),10,self.video_size)
            if not self.writer.isOpened():self.writer.release();self.writer=None;raise ValueError('录像编码器无法启动')
            self.frames=[];self.final=None;self.finalview.configure(image='',text='正在录制');self.started=time.monotonic();self.next_video=0;self.last_sample=-2;self.frame_times=[];self.status.set('正在录像（最多5分钟）；写完后移开手和笔，再点击停止。')
        except Exception as e:messagebox.showerror('录像',str(e))
    def stop(self):
        if self.writer is None:return
        self.writer.release();self.writer=None
        (self.folder/'video_timestamps.json').write_text(json.dumps(self.frame_times),encoding='utf-8')
        self.check_recording()
        try:self.final=self.crop();save_image(self.folder/'final.jpg',self.final);self.show(self.finalview,resize(self.final,180));self.status.set('录像已保存。确认最终画面无手部遮挡；必要时重拍，然后开始点评。')
        except Exception as e:messagebox.showerror('最终图',str(e))
    def check_recording(self):
        folder, times, size = self.folder, list(self.frame_times), self.video_size
        def check():
            try:
                result = verify_recording(folder, times, size)
                if not result['verified_first_frame_readable']:
                    self.recording_results.put_nowait((folder, '录像无法回放，请重录。'))
            except (OSError, cv2.error):
                try:
                    self.recording_results.put_nowait((folder, '无法验证录像文件。'))
                except Full:
                    pass
            except Full:
                pass
        threading.Thread(target=check, daemon=True).start()

    def retake(self):
        if self.writer is not None or self.busy or self.folder is None:return
        self.leave_history_review()
        try:self.final=self.crop();save_image(self.folder/'final.jpg',self.final);self.show(self.finalview,resize(self.final,180));self.status.set('最终图已更新。')
        except Exception as e:messagebox.showerror('重拍',str(e))

    def camera_region(self, box):
        # A 180 degree rotation maps in both directions.
        if box and self.rotate_preview and self.frame is not None:
            x, y, w, h = box
            return self.frame.shape[1]-x-w, self.frame.shape[0]-y-h, w, h
        return box

    def paper_meter_region(self):
        if self.frame is None:
            return None
        return self.camera_region(self.roi or self.paper_preview_box or self.paper_area
                                  or self.detect_camera_paper(preview=True))

    def queue_camera_zoom(self, value):
        if self.camera_zoom_scale.instate(('disabled',)):
            return
        value = round(float(value), 3)
        if self.camera_zoom_preview_only:
            if self.camera_preview_zoom == 1 and value > 1:
                self.status.set('当前使用预览变焦。框选、识字和录像仍使用摄像头原画面。')
            self.camera_preview_zoom = value
            self.preview_time = -math.inf
        else:
            # A gesture can generate many events. Only submit the latest position.
            self.camera_zoom_target = (value, time.monotonic() + .09)

    def drag_camera_zoom(self, event):
        scale = self.camera_zoom_scale
        if not scale.instate(('disabled',)):
            minimum, maximum = float(scale.cget('from')), float(scale.cget('to'))
            left, right = scale.coords(minimum)[0], scale.coords(maximum)[0]
            if right > left:
                fraction = max(0, min(1, (event.x-left)/(right-left)))
                target = minimum + fraction*(maximum-minimum)
                self.camera_zoom_value.set(target)
                self.queue_camera_zoom(target)
        return 'break'

    def wheel_camera_zoom(self, event):
        if self.camera_zoom_scale.instate(('disabled',)):
            return 'break'
        delta = getattr(event, 'delta', 0)
        direction = {4: 1, 5: -1}.get(getattr(event, 'num', None), 0)
        if not direction and delta:
            direction = (1 if delta > 0 else -1) * max(1, abs(delta)//120)
        if direction:
            current = self.camera_zoom_value.get()
            minimum = float(self.camera_zoom_scale.cget('from'))
            limit = float(self.camera_zoom_scale.cget('to'))
            if self.camera_zoom_preview_only:
                step = .08
            else:
                step = .025 if limit == 1 else max(2, round(current*.05))
            target = max(minimum, min(limit, current+direction*step))
            self.camera_zoom_value.set(target)
            self.queue_camera_zoom(target)
        return 'break'

    def use_preview_zoom(self, value=1.0):
        self.camera_zoom_preview_only = True
        self.camera_zoom_label.configure(text='预览')
        self.camera_zoom_scale.configure(from_=1, to=MAX_PREVIEW_ZOOM)
        self.camera_zoom_value.set(value)
        self.camera_zoom_target = None
        self.queue_camera_zoom(value)

    def update_camera_zoom(self):
        scale = self.camera_zoom_scale
        if scale is None:
            return
        camera = self.cap
        changed = camera is not self.camera_zoom_camera
        if changed:
            self.camera_zoom_camera = camera
            self.camera_zoom_result = self.camera_zoom_readback = None
            self.camera_zoom_target = None
            self.camera_zoom_pending = False
            self.camera_zoom_sent = None
            self.camera_zoom_native_moved = False
            self.camera_zoom_preview_only = False
            self.camera_preview_zoom = 1.0
            self.camera_zoom_label.configure(text='变焦')
            scale.configure(from_=0, to=100)
        controls = getattr(camera, 'controls', None)
        value = controls.get('zoom', (None, None))[0] if isinstance(controls, dict) else None
        available = self.frame is not None and camera is not None
        enabled = available and self.writer is None and self.roi_window is None
        if scale.instate(('disabled',)) == enabled:
            scale.state(('!disabled',) if enabled else ('disabled',))
        result = getattr(camera, 'zoom_view_result', None)
        if (isinstance(result, tuple) and result is self.last_control_result
                and result is not self.camera_zoom_result):
            self.camera_zoom_result = result
            self.camera_zoom_pending = False
            sent, self.camera_zoom_sent = self.camera_zoom_sent, None
            if result[1]:
                self.camera_zoom_native_moved = True
            elif enabled and not self.camera_zoom_native_moved and sent is not None and sent[0] > sent[1]:
                # A zero readback may mean unsupported. Keep the user's gesture on failure.
                target = self.camera_zoom_target[0] if self.camera_zoom_target else sent[0]
                remaining = max(1, float(scale.cget('to'))-sent[1])
                fraction = max(0, min(1, (target-sent[1])/remaining))
                self.use_preview_zoom(1 + fraction*(MAX_PREVIEW_ZOOM-1))
                return
            if result[2]:
                self.status.set(result[2])
        if not enabled:
            self.camera_zoom_target = None
        if not available:
            self.camera_zoom_value.set(0)
            return
        if self.camera_zoom_preview_only:
            return
        if value is None or value < 0:
            if enabled:
                self.use_preview_zoom()
            return
        limit = float(scale.cget('to'))
        if self.camera_zoom_readback is None or value > limit or (0 < value < 1 and limit != 1):
            # The backend reports the applied value, but does not expose a range.
            scale.configure(to=1 if 0 < value < 1 else max(100, 4*value))
        self.camera_zoom_readback = value
        if self.camera_zoom_pending:
            return
        if self.camera_zoom_target is None:
            if self.camera_zoom_value.get() != value:
                self.camera_zoom_value.set(value)
            return
        target, due = self.camera_zoom_target
        if time.monotonic() >= due:
            if abs(target-value) < .001:
                self.camera_zoom_target = None
                return
            region = self.camera_region(self.roi)
            if camera.request_control(action='zoom_view', value=(target, region)):
                self.camera_zoom_pending = True
                self.camera_zoom_sent = (target, value)
                self.camera_zoom_target = None

    def reset_paper_zoom(self):
        self.paper_preview_box = None
        self.paper_preview_scan = 0.0
        self.paper_zoom_stable = 0
        self.paper_zoom_requested_box = None

    def update_paper_zoom(self):
        if (self.roi_window is not None or self.writer is not None
                or self.busy or self.live_pending or self.live_tracker.writing
                or self.camera_zoom_pending or self.camera_zoom_target is not None
                or self.camera_preview_zoom > 1
                or getattr(self.cap, 'paper_zoom_result', None) == 'manual'):
            return
        last_request = self.paper_zoom_requested_box
        if last_request and getattr(self.cap, 'paper_zoom_result', None) not in ('edge', 'unverified', 'waiting'):
            return
        now = time.monotonic()
        if now - self.paper_preview_scan < .65:
            return
        self.paper_preview_scan = now
        previous = self.paper_preview_box
        box = self.roi or self.detect_camera_paper(preview=True)
        self.paper_preview_box = box
        self.paper_zoom_stable = (self.paper_zoom_stable + 1
            if box and previous and max(abs(a-b) for a,b in zip(box,previous)) < min(box[2:])*.06 else 0)
        if not box or self.paper_zoom_stable < 2:
            return
        if last_request and max(abs(a-b) for a,b in zip(box,last_request)) < min(box[2:])*.08:
            return
        if self.cap.request_control(action='paper_zoom',
                                    value=(self.camera_region(box), self.roi is not None)):
            self.paper_zoom_requested_box = box

    def camera_preview_region(self, frame):
        height, width = frame.shape[:2]
        zoom = self.camera_preview_zoom
        if zoom == 1:
            return 0, 0, width, height
        view_w, view_h = max(1, round(width/zoom)), max(1, round(height/zoom))
        if self.roi is None:
            center_x, center_y = width/2, height/2
        else:
            x, y, w, h = self.roi
            center_x, center_y = x+w/2, y+h/2
        left = max(0, min(width-view_w, round(center_x-view_w/2)))
        top = max(0, min(height-view_h, round(center_y-view_h/2)))
        return left, top, view_w, view_h

    def camera_preview(self, frame):
        h, w = frame.shape[:2]
        width = self.preview.winfo_width() - 16
        height = self.preview.winfo_height() - 16
        limit = round(max(h, w) * min(width / w, height / h))
        return resize(frame, limit if limit > 0 else 640)

    def cancel_tick(self, event):
        if event.widget is self.root and self.tick_id is not None:
            self.root.after_cancel(self.tick_id)
            self.tick_id = None

    def tick(self):
        self.update_reference_timer()
        try:
            speech_error = self.speech_results.get_nowait()
            self.speech_active=False
            if speech_error:
                self.status.set(speech_error)
        except Empty:
            pass
        self.update_auto()
        try:
            self.done(self.results.get_nowait())
        except Empty:
            pass
        try:
            folder, warning = self.recording_results.get_nowait()
            if folder == self.folder and not self.busy:
                self.status.set(warning)
        except Empty:
            pass
        if self.cap:
            stamp,frame,error=self.cap.latest()
            if frame is not None and stamp != self.frame_time:
                first_frame = self.frame is None
                if first_frame:
                    self.remember_camera_mode(frame.shape[1::-1])
                changed_size = not first_frame and frame.shape[:2] != self.frame.shape[:2]
                if changed_size:
                    self.clear_camera_tracking()
                codec = getattr(self.cap, 'format_name', None)
                rate = getattr(self.cap, 'fps', None)
                transport = (codec if isinstance(codec, str) else '',
                             round(rate,1) if isinstance(rate,(int,float)) and rate > 0 else None)
                transport_changed = (transport != ('',None)
                                     and transport != getattr(self,'camera_title_transport',None))
                if first_frame or changed_size or transport_changed:
                    self.camera_title_transport = transport
                    height, width = frame.shape[:2]
                    target = RESOLUTIONS[getattr(self.cap, 'resolution', self.camera_resolution)]
                    fallback = ' · 已回退' if target and target != (width,height) else ''
                    format_info = f' · {transport[0]}' if transport[0] else ''
                    fps_info = f' · {transport[1]:.1f} 帧/秒' if transport[1] is not None else ''
                    self.camera_panel.configure(text=f'摄像头取景 · {width} × {height}{format_info}{fps_info}{fallback}')
                result = getattr(self.cap, 'control_result', None)
                zoom_feedback = getattr(self.cap, 'zoom_view_result', None)
                zoom_finished = (isinstance(zoom_feedback, tuple) and self.camera_zoom_pending
                                 and zoom_feedback is not self.camera_zoom_result)
                if zoom_finished:
                    result = zoom_feedback
                remap = getattr(self.cap, 'zoom_region_update', None) if result and result[0] == 'zoom' else None
                # The worker can finish zooming while Tk is still handling the previous frame.
                awaiting_zoom_frame = isinstance(remap, tuple) and stamp < remap[2]
                if result is not self.last_control_result and not awaiting_zoom_frame:
                    self.last_control_result = result
                    if result and result[0] is None and not result[1]:
                        self.status.set(f'部分摄像头默认参数未应用：{result[2]}')
                    if result and result[0] and result[1]:
                        # A change in camera appearance invalidates the blank sheet.
                        self.live_tracker.reset()
                        self.live_result = self.last_capture_box = None
                        self.live_pending.clear()
                        self.live_preview_count = None
                        if result[0] == 'zoom':
                            if (isinstance(remap, tuple) and self.roi is not None
                                    and remap[0] == self.camera_region(self.roi)):
                                self.roi = self.camera_region(remap[1])
                            else:
                                self.roi = None
                            self.paper_preview_box = self.paper_area = None
                            self.paper_scan_time = 0
                self.frame_time=stamp
                self.frame = cv2.rotate(frame,cv2.ROTATE_180) if self.rotate_preview else frame
                if not awaiting_zoom_frame and (not self.camera_zoom_pending or zoom_finished):
                    self.update_writing(stamp)
                self.update_paper_zoom()
                if first_frame or stamp-self.preview_time >= .1:
                    self.preview_time = stamp
                    left, top, view_w, view_h = self.camera_preview_region(self.frame)
                    view = self.frame[top:top+view_h, left:left+view_w]
                    display = self.camera_preview(view).copy()
                    sx,sy = display.shape[1]/view_w,display.shape[0]/view_h

                    def point(x, y):
                        return round((x-left)*sx), round((y-top)*sy)
                    boxes = [(self.roi or self.paper_area,(0,180,0))]
                    if self.live_result is not None:
                        boxes.extend(((self.live_result.motion,(0,155,255)),
                                      (self.live_result.stroke,(245,105,40))))
                    if self.last_capture_box and stamp-self.last_capture_box[0] < 1.6:
                        boxes.append((self.last_capture_box[1], (255,210,0)))
                    for bounds,color in boxes:
                        if bounds is not None:
                            x,y,w,h = bounds
                            cv2.rectangle(display, point(x,y), point(x+w,y+h), color, 2)
                    if self.live_result is not None:
                        path = self.live_result.trajectory
                        if len(path) > 1:
                            points = np.array([point(x, y) for x,y in path],dtype=np.int32)
                            cv2.polylines(display,[points],False,(255,175,0),2)
                        tip = self.live_result.brush_tip or self.live_result.tip
                        if tip is not None:
                            x,y,w,h = tip
                            color = (255,175,0) if self.live_result.brush_tip else (0,215,255)
                            cv2.circle(display, point(x+w/2,y+h/2), 4, color, -1)
                    self.show(self.preview,display)
                if self.auto_enabled and not self.live_enabled and not self.busy and (self.roi or self.paper_area) and stamp-self.auto_sample_time >= .25:
                    self.sample_auto(self.crop(),stamp)
                if self.writer is not None:
                    t=max(0,stamp-self.started);img=self.crop()
                    if t >= self.next_video:
                        self.writer.write(cv2.resize(img,self.video_size))
                        self.next_video = (math.floor(t * 10) + 1) / 10
                        self.frame_times.append(round(t,3))
                    if t-self.last_sample>=2:self.frames.append((t,resize(img,768)));self.last_sample=t
                    if t>=300:self.stop()
            elif error or (self.writer is not None and self.frame_time is not None and time.monotonic()-self.frame_time>2):
                self.frame=None
                self.camera_error = error or '摄像头帧超时'
                if self.writer is not None:
                    self.writer.release()
                    self.writer=None
                    (self.folder/'video_timestamps.json').write_text(json.dumps(self.frame_times),encoding='utf-8')
                self.preview.configure(
                    image='', text=f'{error or "摄像头帧超时"}。请关闭其他相机预览后重试。'
                )
                if self.cap.close():
                    self.cap = None
            elif not self.camera_startup_shown:
                preview = getattr(self.cap, 'startup_preview', None)
                if preview is not None:
                    self.camera_startup_shown = True
                    self.camera_panel.configure(text='摄像头取景 · 正在检测分辨率')
                    display = self.camera_preview(preview)
                    if self.rotate_preview:
                        display = cv2.rotate(display, cv2.ROTATE_180)
                    self.show(self.preview, display)
        self.update_camera_zoom()
        self.start_pending_page()
        self.tick_id = self.root.after(40,self.tick)
    def analyze(self):
        if self.busy or self.writer is not None:return
        if self.final is None or self.folder is None:messagebox.showinfo('提示','请先完成录像或导入习作。');return
        target = self.capture_target
        if ((target['work'], target['character'], target['source'])
                != (self.work.get(), self.char.get().strip(), self.source.get())
                or target['selected_reference'] is not self.reference):
            messagebox.showinfo('临写目标或参考已变更','请重新录像或再次导入这张习作图片。')
            return
        reference = target['reference']
        selected = getattr(self,'numbered_reference',None)
        if reference is not None and self.reference is not selected:
            if not messagebox.askyesno('确认参考','确认参考图与当前帖本及目标字一致？'):
                return
        if reference is None and not messagebox.askyesno('无参考观察','未选择同字参考。继续观察习作的可见结体和布白？'):return
        self.leave_history_review()
        self.overlayview.configure(image='',text='生成对照中')
        token = self.cancel_token = threading.Event()
        results = self.results
        self.busy=True
        minutes = '3 分半' if self.model.get() == 'qwen4:35b-a3b' else '2 分钟'
        self.status.set(f'本地模型分析中，最长等待约 {minutes}。可继续预览。')
        args=(self.final.copy(),reference,list(self.frames),target['work'],target['character'],target['source'],self.folder/'attempts'/uuid.uuid4().hex,self.model.get())
        self.attempt=args[-2]
        def job():
            try:results.put_nowait(evaluate(*args,cancel=token,
                                                        original_reference=target.get('original_reference'),
                                                        practice_root=DATA))
            except Exception as e:results.put_nowait({'status':'ERROR','error':str(e)})
        threading.Thread(target=job,daemon=True).start()
    def cancel_analysis(self):
        if self.auto_enabled or self.live_enabled or self.page_batch_active or self.pending_page is not None:
            self.stop_auto()
        elif self.busy and hasattr(self,'cancel_token'):
            self.cancel_token.set()
            self.status.set('已请求取消。等待本机模型结束当前调用，字形证据将保留。')

    def render_report(self, widget, r):
        score = r.get('match_score')
        if score:
            if score['value'] is None:
                widget.insert('end',score['reason']+'\n\n')
            else:
                widget.insert('end', f"临帖匹配 {score['value']} / 100", 'report-score')
                widget.insert('end', '  ·  字形测量\n', 'report-muted')
                widget.insert('end','　'.join(f'{name} {value}' for name,value in score['components'].items())+'\n\n')
        result = r.get('structured')
        if result:
            widget.insert('end', 'AI 辅助建议 · 未经专业人工确认\n', 'report-muted')
            roles = {'teacher': '老师反馈', 'learner': '自评'}
            used = [roles[note['role']] for note in r.get('practice_feedback_used', [])]
            if used:
                widget.insert('end', '本次参考了同一原帖样字的' + '和'.join(used) + '\n', 'report-muted')
            widget.insert('end', '\n')
            widget.insert('end', '目标字核对\n', 'report-section')
            widget.insert('end', result['target_check'] + '\n\n')
            if result['strengths']:
                widget.insert('end', '可见优点\n', 'report-section')
                widget.insert('end', '\n'.join(result['strengths']) + '\n\n')
            for issue in result['issues']:
                text = (f"{issue['location']} · {'、'.join(issue['evidence_ids'])}\n"
                        f"{issue['observation']}\n{issue['comparison']}\n"
                        f"建议：{issue['suggestion']}\n限制：{issue['uncertainty']}\n\n")
                widget.insert('end', text)
            exercise = result['next_exercise']
            widget.insert('end', f"下一轮练习 · {exercise['focus']}\n", 'report-section')
            widget.insert('end', '\n'.join(exercise['steps'])
                               + f"\n检查方法：{exercise['success_check']}\n\n")
            if result['limitations']:
                widget.insert('end', '评价局限\n', 'report-section')
                widget.insert('end', '\n'.join(result['limitations']) + '\n\n')
        else:
            widget.insert('end', (r.get('error') or r.get('validation_error') or r.get('comment') or '模型未生成可展示的点评')+'\n\n')
        if r.get('metrics'):
            widget.insert('end','字形测量（非审美评分）\n'
                               + json.dumps(r['metrics'],ensure_ascii=False,indent=2))
    def done(self,r):
        self.overlay_heading.configure(text='同字叠图')
        self.current_report=r
        self.busy=False
        self.output.delete('1.0','end')
        self.render_report(self.output, r)
        comparison = self.attempt/'comparison.jpg'
        if comparison.is_file():
            self.show_study_image(self.overlayview,read_image(comparison),260)
        elif (self.attempt/'overlay.jpg').exists():
            self.show_study_image(self.overlayview,read_image(self.attempt/'overlay.jpg'),260)
        else:
            self.overlayview.configure(image='',text='暂无同字叠图')
        if r['status'] == 'MODEL_FAILED' and r.get('model') == 'qwen4:35b-a3b':
            self.status.set(f'Qwen4 点评未完成，习作和字形测量已保留。可切换到 {DEFAULT_MODEL} 后重新点评，无需重新导入。')
        else:
            self.status.set(f"{r['status']} · {self.folder} · 模型点评未经人工校验")
    def close(self):
        if self.remember_position:
            try:
                self.save_practice_position()
            except OSError as error:
                messagebox.showerror('保存练习位置', str(error), parent=self.root)
                return
        self.speech_cancel.set()
        if self.auto_enabled or self.live_enabled or self.page_batch_active or self.pending_page is not None:
            self.stop_auto()
        if hasattr(self,'cancel_token'):
            self.cancel_token.set()
        self.advance_character.set()
        if self.writer is not None:self.stop()
        if self.cap:self.cap.close(timeout=0.25)
        self.root.destroy()
def main():
    register_desktop_app()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
