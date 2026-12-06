"""Native renderer for the approved B midnight observer panel.

Orb owns recording, history caches and animation lifetimes.  This view owns all
panel coordinates and native controls; auxiliary windows retain their own theme.
"""
import ctypes
import base64
import io
import math
from pathlib import Path
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk
from history_store import local_day
from monster_portraits import Portraits
from ui_charts import plot, rate_prefix, daily_chart_rows
from ui_theme import FONT, MIDNIGHT, format_damage


def flower_shadow(image, remaining_fraction):
    """Game-style bottom-up dimming, with a fractional boundary for smoothness."""
    fraction = max(0.0, min(1.0, float(remaining_fraction)))
    result = image.convert('RGBA')
    overlay = Image.new('RGBA', result.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    boundary = result.height*fraction
    first = math.floor(boundary)
    if first < result.height:
        draw.rectangle((0, first+1, result.width, result.height), fill=(20, 35, 54, 178))
        alpha = round(178*(1-(boundary-first)))
        draw.line((0, first, result.width, first), fill=(20, 35, 54, alpha))
    return Image.alpha_composite(result, overlay).convert('RGB')


def flower_timer_background(captured, reference, anchor):
    """Keep the real border/art; restore only pixels under the old HUD digits.

    The timer is painted separately while covered. Never freeze the old number
    or replace the full icon with a differently sized stock illustration.
    """
    import cv2
    import numpy as np
    pixels = np.array(captured.convert('RGB'))
    height, width = pixels.shape[:2]
    box, hud = reference.get('box'), reference.get('hud_box')
    if not box or not hud:
        return None
    if not (20 <= width <= 100 and .9 <= width/height <= 1.1):
        return None
    # The matcher may fit the inner artwork a few pixels smaller than its
    # actual slot. Digits extend below that match; use the verified HUD border.
    x = y = max(1, round(min(width,height)/30))
    size, icon_height = width-2*x, height-2*y
    template = np.array(anchor.resize((size, icon_height), Image.Resampling.NEAREST).convert('RGB'))
    top = round(height*.65)
    hsv = cv2.cvtColor(pixels, cv2.COLOR_RGB2HSV)
    yellow = cv2.inRange(hsv, (18,130,170), (40,255,255))
    # White minute digits share the icon color; limit them to their lower-left
    # baseline, just as the recognizer does. Yellow digits can be two columns.
    if reference.get('minutes') is not None or not np.any(yellow[top:]):
        mask = cv2.inRange(hsv, (0,0,210), (180,65,255))
        mask[:, round(width*.32):] = 0
    else:
        mask = yellow
    mask[:top] = 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    digits = np.zeros_like(mask)
    for index, (left, upper, w, h, area) in enumerate(stats[1:], 1):
        if (h >= max(5,(height-top)*.4) and area >= 5 and
                (np.any(yellow[top:]) or upper+h >= height-4)):
            digits[labels == index] = 255
    # Include the game's one-pixel black stroke, while preserving its frame.
    digits = cv2.dilate(digits, np.ones((3,3), dtype=np.uint8))
    restore = np.zeros_like(pixels)
    actual = pixels[y:y+icon_height, x:x+size]
    # Match the captured darkening row by row, using the timer-free right half.
    for row in range(icon_height):
        bright = template[row, size//2:].mean(axis=1) > 100
        gain = (np.median(actual[row,size//2:][bright].mean(axis=1) /
                          template[row,size//2:][bright].mean(axis=1)) if bright.any() else .4)
        restore[y+row,x:x+size] = np.uint8(np.clip(template[row]*min(1,max(.15,gain)),0,255))
    region = np.zeros_like(digits)
    region[y:y+icon_height,x:x+size] = 255
    selected = (digits > 0) & (region > 0)
    pixels[selected] = restore[selected]
    return Image.fromarray(pixels)


WIDTH = 285
HEIGHT = 910
CONTENT_HEIGHT = 1208
FOOTER = 90
SOUND_BAR_HEIGHT = 32
SIMPLE_HEIGHT = 308 + SOUND_BAR_HEIGHT
COMBAT_EXTRA = 350
NUMBER_FONT = 'Bahnschrift'


def percent_rates(per_minute, current_exp, current_percent, cap=None):
    """Project the displayed rate onto one level, without changing accounting."""
    def finite(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    if not finite(per_minute) or per_minute < 0:
        return None, None
    if finite(cap) and cap > 0:
        minute = per_minute / cap * 100
    elif (finite(current_exp) and current_exp > 0 and
          finite(current_percent) and 0 < current_percent <= 100):
        # The accepted HUD percentage is rounded; this is a display conversion
        # only, never a cap estimate for upgrade accounting.
        minute = per_minute / current_exp * current_percent
    else:
        return None, None
    hour = minute * 60
    return (minute, hour) if math.isfinite(hour) else (None, None)


def level_up_minutes(per_minute, current_exp, current_percent, cap=None):
    """Time to the next level at the accepted one-minute rate (no clock tick)."""
    rate, _ = percent_rates(per_minute,current_exp,current_percent,cap)
    if rate is None or rate <= 0:
        return None
    if isinstance(cap,(int,float)) and math.isfinite(cap) and cap > 0:
        if (not isinstance(current_exp,(int,float)) or not math.isfinite(current_exp)
                or not 0 <= current_exp <= cap):
            return None
        minutes = (cap-current_exp)/per_minute
    else:
        minutes = (100-current_percent)/rate
    return minutes if math.isfinite(minutes) and minutes >= 0 else None


def format_level_eta(minutes):
    if minutes is None:
        return '暂无法估算'
    if minutes < 1:
        return '不足 1 分钟'
    rounded = math.ceil(minutes)
    days, rest = divmod(rounded,1440)
    hours, remaining = divmod(rest,60)
    return ' '.join(text for text in (f'{days} 天' if days else '',
        f'{hours} 小时' if hours else '',f'{remaining} 分钟' if remaining else '') if text)


class MidnightPanel:
    def __init__(self, orb, window, scale, monitor):
        self.orb, self.window, self.scale, self.monitor = orb, window, scale, monitor
        self.palette = MIDNIGHT
        self.expanded = False
        self.simplified = False
        self.full_item_states = {}
        self.full_scroll = 0
        self.closed = False
        self.note_extra = 0
        self.kill_scope = getattr(orb, 'kill_scope', '今日')
        self.kill_page = 0
        self.icons = {}
        self.controls = {}
        self.control_items = {}
        self.options = None
        self.drag_origin = None
        self.drag_monitor = None
        self.region_after = None
        self.region_token = None
        self.window_bindings = {}
        self.chart_boxes = dict(curve=(16, 658, 248, 80), bars=(16, 772, 248, 92),
                                daily=(16, 898, 248, 92), daycurve=(16,1024,248,70))
        self.daily_rows = []
        self.layout_boxes = dict(header=(0,0,WIDTH,70),console=(16,88,248,371),
            session=(16,475,248,112),combat_summary=(16,587,248,35),
            combat_body=(16,622,248,COMBAT_EXTRA),footer=(0,HEIGHT-FOOTER,WIDTH,FOOTER))
        self.opacity_scale = None
        self.canvas = tk.Canvas(window, width=self.p(WIDTH), height=self.p(HEIGHT),
                                bg=MIDNIGHT['surface'], highlightthickness=1,
                                highlightbackground=MIDNIGHT['line'], bd=0)
        self.canvas.pack(fill='both', expand=True)
        self._scrollbar_style()
        self.scrollbar = ttk.Scrollbar(self.canvas, orient='vertical', command=self.canvas.yview,
                                       style='Midnight.Vertical.TScrollbar')
        self.canvas.configure(yscrollcommand=self.scrollbar.set, yscrollincrement=self.p(20))
        self._build()
        self.buttons = {name:self.controls[key] for name,key in dict(settings='settings',
            combat='combat_toggle',pause='pause',history='history',scales='multiscale',
            preview='preview',close='collapse').items()}
        self._bind_handles()
        self.canvas.bind('<ButtonPress-1>', self._drag_start)
        self.canvas.bind('<B1-Motion>', self._drag_move)
        self.canvas.bind('<ButtonRelease-1>', self._drag_end)
        for event,callback in (('<MouseWheel>',self._wheel),
                               ('<Configure>',self._schedule_region),
                               ('<Map>',self._mapped),
                               ('<Escape>',lambda event: orb.hide_panel())):
            self.window_bindings[event] = window.bind(event,callback,add='+')
        self._reflow()
        if getattr(orb, 'panel_simple', None) is not None and orb.panel_simple.get():
            self.set_simplified(True, refresh=False)
        self.flower_after = self.window.after(100, self._flower_tick)

    def p(self, value):
        return round(value * self.scale)

    def _scrollbar_style(self):
        # Import only the two neutral elements; the application's current theme
        # and every auxiliary window keep their existing style.
        style = ttk.Style(self.window)
        elements = style.element_names()
        for part in ('trough','thumb'):
            name = 'Midnight.Scrollbar.'+part
            if name not in elements:
                style.element_create(name,'from','clam','Vertical.Scrollbar.'+part)
        style.layout('Midnight.Vertical.TScrollbar',[
            ('Midnight.Scrollbar.trough',dict(sticky='ns',children=[
                ('Midnight.Scrollbar.thumb',dict(expand=True,sticky='nswe'))]))])
        style.configure('Midnight.Vertical.TScrollbar',background=MIDNIGHT['track'],
            troughcolor=MIDNIGHT['surface'],bordercolor=MIDNIGHT['surface'],
            lightcolor=MIDNIGHT['track'],darkcolor=MIDNIGHT['track'],borderwidth=0,
            relief='flat',width=self.p(10),arrowsize=self.p(10))
        style.map('Midnight.Vertical.TScrollbar',background=[('active',MIDNIGHT['muted']),
            ('pressed',MIDNIGHT['accent'])])

    def text(self, x, y, value, size=12, color=None, *, number=False, bold=False, **kw):
        return self.canvas.create_text(self.p(x), self.p(y), text=value,
            fill=color or MIDNIGHT['ink'], anchor=kw.pop('anchor', 'w'),
            font=(NUMBER_FONT if number else FONT, -self.p(size), 'bold' if bold else 'normal'), **kw)

    def line(self, points, color=None, width=1, **kw):
        return self.canvas.create_line(*[self.p(p) for p in points],
            fill=color or MIDNIGHT['line'], width=max(1, self.p(width)), **kw)

    def fit(self, item, value, size, width, color=None, *, number=True, bold=False):
        family = NUMBER_FONT if number else FONT
        font = tkfont.Font(family=family, size=-self.p(size), weight='bold' if bold else 'normal')
        while font.measure(value) > self.p(width) and size > 9:
            size -= .5
            font.configure(size=-self.p(size))
        options = dict(text=value, font=(family, -self.p(size), 'bold' if bold else 'normal'))
        if color:
            options['fill'] = color
        self.canvas.itemconfigure(item, **options)

    def icon(self, name, color=None):
        color = color or MIDNIGHT['muted']
        key = (name, color)
        if key in self.icons:
            return self.icons[key]
        # One authored line icon set, rendered at 3x for clean DPI scaling.
        unit = self.p(16) * 3 / 16
        image = Image.new('RGBA', (self.p(16)*3, self.p(16)*3))
        draw = ImageDraw.Draw(image)
        def line(points):
            draw.line([(round(x*unit), round(y*unit)) for x,y in points], fill=color,
                      width=max(1, round(1.1*unit)), joint='curve')
        def ellipse(box):
            draw.ellipse(tuple(round(v*unit) for v in box), outline=color, width=max(1, round(unit)))
        if name == 'crosshair':
            ellipse((4,4,12,12))
            for points in (((8,1),(8,4)),((8,12),(8,15)),((1,8),(4,8)),((12,8),(15,8))): line(points)
        elif name == 'settings':
            ellipse((5,5,11,11))
            line(((6,2),(10,2),(11,4),(14,5),(14,9),(12,10),(11,13),(7,14),(5,12),(2,11),(2,7),(4,6),(6,2)))
        elif name == 'close':
            line(((4,4),(12,12))); line(((12,4),(4,12)))
        elif name == 'shield':
            line(((8,2),(13,4),(13,9),(11,12),(8,14),(5,12),(3,9),(3,4),(8,2)))
        elif name == 'chevron': line(((4,6),(8,10),(12,6)))
        elif name == 'chevron_up': line(((4,10),(8,6),(12,10)))
        elif name == 'history':
            draw.arc(tuple(round(v*unit) for v in (3,2,14,14)), 190, 510, fill=color, width=max(1,round(unit)))
            line(((1,3),(2,7),(6,6))); line(((8,5),(8,9),(11,10)))
        elif name == 'chart':
            line(((2,2),(2,14),(14,14))); line(((4,11),(7,7),(10,9),(14,3)))
        elif name == 'bolt': line(((9,1),(3,9),(7,9),(6,15),(13,6),(9,6),(9,1)))
        elif name == 'pause':
            line(((5,3),(5,13))); line(((11,3),(11,13)))
        elif name == 'play': line(((5,3),(12,8),(5,13),(5,3)))
        photo = ImageTk.PhotoImage(image.resize((self.p(16),self.p(16)), Image.Resampling.LANCZOS), master=self.canvas)
        self.icons[key] = photo
        return photo

    def button(self, name, x, y, width, label, command, *, icon=None, height=30,
               primary=False, tags=(), parent=None):
        parent = parent or self.canvas
        bg = MIDNIGHT['accent'] if primary else parent.cget('background')
        fg = MIDNIGHT['surface'] if primary else MIDNIGHT['muted']
        widget = tk.Button(parent, text=label, command=command, bg=bg, fg=fg,
            activebackground='#b9e5f7' if primary else MIDNIGHT['raised'],
            activeforeground=MIDNIGHT['surface'] if primary else MIDNIGHT['ink'],
            font=(FONT,-self.p(12),'bold' if primary else 'normal'),
            relief='flat', bd=0, highlightthickness=1, highlightbackground=bg,
            highlightcolor=MIDNIGHT['accent'], cursor='hand2', takefocus=True,
            padx=self.p(5), pady=0, compound='left')
        if icon:
            widget.configure(image=self.icon(icon, fg))
        widget.bind('<Return>',lambda event: (widget.invoke(),'break')[1])
        self.controls[name] = widget
        if parent is self.canvas:
            item = self.canvas.create_window(self.p(x),self.p(y),window=widget,anchor='nw',
                width=self.p(width),height=self.p(height),tags=tags)
            self.control_items[name] = item
            widget.bind('<FocusIn>', lambda event, item=item: self._reveal(item))
        else:
            widget.place(x=self.p(x), y=self.p(y), width=self.p(width), height=self.p(height))
        return widget

    def _build(self):
        c = self.canvas
        c.create_rectangle(0,0,self.p(WIDTH),self.p(70),fill='#1b344a',outline='')
        self.line((0,70,WIDTH,70))
        c.create_image(self.p(24),self.p(26),image=self.icon('crosshair',MIDNIGHT['accent']))
        self.panel_title = self.text(41,26,'经验观察器',14,bold=True)
        self.button('flower_indicator',122,11,82,'花声已关闭',self.toggle_flower_sound,height=29)
        self.controls['flower_indicator'].configure(font=(FONT,-self.p(11)),
            bg='#1b344a',highlightbackground='#1b344a')
        self.status_dot = c.create_oval(*[self.p(v) for v in (21,51,26,56)],fill=MIDNIGHT['success'],outline='')
        self.session_state = self.text(34,54,'等待识别',11,MIDNIGHT['muted'])
        self.button('settings',208,11,29,'',self.toggle_options,icon='settings',height=29)
        self.button('collapse',244,11,29,'',self.orb.hide_panel,icon='close',height=29)
        for name in ('settings','collapse'):
            self.controls[name].configure(bg='#1b344a',highlightbackground='#1b344a')
        self.simple_switch = tk.Checkbutton(c,text='简化显示',variable=self.orb.panel_simple,
            command=self.orb.set_panel_simple,bg='#1b344a',fg=MIDNIGHT['muted'],
            activebackground='#1b344a',activeforeground=MIDNIGHT['ink'],
            selectcolor=MIDNIGHT['surface'],font=(FONT,-self.p(11)),
            bd=0,highlightthickness=1,highlightbackground='#1b344a',
            highlightcolor=MIDNIGHT['accent'],cursor='hand2',takefocus=True)
        self.simple_switch.bind('<Return>',lambda event: (self.simple_switch.invoke(),'break')[1])
        c.create_window(self.p(181),self.p(42),window=self.simple_switch,anchor='nw',
                        width=self.p(92),height=self.p(24))
        self.text(16,88,'当前分均',12,MIDNIGHT['muted'])
        self.panel_subtitle = self.text(264,88,'1min 窗口',12,MIDNIGHT['muted'],anchor='e')
        self.live_value = self.text(16,126,'—',48,number=True)
        self.live_unit = self.text(16,158,'经验 / 分',11,MIDNIGHT['muted'])
        self.live_hour = self.text(83,158,'折算 — / 时',11,MIDNIGHT['muted'])
        icon = Image.open(Path(__file__).parent/'assets/holy-symbol-anchor.png').convert('RGB')
        self.flower_anchor = icon.copy()
        icon = icon.resize((self.p(36), self.p(36)), Image.Resampling.NEAREST)
        self.flower_base = icon
        self.flower_shadow_key = None
        self.flower_shadow_photo = None
        self.flower_hud_key = None
        self.flower_hud_photo = None
        self.flower_reference_key = None
        self.flower_reference_photo = None
        self.flower_images = {
            True: ImageTk.PhotoImage(icon, master=c)}
        # Tk retains an image name, not the Python PhotoImage owner. Keep the
        # currently bound image alive even when an inference cache is cleared.
        self.flower_display_photo = self.flower_images[True]
        self.flower_icon = c.create_image(self.p(226),self.p(105),image=self.flower_images[True],anchor='nw',tags=('flower',))
        self.flower_outline = [self.text(228+dx,138+dy,'—',12,'#101820',anchor='sw',bold=True,number=True,tags=('flower',))
                               for dx,dy in ((-1,0),(1,0),(0,-1),(0,1))]
        self.flower_timer = self.text(228,138,'—',12,'#ffdf53',anchor='sw',bold=True,number=True,tags=('flower',))
        c.itemconfigure('flower', state='hidden')
        c.tag_bind('flower','<Button-1>',lambda event:self.orb.show_settings())
        self.text(244,101,'已结束',9,MIDNIGHT['muted'],anchor='center',tags=('flower-ended',))
        self.flower_ended = self.text(244,113,'—',9,MIDNIGHT['muted'],anchor='center',
                                      number=True,tags=('flower-ended',))
        c.itemconfigure('flower-ended', state='hidden')
        self.flower_prediction_label = self.text(244,130,'预计下次',9,MIDNIGHT['muted'],
                                                anchor='center',tags=('flower-prediction',))
        self.flower_prediction = self.text(244,142,'02:00',10,MIDNIGHT['accent'],anchor='center',
                                          number=True,tags=('flower-prediction',))
        c.itemconfigure('flower-prediction', state='hidden')
        self.percent_minute = self.text(16,180,'— % / 分',12,MIDNIGHT['muted'])
        self.percent_hour = self.text(264,180,'— % / 时',12,MIDNIGHT['muted'],anchor='e')
        self.eta_label = self.text(16,202,'预计升级',12,MIDNIGHT['muted'])
        self.eta_value = self.text(264,202,'暂无法估算',12,MIDNIGHT['muted'],anchor='e')
        self.inline_rates, self.rate_labels, self.rate_progress = {}, {}, {}
        for seconds,x in ((120,16),(300,100),(1800,184)):
            self.rate_labels[seconds] = self.text(x,226,f'{seconds//60}min',12,MIDNIGHT['muted'])
            self.inline_rates[seconds] = self.text(x,248,'—',19,number=True)
            track = self.line((x,268,x+70,268),MIDNIGHT['track'],3,capstyle='round')
            fill = self.line((x,268,x,268),MIDNIGHT['accent'],3,capstyle='round',state='hidden')
            caption = self.text(x,278,'等待采样',9,MIDNIGHT['muted'],anchor='nw',width=self.p(77))
            self.rate_progress[seconds] = dict(track=track,fill=fill,caption=caption,x=x,y=268,width=70)
        core_items = set(c.find_all())
        self.line((16,308,264,308))
        self.text(16,326,'当前经验',12,MIDNIGHT['muted'])
        c.create_rectangle(self.p(223),self.p(315),self.p(264),self.p(337),outline=MIDNIGHT['line'])
        self.level = self.text(244,326,'Lv.—',12,number=True,anchor='center')
        self.current_value = self.text(16,363,'—',27,number=True)
        self.current_percent = self.text(264,367,'—',13,MIDNIGHT['muted'],number=True,anchor='e')
        self.exp_box = (16,389,248)
        self.line((16,389,264,389),MIDNIGHT['track'],4,capstyle='round')
        self.progress = self.line((16,389,16,389),MIDNIGHT['accent'],4,capstyle='round',state='hidden')
        self.hud_items = {}
        for name,y,color in (('hp',414,'#c293a5'),('mp',446,'#77aace')):
            self.text(16,y+2,name.upper(),12,number=True)
            item = self.text(46,y,'—',13,number=True)
            percent = self.text(264,y,'—',12,MIDNIGHT['muted'],number=True,anchor='e')
            self.line((46,y+13,264,y+13),MIDNIGHT['track'],4)
            bar = self.line((46,y+13,46,y+13),color,4,state='hidden')
            self.hud_items[name] = dict(value=item,bar=bar,percent=percent,x=46,y=y+13,width=218)
        c.create_rectangle(self.p(16),self.p(475),self.p(264),self.p(587),fill='#1d374e',outline='')
        self.line((16,475,264,475)); self.line((16,587,264,587))
        for name,x,y,label in (('total',24,493,'本次获得'),('today',148,493,'今日获得'),
                                ('minute',24,547,'全程分均'),('timer',148,547,'有效计时')):
            self.text(x,y,label,12,MIDNIGHT['muted'])
            setattr(self,name,self.text(x,y+22,'—',17 if name=='timer' else 18,number=True))
        self.button('combat_toggle',14,589,110,' 战斗明细',self.toggle_combat,icon='shield',height=31)
        self.kill_summary = self.text(242,605,'本次击杀 —',11,MIDNIGHT['muted'],anchor='e')
        self.chevron = c.create_image(self.p(258),self.p(605),image=self.icon('chevron'))
        c.tag_bind(self.chevron,'<Button-1>',lambda event:self.toggle_combat())
        self.line((16,622,264,622))
        self._build_combat()
        self.text(16,638,'观测分均',12,tags=('tail',))
        self.curve_caption = self.text(264,655,'最近 60 秒 · 北京时间',10,MIDNIGHT['muted'],anchor='e',tags=('tail',))
        self.text(16,752,'每分钟获得',12,tags=('tail',))
        self.bar_caption = self.text(264,769,'最近 12 分钟',10,MIDNIGHT['muted'],anchor='e',tags=('tail',))
        self.text(16,878,'每日获得经验',12,tags=('tail',))
        self.text(264,895,'近 7 天 · — 未记录',10,MIDNIGHT['muted'],anchor='e',tags=('tail',))
        self.text(16,1004,'今日每分钟获得',12,tags=('tail',))
        self.day_caption=self.text(264,1021,'北京时间 · 仅记录分钟',10,MIDNIGHT['muted'],anchor='e',tags=('tail',))
        self.detail = self.text(16,1098,'',10,MIDNIGHT['muted'],anchor='nw',width=self.p(248),tags=('tail',))
        for item in set(c.find_all())-core_items:
            c.addtag_withtag('full-only',item)
        self.footer = tk.Frame(c,bg='#1a3248',highlightbackground=MIDNIGHT['line'],highlightthickness=1)
        self.footer.place(relx=0,rely=1,anchor='sw',relwidth=1,height=self.p(FOOTER))
        self.button('history',9,6,94,' 历史记录',self.orb.show_history,icon='history',height=32,parent=self.footer)
        self.button('multiscale',105,6,76,' 多尺度',self.orb.show_multiscale,icon='chart',height=32,parent=self.footer)
        self.button('preview',183,6,94,' 升级预览',self.orb.celebrate_level,icon='bolt',height=32,parent=self.footer)
        self.button('review',9,46,164,'后台评审',self.show_review,height=32,parent=self.footer)
        self.toggle_tag = self.button('pause',181,46,94,' 暂停',self.orb.toggle,icon='pause',height=32,primary=True,parent=self.footer)
        self.sound_bar = tk.Frame(c,bg='#1a3248',highlightbackground=MIDNIGHT['line'],highlightthickness=1)
        self.sound_label = tk.Label(self.sound_bar,text='花 Buff 声音：已关闭',anchor='w',
            bg='#1a3248',fg=MIDNIGHT['muted'],font=(FONT,-self.p(11)),padx=0)
        self.sound_label.place(x=self.p(12),y=self.p(4),width=self.p(168),height=self.p(24))
        self.button('flower_sound',180,4,43,'开启',self.toggle_flower_sound,height=24,parent=self.sound_bar)
        self.button('flower_test',224,4,47,'试听',self.test_flower_sound,height=24,parent=self.sound_bar)
        self.controls['flower_test'].configure(font=(FONT,-self.p(11)))
        self.sound_status_key = None
        self.paint_flower_sound()
        self.kill_portraits = Portraits(c)
        self.kill_photos = []

    def _build_combat(self):
        c = self.canvas
        before = set(c.find_all())
        self.combat_state = self.text(16,642,'本次 · 等待画面',11,MIDNIGHT['muted'])
        self.button('combat_full',150,628,114,'完整战斗窗口',self.orb.show_combat,height=28)
        for name,x,y,label in (('damage_dealt',16,674,'已识别造成伤害'),('damage_taken',148,674,'已识别受到伤害'),
                                ('kills_current',16,730,'本次击杀'),('kills_today',148,730,'今日击杀')):
            self.text(x,y,label,11,MIDNIGHT['muted'])
            setattr(self,name,self.text(x,y+24,'—',20,number=True))
        self.combat_vitals = {}
        for name,y,label in (('hp',787,'HP'),('mp',811,'MP')):
            self.combat_vitals[name] = self.text(16,y,f'{label} 消耗 — · 恢复 —',11,MIDNIGHT['muted'])
        self.line((16,830,264,830))
        self.text(16,848,'击杀分类',12)
        self.button('kill_scope',100,834,64,self.kill_scope,self.toggle_kill_scope,height=27)
        self.button('kill_next',174,834,90,'下一页',self.next_kill_page,height=27)
        self.kill_tiles = []
        for y in (881,927):
            pic = c.create_image(self.p(16),self.p(y),anchor='w')
            name = self.text(64,y-9,'等待怪物画面',11)
            number = self.text(64,y+11,'',13,MIDNIGHT['accent'],number=True)
            self.kill_tiles.append((pic,name,number))
        self.kill_hint = self.text(16,959,'',10,MIDNIGHT['muted'])
        self.line((16,972,264,972))
        for item in set(c.find_all())-before:
            c.addtag_withtag('combat',item)
        c.itemconfigure('combat',state='hidden')

    def _bind_handles(self):
        for name in ('panel_title','panel_subtitle','session_state','status_dot','timer',
                     'live_value','live_hour','current_value','current_percent','progress',
                     'total','today','minute','detail','toggle_tag','inline_rates',
                     'rate_labels','rate_progress','curve_caption','bar_caption'):
            setattr(self.orb,name,getattr(self,name))
        self.orb.panel_canvas = self.canvas

    def set_simplified(self, enabled, *, refresh=True):
        enabled = bool(enabled)
        if self.simplified == enabled:
            return
        if refresh and self.orb.panel_level and self.orb.panel_level.active:
            self.orb.panel_level.finish()
        if enabled:
            if refresh:
                self.window.update_idletasks()
                self.orb.config['panel_full_size'] = [self.window.winfo_width()/self.scale,
                                                     self.window.winfo_height()/self.scale]
            self.full_scroll = self.canvas.yview()[0]
            self.full_item_states = {item:self.canvas.itemcget(item,'state')
                                    for item in self.canvas.find_withtag('full-only')}
            self.canvas.itemconfigure('full-only',state='hidden')
        else:
            for item,state in self.full_item_states.items():
                self.canvas.itemconfigure(item,state=state)
        self.simplified = enabled
        if enabled:
            self.footer.place_forget()
        else:
            self.footer.place(relx=0,rely=1,anchor='sw',relwidth=1,height=self.p(FOOTER))
        self.canvas.yview_moveto(0)
        if refresh:
            self.orb.paint_panel()
            self.orb.paint_minutes()
            self.orb.refresh_panel_gains()
        # Painting can reflow a newly changed status note. Restore the user's
        # full window size and scroll after that update, not before it.
        self._reflow(restore_size=not enabled)
        if not enabled:
            self.canvas.yview_moveto(self.full_scroll)
        if refresh:
            self.simple_switch.focus_set()

    def _reflow(self, *, restore_size=False):
        total = CONTENT_HEIGHT + SOUND_BAR_HEIGHT + (COMBAT_EXTRA if self.expanded else 0) + self.note_extra
        if self.simplified:
            total = SIMPLE_HEIGHT - SOUND_BAR_HEIGHT
        self.content_height = total
        max_height = max(self.p(FOOTER+120), self.monitor['height']-36)
        height = min(self.p(HEIGHT + (COMBAT_EXTRA if self.expanded else 0)),max_height)
        width = self.p(WIDTH)
        if self.simplified:
            height = min(self.p(SIMPLE_HEIGHT),max_height)
        elif restore_size:
            saved = self.orb.config.get('panel_full_size')
            if (isinstance(saved,list) and len(saved)==2 and all(
                    isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
                    and 120 <= v <= 10000 for v in saved)):
                width,height = min(self.p(saved[0]),self.monitor['width']),min(self.p(saved[1]),max_height)
        self.window.geometry(f'{width}x{height}')
        self._schedule_region()
        self.canvas.configure(scrollregion=(0,0,self.p(WIDTH),self.p(total)))
        self._sync_viewport(height)
        if self.window.winfo_viewable():
            x = max(self.monitor['left'],min(self.window.winfo_x(),self.monitor['left']+self.monitor['width']-width))
            y = max(self.monitor['top'],min(self.window.winfo_y(),self.monitor['top']+self.monitor['height']-height-10))
            self.orb.position(self.window,x,y)

    def _sync_viewport(self, height):
        """Keep added charts reachable when restoring a smaller saved window."""
        self.visible_height = height/self.scale
        footer = 0 if self.simplified else FOOTER
        self.sound_bar.place(relx=0,rely=1,y=-self.p(footer),anchor='sw',relwidth=1,
                             height=self.p(SOUND_BAR_HEIGHT))
        self.sound_bar.lift()
        self.layout_boxes['footer'] = (0,self.visible_height-footer,WIDTH,footer)
        if not self.simplified and height < self.p(self.content_height):
            self.scrollbar.place(x=self.p(WIDTH-12),y=self.p(71),width=self.p(10),height=height-self.p(FOOTER+SOUND_BAR_HEIGHT+73))
            self.scrollbar.lift()
        else:
            self.scrollbar.place_forget()
            self.canvas.yview_moveto(0)

    def _mapped(self,event):
        if event.widget is self.window:
            self.region_token = None
            self._schedule_region()

    def _schedule_region(self,event=None):
        if self.closed or (event is not None and event.widget is not self.window):
            return
        if self.region_after is None:
            self.region_after = self.window.after_idle(self._round_window)

    def _round_window(self):
        """Clip the borderless Windows surface to B's 13px corners."""
        self.region_after = None
        if self.closed:
            return
        try:
            user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
            handle = ctypes.c_void_p
            user.GetAncestor.argtypes = [handle,ctypes.c_uint]
            user.GetAncestor.restype = handle
            user.SetWindowRgn.argtypes = [handle,handle,ctypes.c_int]
            user.SetWindowRgn.restype = ctypes.c_int
            gdi.CreateRoundRectRgn.argtypes = [ctypes.c_int]*6
            gdi.CreateRoundRectRgn.restype = handle
            gdi.DeleteObject.argtypes = [handle]
            # Tk may replace its native wrapper while realizing a geometry
            # request. Resolve the current wrapper and realized client size.
            hwnd = user.GetAncestor(self.window.winfo_id(),2)
            width,height = self.window.winfo_width(),self.window.winfo_height()
            token = (hwnd,width,height,self.scale)
            if token == self.region_token or width <= 1 or height <= 1:
                return
            self._sync_viewport(height)
            region = gdi.CreateRoundRectRgn(0,0,width+1,height+1,self.p(26),self.p(26))
            if region:
                # Successful SetWindowRgn transfers region ownership to Windows.
                if user.SetWindowRgn(hwnd,region,1):
                    self.region_token = token
                else:
                    gdi.DeleteObject(region)
        except (AttributeError,OSError,tk.TclError):
            pass

    def toggle_combat(self):
        self.set_expanded(not self.expanded)

    def set_expanded(self, expanded, *, refresh=True):
        if expanded == self.expanded:
            return
        if refresh and self.orb.panel_level and self.orb.panel_level.active:
            self.orb.panel_level.finish()
        self.expanded = expanded
        self.canvas.itemconfigure('combat',state='normal' if self.expanded and not self.simplified else 'hidden')
        if self.simplified:
            for item in self.canvas.find_withtag('combat'):
                self.full_item_states[item] = 'normal' if expanded else 'hidden'
        self.canvas.itemconfigure(self.chevron,image=self.icon('chevron_up' if expanded else 'chevron'))
        self.canvas.move('tail',0,self.p(COMBAT_EXTRA if self.expanded else -COMBAT_EXTRA))
        self._reflow()
        if refresh:
            self.paint_combat()
            self.orb.paint_minutes()
            self.orb.refresh_panel_gains()

    def toggle_kill_scope(self):
        self.kill_scope = '本次' if self.kill_scope=='今日' else '今日'
        self.orb.kill_scope = self.kill_scope
        self.kill_page = 0
        self.controls['kill_scope'].configure(text=self.kill_scope)
        self.paint_combat()

    def next_kill_page(self):
        self.kill_page += 1
        self.paint_combat()

    def _wheel(self,event):
        if self.simplified:
            return 'break'
        if self.content_height > self.visible_height:
            self.canvas.yview_scroll(-int(event.delta/120),'units')
            return 'break'

    def _reveal(self,item):
        if self.simplified:
            return
        if self.content_height <= self.visible_height:
            return
        y = self.canvas.coords(item)[1]/self.scale
        top = self.canvas.canvasy(0)/self.scale
        if y < top or y+32 > top+self.visible_height-FOOTER-SOUND_BAR_HEIGHT:
            target = max(0,y-self.visible_height+FOOTER+SOUND_BAR_HEIGHT+42) if y>=top else max(0,y-10)
            self.canvas.yview_moveto(target/self.content_height)

    def _drag_start(self,event):
        if self.canvas.canvasy(event.y) <= self.p(69):
            self.drag_origin = (event.x_root,event.y_root,self.window.winfo_x(),self.window.winfo_y())
            self.drag_monitor = self.monitor
        elif self.options:
            self.toggle_options()

    def _drag_move(self,event):
        if not self.drag_origin:
            return
        from game_capture import choose_monitor, get_monitors
        px,py,x,y = self.drag_origin
        x,y = x+event.x_root-px,y+event.y_root-py
        monitor = choose_monitor(dict(left=event.x_root,top=event.y_root,width=1,height=1),get_monitors())
        self.drag_monitor = monitor
        x = max(monitor['left'],min(x,monitor['left']+monitor['width']-self.window.winfo_width()))
        y = max(monitor['top'],min(y,monitor['top']+monitor['height']-self.window.winfo_height()))
        self.orb.position(self.window,x,y)

    def _drag_end(self,event):
        if not self.drag_origin:
            return
        self.drag_origin = None
        monitor = self.drag_monitor or self.monitor
        self.drag_monitor = None
        if monitor != self.monitor:
            self.orb.refit_panel(monitor,self.window.winfo_x(),self.window.winfo_y())

    def toggle_options(self):
        if self.options:
            self.options.destroy()
            self.options = None
            self.opacity_scale = None
            return
        frame = self.options = tk.Frame(self.canvas,bg=MIDNIGHT['raised'],
            highlightthickness=1,highlightbackground=MIDNIGHT['line'])
        frame.place(x=self.p(12),y=self.p(69),width=self.p(261),height=self.p(128))
        tk.Label(frame,text='悬浮球透明度',bg=MIDNIGHT['raised'],fg=MIDNIGHT['ink'],
                 font=(FONT,-self.p(12))).place(x=self.p(12),y=self.p(9))
        slider = tk.Scale(frame,from_=45,to=100,resolution=1,orient='horizontal',
            bg=MIDNIGHT['raised'],fg=MIDNIGHT['ink'],troughcolor=MIDNIGHT['track'],
            activebackground=MIDNIGHT['accent'],highlightthickness=1,
            highlightbackground=MIDNIGHT['raised'],highlightcolor=MIDNIGHT['accent'],
            bd=0,sliderrelief='flat',font=(NUMBER_FONT,-self.p(11)),takefocus=True)
        slider.set(round(self.orb.alpha*100))
        slider.configure(command=self.orb.set_opacity)
        self.opacity_scale = slider
        slider.place(x=self.p(12),y=self.p(31),width=self.p(235),height=self.p(69))
        self.button('recognition',12,88,235,'打开识别设置',self.orb.show_settings,height=28,parent=frame)
        slider.focus_set()

    def toggle_settings(self):
        self.toggle_options()

    def show_review(self):
        view = getattr(self.orb, 'review_view', None)
        if view is not None:
            view.show_details()

    def toggle_flower_sound(self):
        backend = self.orb.backend
        service = getattr(backend, 'flower', None)
        if service is None:
            return
        backend.flower_music.set(not service.music)
        if backend.flower_music.get():
            backend.flower_enabled.set(True)
        backend.save_flower_settings()
        self.paint_flower_sound()

    def test_flower_sound(self):
        service = getattr(self.orb.backend, 'flower', None)
        if service is not None:
            service.sound.play(test=True)
        self.paint_flower_sound()

    def paint_flower_sound(self):
        if not hasattr(self, 'sound_label'):
            return
        backend = self.orb.backend
        service = getattr(backend, 'flower', None)
        music = bool(service is not None and service.music)
        enabled = bool(service is not None and service.enabled)
        error = service.sound.error if service is not None else None
        playing = bool(service is not None and
                       time.monotonic() < service.sound.playing_until)
        if not music:
            state, color = '已关闭', MIDNIGHT['muted']
        elif not enabled:
            state, color = '已开 / 提醒关闭', MIDNIGHT['warning']
        elif not backend.running:
            state, color = '已开 / 已暂停', MIDNIGHT['warning']
        elif error:
            state, color = '已开 / 播放失败', MIDNIGHT['warning']
        else:
            state, color = '已开启', MIDNIGHT['success']
        key = (state, color, music, playing, service is not None)
        if key != self.sound_status_key:
            self.sound_label.configure(text=f'花 Buff 声音：{state}',fg=color)
            self.controls['flower_indicator'].configure(text='花声已开启' if music else '花声已关闭',
                fg=color,state='normal' if service is not None else 'disabled')
            self.controls['flower_sound'].configure(text='关闭' if music else '开启',
                state='normal' if service is not None else 'disabled')
            self.controls['flower_test'].configure(text='播放中' if playing else '试听',
                state='disabled' if playing or service is None else 'normal')
            self.sound_status_key = key

    def paint_flower(self, buff, running):
        self.paint_flower_sound()
        hud = buff.get('hud_png')
        active = buff['enabled'] and running and (bool(hud) or buff['state'] in ('active','soon','present'))
        ended = (buff['enabled'] and running and not active and buff.get('absence_confirmed')
                 and buff.get('last_ended_at') is not None)
        self.canvas.itemconfigure('flower-ended', state='normal' if ended else 'hidden')
        if ended:
            self.canvas.itemconfigure(self.flower_ended, text=buff.get('last_ended_elapsed_text', '—'))
        prediction = buff.get('next_application') if buff['enabled'] and running and not active else None
        self.canvas.itemconfigure('flower-prediction', state='normal' if prediction else 'hidden')
        if prediction:
            self.canvas.itemconfigure(self.flower_prediction_label, text=prediction['label'])
            self.canvas.itemconfigure(self.flower_prediction, text=prediction['text'])
        self.canvas.itemconfigure('flower', state='normal' if active else 'hidden')
        if not active:
            self.flower_reference_key = self.flower_reference_photo = None
            return
        if hud:
            if hud != self.flower_hud_key:
                with Image.open(io.BytesIO(base64.b64decode(hud))) as source:
                    # Keep the game's pixel size whenever it fits the slot.
                    # Fractional upscaling changes the original bitmap font.
                    width = min(source.width, self.p(48))
                    picture = source.resize((width, round(source.height*width/source.width)), Image.Resampling.NEAREST)
                    self.flower_hud_photo = ImageTk.PhotoImage(picture, master=self.canvas)
                self.flower_hud_key = hud
            self.canvas.coords(self.flower_icon, self.p(244)-self.flower_hud_photo.width()/2, self.p(105))
            self.canvas.itemconfigure(self.flower_icon, image=self.flower_hud_photo)
            self.flower_display_photo = self.flower_hud_photo
            for item in [self.flower_timer, *self.flower_outline]:
                self.canvas.itemconfigure(item, state='hidden')
            return
        reference = buff.get('hud_reference')
        reference_photo = None
        if reference:
            key = (reference['png'], tuple(reference.get('box') or ()),
                   tuple(reference.get('hud_box') or ()), reference.get('minutes'))
            if key != self.flower_reference_key:
                with Image.open(io.BytesIO(base64.b64decode(reference['png']))) as source:
                    picture = flower_timer_background(source, reference, self.flower_anchor)
                    if picture is not None:
                        width = min(source.width, self.p(48))
                        picture = picture.resize((width, round(source.height*width/source.width)), Image.Resampling.NEAREST)
                        self.flower_reference_photo = ImageTk.PhotoImage(picture, master=self.canvas)
                    else:
                        self.flower_reference_photo = None
                self.flower_reference_key = key
            reference_photo = self.flower_reference_photo
        remaining = buff.get('remaining_seconds')
        if reference_photo is not None:
            picture = reference_photo
        elif active and remaining is not None:
            fraction = max(0, min(1, remaining/120))
            key = round(fraction*self.flower_base.height, 2)
            if key != self.flower_shadow_key:
                self.flower_shadow_photo = ImageTk.PhotoImage(flower_shadow(self.flower_base, fraction), master=self.canvas)
                self.flower_shadow_key = key
            picture = self.flower_shadow_photo
        else:
            picture = self.flower_images[active]
        left = self.p(244)-picture.width()/2 if reference_photo is not None else self.p(226)
        self.canvas.coords(self.flower_icon, left, self.p(105))
        self.canvas.itemconfigure(self.flower_icon,image=picture)
        self.flower_display_photo = picture
        if reference_photo is not None:
            timer_x, timer_y = left+round(picture.width()*.033), self.p(105)+picture.height()-1
            font = ('Arial', -max(9, round(picture.height()*.3)), 'bold')
        else:
            timer_x, timer_y = self.p(228), self.p(138)
            font = (NUMBER_FONT, -self.p(12), 'bold')
        for item, (dx,dy) in zip([self.flower_timer, *self.flower_outline],
                                 ((0,0),(-1,0),(1,0),(0,-1),(0,1))):
            self.canvas.coords(item, timer_x+dx, timer_y+dy)
            self.canvas.itemconfigure(item, font=font)
        timer = ''
        if buff['seconds'] is not None:
            timer = str(buff['seconds'])
        elif buff['minutes'] is not None:
            timer = str(buff['minutes'])
        timer = buff.get('timer_label', timer)
        for item in [self.flower_timer, *self.flower_outline]:
            self.canvas.itemconfigure(item,text=timer)
        self.canvas.itemconfigure(self.flower_timer,fill='#ffdf53' if buff['seconds'] is not None else '#ffffff')

    def _flower_tick(self):
        self.flower_after = None
        if self.closed:
            return
        try:
            if self.window.winfo_viewable():
                service = getattr(self.orb.backend, 'flower', None)
                if service is not None:
                    self.paint_flower(service.snapshot(), self.orb.backend.running)
        finally:
            if not self.closed:
                self.flower_after = self.window.after(100, self._flower_tick)

    def paint(self, snapshot, window_display):
        b,c = self.orb.backend,self.canvas
        state, _ = self.orb.state(snapshot)
        rate = snapshot['primary']
        retrying = snapshot.get('display_state') in ('retrying','held')
        restored = snapshot.get('display_state')=='restored'
        visibility_paused = snapshot.get('display_state')=='visibility_paused'
        held = retrying or restored or visibility_paused
        color = MIDNIGHT['success'] if state=='识别正常' else MIDNIGHT['muted'] if state=='已暂停' else MIDNIGHT['warning']
        if state=='采样中':
            state = f"采样 {math.floor(rate['observed_seconds']*10)/10:.1f} / 60 秒"
        self.fit(self.session_state,state,11,130,color,number=False)
        flower = getattr(b, 'flower', None)
        if flower is not None:
            self.paint_flower(flower.snapshot(), b.running)
        c.itemconfigure(self.status_dot,fill=color)
        elapsed = int(b.tracker.elapsed)
        self.fit(self.timer,f'{elapsed//3600:02}:{elapsed//60%60:02}:{elapsed%60:02}',17,108)
        minute,_ = b.tracker.rates()
        known = b.tracker.previous is not None
        totals_known = known or bool(getattr(b,'records',None)) or b.tracker.total>0 or b.tracker.elapsed>0
        fresh = known and b.running and not held and b.fresh_reading()
        self.fit(self.total,f'{b.tracker.total:,.0f}' if totals_known else '—',18,108)
        self.fit(self.minute,f'{minute:,.0f}' if totals_known else '—',18,104)
        days = b.history.days()
        today_key = local_day(time.time())
        self.daily_rows = daily_chart_rows(days,today_key)
        today = next((r['gain'] for r in days if r['day']==today_key),0)
        self.fit(self.today,f'{today:,}',18,108)
        realtime,prefix = rate['value'],rate_prefix(rate,held)
        self.fit(self.live_value,f'{prefix}{realtime:,.0f}' if realtime is not None else '—',48,198,
                 MIDNIGHT['warning'] if held else MIDNIGHT['ink'])
        projected = f'{prefix}{realtime*60:,.0f}' if realtime is not None else '—'
        self.fit(self.live_hour,f'折算 {projected} / 时',11,181,
                 MIDNIGHT['warning'] if held else MIDNIGHT['muted'],number=False)
        current_exp = snapshot.get('current_exp',b.tracker.previous if fresh else None)
        pct = snapshot.get('current_percent',b.latest.percent if fresh and b.latest else None)
        percent_minute, percent_hour = percent_rates(realtime,current_exp,pct,snapshot.get('current_cap'))
        for item,value,unit in ((self.percent_minute,percent_minute,'分'),
                                (self.percent_hour,percent_hour,'时')):
            label = f'{prefix}{value:,.2f} % / {unit}' if value is not None else f'— % / {unit}'
            self.fit(item,label,12,118,MIDNIGHT['warning'] if held else MIDNIGHT['muted'],number=False)
        eta = level_up_minutes(realtime,current_exp,pct,snapshot.get('current_cap'))
        eta_text = format_level_eta(eta)
        if eta is not None and prefix:
            eta_text = f'≤ {eta_text}'
        self.fit(self.eta_label,'上次估算' if held else '预计升级',12,72,
                 MIDNIGHT['warning'] if held else MIDNIGHT['muted'],number=False)
        self.fit(self.eta_value,eta_text,12,164,
                 MIDNIGHT['warning'] if held else MIDNIGHT['ink'],number=False)
        self.toggle_tag.configure(text=' 处理变化' if b.tracker.blocked else ' 暂停' if b.running else ' 继续',
            image=self.icon('pause' if b.running else 'play',MIDNIGHT['surface']))
        for seconds,item in self.inline_rates.items():
            sample = window_display(snapshot,seconds)
            controls = self.rate_progress[seconds]
            value_color = MIDNIGHT['warning'] if sample['retrying'] or sample['restored'] or sample.get('interrupted') else MIDNIGHT['ink'] if sample['available'] else MIDNIGHT['muted']
            self.fit(item,sample['number'],19,72,value_color)
            x,y,width = controls['x'],controls['y'],controls['width']
            c.coords(controls['fill'],self.p(x),self.p(y),self.p(x+width*sample['ratio']),self.p(y))
            c.itemconfigure(controls['fill'],state='normal' if sample['ratio']>0 else 'hidden',fill=value_color)
            c.itemconfigure(controls['caption'],text=sample['caption'],fill=value_color if held else MIDNIGHT['muted'])
        if getattr(self,'simplified',False):
            return
        self.fit(self.current_value,f'{current_exp:,}' if current_exp is not None else '—',27,170,
                 MIDNIGHT['warning'] if held else MIDNIGHT['ink'])
        self.fit(self.current_percent,f'{pct:.2f}%' if pct is not None else '待识别',13,70,
                 MIDNIGHT['warning'] if held else MIDNIGHT['muted'],number=pct is not None)
        level = getattr(b.tracker,'level',None)
        self.fit(self.level,f'Lv.{level}' if level is not None else 'Lv.—',12,36)
        x,y,width = self.exp_box
        c.coords(self.progress,self.p(x),self.p(y),self.p(x+width*max(0,min(100,pct or 0))/100),self.p(y))
        c.itemconfigure(self.progress,state='normal' if pct is not None else 'hidden')
        if b.tracker.blocked:
            note='经验下降已暂停 · 点击“处理变化”确认升级或跳过'
        elif visibility_paused:
            note=('切屏暂停 · 已保留采样进度' if snapshot.get('visibility_preserved')
                  else '切屏暂停 · 等待新的可信读数')
        elif restored:
            note='已恢复上次分均与采样进度 · 等待新读数，离线时间不计入'
        elif not b.running:
            note='已暂停 · 历史记录已保存'
        elif retrying:
            action='核验等级变化' if getattr(getattr(b,'auto_level',None),'wait_since',None) is not None else '等待读数'
            note=f"{action} · 保留 {snapshot['display_age_seconds']:.1f} 秒前数值与采样进度"
        elif not fresh:
            note='未找到游戏窗口 · 打开游戏后将自动识别' if '未找到' in b.status.get() else '等待有效读数 · 请保持游戏经验栏可见'
            if getattr(getattr(b,'auto_level',None),'wait_since',None) is not None:
                note='正在核验等级变化 · 连续多帧确认后继续'
        elif getattr(b.tracker,'level_gaps',0):
            note='≥ 仅含已确认经验 · 升级尾段未知，原采样进度保留'
        else:
            note=''
        c.itemconfigure(self.detail,text=note,fill=MIDNIGHT['muted'] if fresh else color)
        # The design reserves one note line; longer status messages grow naturally.
        box=c.bbox(self.detail)
        extra=max(0,math.ceil((box[3]-box[1])/self.scale)-15) if note and box else 0
        if extra!=self.note_extra:
            self.note_extra=extra
            self._reflow()
        self.paint_combat()

    def paint_combat(self):
        if getattr(self,'simplified',False):
            return
        c = self.canvas
        service = getattr(self.orb.backend,'combat',None)
        known = service is not None and service.tracker.frame_count>0
        fresh = bool(service and service.running and service.last_reading and time.time()-service.last_reading<2)
        totals = service.tracker.totals if service else {}
        for name,controls in self.hud_items.items():
            reading = service.tracker.vitals[name] if fresh else None
            self.fit(controls['value'],f'{reading[0]:,} / {reading[1]:,}' if reading else '—',13,157)
            ratio = max(0,min(1,reading[0]/reading[1])) if reading and reading[1] else 0
            c.itemconfigure(controls['percent'],text=f'{ratio:.0%}' if reading else '—')
            x,y,width = controls['x'],controls['y'],controls['width']
            c.coords(controls['bar'],self.p(x),self.p(y),self.p(x+width*ratio),self.p(y))
            c.itemconfigure(controls['bar'],state='normal' if reading and ratio>0 else 'hidden')
        kills = service.kill_summary() if service and hasattr(service,'kill_summary') else None
        current = (kills or {}).get('totals',{})
        today = (kills or {}).get('today',current)
        self.fit(self.kill_summary,f'本次击杀 {sum(current.values()):,}',11,114,number=False)
        if not self.expanded:
            return
        c.itemconfigure(self.combat_state,text='本次 · 画面估算' if fresh else '本次 · 已暂停' if service and not service.running else '本次 · 等待画面')
        for name in ('damage_dealt','damage_taken'):
            self.fit(getattr(self,name),format_damage(totals.get(name,0)) if known else '—',20,116)
        self.fit(self.kills_current,f'{sum(current.values()):,}',20,116)
        self.fit(self.kills_today,f'{sum(today.values()):,}',20,116)
        for name,item in self.combat_vitals.items():
            spent = format_damage(totals.get(name+'_spent',0)) if known else '—'
            restored = format_damage(totals.get(name+'_restored',0)) if known else '—'
            self.fit(item,f'{name.upper()} 消耗 {spent} · 恢复 {restored}',11,249,MIDNIGHT['muted'],number=False)
        counts = today if self.kill_scope=='今日' else current
        entries = sorted(((name,value) for name,value in counts.items() if value>0),key=lambda row:(row[0]=='未识别怪物',-row[1],row[0]))
        pages = max(1,(len(entries)+1)//2)
        self.kill_page %= pages
        self.kill_photos=[]
        for index,(pic,name,number) in enumerate(self.kill_tiles):
            offset=self.kill_page*2+index
            if offset<len(entries):
                label,count=entries[offset]
                photo=self.kill_portraits.get(label,self.p(40))
                self.kill_photos.append(photo)
                c.itemconfigure(pic,image=photo,state='normal')
                self.fit(name,label,11,192,number=False)
                c.itemconfigure(number,text=f'{count:,} 只')
            else:
                c.itemconfigure(pic,state='hidden')
                c.itemconfigure(name,text='等待怪物画面' if not entries and index==0 else '')
                c.itemconfigure(number,text='')
        c.itemconfigure(self.kill_hint,text=f'{self.kill_scope} · {self.kill_page+1}/{pages} 页 · 灰色为未匹配素材')
        self.controls['kill_next'].configure(state='normal' if pages>1 else 'disabled')

    def paint_minutes(self, curve, bars, time_range, day_curve=()):
        if getattr(self,'simplified',False):
            return
        offset = COMBAT_EXTRA if self.expanded else 0
        for name,rows,is_bars in (('curve',curve,False),('bars',bars,True),('daily',self.daily_rows,True)):
            x,y,width,height = self.chart_boxes[name]
            plot(self.canvas,(x,y+offset,width,height),rows,bars=is_bars,scale=self.scale,
                 tag=name,time_range=None if is_bars else time_range,palette=MIDNIGHT,font_size=9,
                 bar_labels=is_bars,bar_slots=7 if name=='daily' else 12)
        x,y,width,height=self.chart_boxes['daycurve']
        plot(self.canvas,(x,y+offset,width,height),day_curve,scale=self.scale,tag='daycurve',
             palette=MIDNIGHT,font_size=9,indexed=True,max_gap=None)
        self.canvas.itemconfigure(self.day_caption,text=f'北京时间 · 已记录 {len(day_curve)} 分钟')

    def gain_lanes(self):
        if self.simplified:
            return {}
        lanes = {'exp':(262,350,100,MIDNIGHT['accent'],8,'e')}
        if self.expanded:
            lanes.update(damage_dealt=(132,685,80,MIDNIGHT['accent'],8,'e'),
                         damage_taken=(264,685,80,'#c293a5',8,'e'))
        return lanes

    def close(self):
        self.closed = True
        if self.flower_after is not None:
            try:
                self.window.after_cancel(self.flower_after)
            except tk.TclError:
                pass
            self.flower_after = None
        if self.region_after is not None:
            try:
                self.window.after_cancel(self.region_after)
            except tk.TclError:
                pass
            self.region_after = None
        for event,binding in self.window_bindings.items():
            try:
                self.window.unbind(event,binding)
            except tk.TclError:
                pass
        self.window_bindings.clear()
        if self.options:
            self.options.destroy()
            self.options = None
            self.opacity_scale = None
