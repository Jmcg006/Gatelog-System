"""LogbookApp: the whole GateLog system in one Tkinter program.

Welcome screen -> Visitor (register + get QR pass)  or  Admin/Staff (login + gate tools).
"""
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from .models import Visitor, VisitorPass

# ------------------------------------------------------------------ design tokens
NAVY, NAVY_HOVER = "#1F3A5F", "#2D4F7C"
BG, WHITE, BORDER, TINT = "#F4F6FA", "#FFFFFF", "#D5DCE8", "#E8EEF7"
TEXT, LABEL, MUTED = "#1F2937", "#374151", "#6B7280"
GREEN, RED, AMBER, GREY, ORANGE = "#1B8A3A", "#B91C1C", "#B7791F", "#6B7280", "#C05621"
STATUS_COLORS = {"VALID": GREEN, "TIME OUT": GREEN, "TIME IN": GREEN, "INSIDE": AMBER,
                 "USED": GREY, "EXPIRED": ORANGE, "CANCELLED": RED, "INVALID": RED}
FONT = "Segoe UI"
PAGE_PAD = 24          # space between the window edge and page content


# ------------------------------------------------------------------ helpers
def make_tree(parent, columns, height=12):
    """Table with scrollbars. columns = [(id, heading, width), ...]"""
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                        height=height, selectmode="browse")
    for cid, head, width in columns:
        tree.heading(cid, text=head, anchor="w")
        tree.column(cid, width=width, minwidth=40, anchor="w", stretch=True)
    ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    tree.grid(row=0, column=0, sticky="nsew")
    ys.grid(row=0, column=1, sticky="ns")
    xs.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    tree.tag_configure("odd", background="#F3F6FB")
    return frame, tree


def fill_tree(tree, rows, id_of, values_of):
    tree.delete(*tree.get_children())
    for i, row in enumerate(rows):
        tree.insert("", "end", iid=str(id_of(row)), values=values_of(row),
                    tags=("odd",) if i % 2 else ())


def selected_id(tree, what="a row"):
    sel = tree.selection()
    if not sel:
        messagebox.showinfo("GateLog", f"Please select {what} first.")
        return None
    return int(sel[0])


def center_window(win, parent=None, width=None, height=None):
    """Center a window on the screen, or over its parent window."""
    win.update_idletasks()
    w = width or win.winfo_reqwidth()
    h = height or win.winfo_reqheight()
    if parent is not None:
        top = parent.winfo_toplevel()
        x = top.winfo_rootx() + (top.winfo_width() - w) // 2
        y = top.winfo_rooty() + (top.winfo_height() - h) // 3
    else:
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 3
    win.geometry(f"{w}x{h}+{max(x, 0)}+{max(y, 0)}")


def labeled_entry(parent, row, label, var, show="", style="Card.TLabel", last=False):
    """Label above a full-width entry (two grid rows). Keeps every form perfectly aligned."""
    ttk.Label(parent, text=label, style=style).grid(row=row * 2, column=0, sticky="w")
    entry = ttk.Entry(parent, textvariable=var, show=show)
    entry.grid(row=row * 2 + 1, column=0, sticky="ew", pady=(4, 0 if last else 14))
    return entry


class Card(tk.Frame):
    """White panel with a border and an optional title. Put content in `card.body`."""

    def __init__(self, parent, title="", padding=22):
        super().__init__(parent, bg=WHITE, highlightbackground=BORDER, highlightcolor=BORDER,
                         highlightthickness=1)
        if title:
            tk.Label(self, text=title, bg=WHITE, fg=NAVY, font=(FONT, 12, "bold"),
                     anchor="w").pack(fill="x", padx=padding, pady=(padding - 4, 0))
            tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=padding, pady=(10, 0))
        self.body = ttk.Frame(self, style="Card.TFrame", padding=padding)
        self.body.pack(fill="both", expand=True)
        self.body.columnconfigure(0, weight=1)


# --------------------------------------------------------- reusable visitor form
class VisitorForm(ttk.Frame):
    """Type + name + the extra questions of that visitor type (built from the subclasses)."""

    def __init__(self, parent):
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(0, weight=1)
        self.type_var = tk.StringVar(value=Visitor.types()[0])
        self.name_var = tk.StringVar()
        self.vars = {}
        ttk.Label(self, text="I am a", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        box = ttk.Combobox(self, textvariable=self.type_var, values=Visitor.types(), state="readonly")
        box.grid(row=1, column=0, sticky="ew", pady=(4, 14))
        box.bind("<<ComboboxSelected>>", lambda e: self._build_fields())
        labeled_entry(self, 1, "Full name", self.name_var)
        self.fields = ttk.Frame(self, style="Card.TFrame")
        self.fields.grid(row=4, column=0, sticky="ew")
        self.fields.columnconfigure(0, weight=1)
        self._build_fields()

    def _build_fields(self):
        for w in self.fields.winfo_children():
            w.destroy()
        self.vars = {}
        for r, (key, label) in enumerate(Visitor.fields_for(self.type_var.get())):
            self.vars[key] = tk.StringVar()
            labeled_entry(self.fields, r, label, self.vars[key])

    def build_visitor(self):
        """Returns the right Visitor subclass object, or raises ValueError."""
        info = {k: v.get() for k, v in self.vars.items()}
        return Visitor.create(self.type_var.get(), self.name_var.get(), **info)

    def clear(self):
        self.name_var.set("")
        for v in self.vars.values():
            v.set("")


# ------------------------------------------------------------------ camera
class CameraScanner(tk.Toplevel):
    """Opens the webcam and reads a QR code. Calls on_code(text) once."""

    def __init__(self, parent, on_code):
        super().__init__(parent, bg=BG)
        self.title("Scan QR with camera")
        self.on_code = on_code
        self._job = None
        self._cap = None
        try:
            import cv2
        except ImportError:
            messagebox.showerror("GateLog", "Camera scanning needs OpenCV:\n\npip install opencv-python",
                                 parent=parent)
            self.destroy()
            return
        self.cv2 = cv2
        self._cap = cv2.VideoCapture(0)
        if not self._cap.isOpened():
            messagebox.showerror("GateLog", "No camera found. Use a USB scanner or type the code.",
                                 parent=parent)
            self._release()
            self.destroy()
            return
        self._detector = cv2.QRCodeDetector()
        self.resizable(False, False)
        self.video = tk.Label(self, bg=BG)
        self.video.pack(padx=16, pady=(16, 8))
        ttk.Label(self, text="Hold the QR pass in front of the camera.", style="Muted.TLabel").pack()
        ttk.Button(self, text="Cancel", command=self.close).pack(pady=(10, 16))
        self.protocol("WM_DELETE_WINDOW", self.close)
        center_window(self, parent)
        self._tick()

    def _tick(self):
        try:
            ok, frame = self._cap.read()
            if ok:
                data, _, _ = self._detector.detectAndDecode(frame)
                if data:
                    code = data
                    self.close()
                    self.on_code(code)
                    return
                rgb = self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB)
                img = Image.fromarray(rgb)
                img.thumbnail((520, 390))
                self._photo = ImageTk.PhotoImage(img)
                self.video.configure(image=self._photo)
        except Exception:
            self.close()
            return
        self._job = self.after(30, self._tick)

    def _release(self):
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def close(self):
        if self._job:
            self.after_cancel(self._job)
            self._job = None
        self._release()
        self.destroy()


# ------------------------------------------------------------------ screens
class Screen(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app, self.db = app, app.db

    def header(self, title, sub="", left=None, right=None):
        bar = tk.Frame(self, bg=NAVY, height=72)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        if left:
            self._header_button(bar, left).pack(side="left", padx=(PAGE_PAD - 8, 0))
        box = tk.Frame(bar, bg=NAVY)
        box.pack(side="left", padx=(PAGE_PAD if not left else 12, 0), fill="y")
        tk.Label(box, text=title, bg=NAVY, fg=WHITE, font=(FONT, 16, "bold")).pack(anchor="w", pady=(14, 0))
        if sub:
            tk.Label(box, text=sub, bg=NAVY, fg="#BFD0E6", font=(FONT, 9)).pack(anchor="w")
        if right:
            self._header_button(bar, right).pack(side="right", padx=(0, PAGE_PAD - 8))

    @staticmethod
    def _header_button(bar, spec):
        return tk.Button(bar, text=spec[0], command=spec[1], bg=NAVY, fg=WHITE, relief="flat",
                         activebackground=NAVY_HOVER, activeforeground=WHITE, cursor="hand2",
                         font=(FONT, 10), padx=12, pady=6, bd=0)

    def on_close(self):
        pass


class WelcomeScreen(Screen):
    def __init__(self, parent, app):
        super().__init__(parent, app)
        center = tk.Frame(self, bg=BG)
        center.place(relx=0.5, rely=0.47, anchor="center")
        tk.Label(center, text="GateLog", bg=BG, fg=NAVY, font=(FONT, 40, "bold")).pack()
        tk.Label(center, text="Digital Visitor Monitoring System", bg=BG, fg=MUTED,
                 font=(FONT, 14)).pack(pady=(0, 6))
        tk.Label(center, text="Who is using the system?", bg=BG, fg=LABEL,
                 font=(FONT, 12)).pack(pady=(26, 16))
        row = tk.Frame(center, bg=BG)
        row.pack()
        row.columnconfigure((0, 1), uniform="cards")
        self._card(row, "Visitor", "Register and get\nyour QR pass", GREEN,
                   lambda: app.show(VisitorScreen)).grid(row=0, column=0, padx=(0, 12))
        self._card(row, "Admin / Staff", "Log in to manage\nthe gate and logs", NAVY,
                   lambda: app.show(StaffLoginScreen)).grid(row=0, column=1, padx=(12, 0))

    @staticmethod
    def _card(parent, title, text, color, command):
        card = tk.Frame(parent, bg=WHITE, highlightbackground=BORDER, highlightcolor=BORDER, highlightthickness=1)
        tk.Frame(card, bg=color, height=4).pack(fill="x")                 # colored top edge
        tk.Frame(card, bg=WHITE, width=290, height=1).pack()              # equal card width
        tk.Label(card, text=title, bg=WHITE, fg=color, font=(FONT, 18, "bold")).pack(pady=(24, 6))
        tk.Label(card, text=text, bg=WHITE, fg=MUTED, font=(FONT, 11), justify="center").pack()
        tk.Button(card, text=f"Continue as {title.split()[0]}", command=command, bg=color, fg=WHITE,
                  activebackground=color, activeforeground=WHITE, relief="flat", cursor="hand2",
                  font=(FONT, 11, "bold"), pady=10, bd=0).pack(fill="x", padx=28, pady=(22, 28))
        return card


class VisitorScreen(Screen):
    """Visitor side: fill in the form and receive a QR pass (no login needed)."""

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self.header("Visitor Registration", "Fill in the form to get your QR pass",
                    left=("< Back", lambda: app.show(WelcomeScreen)))
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=PAGE_PAD + 8, pady=PAGE_PAD)
        body.columnconfigure(0, weight=1, uniform="c")
        body.columnconfigure(1, weight=1, uniform="c")
        body.rowconfigure(0, weight=0, minsize=480)

        left = Card(body, "Your details")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.form = VisitorForm(left.body)
        self.form.grid(row=0, column=0, sticky="ew")
        ttk.Button(left.body, text="Get my QR pass", style="Accent.TButton",
                   command=self.submit).grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ttk.Label(left.body, text="Your pass is valid for 7 days and can be used once.",
                  style="CardMuted.TLabel").grid(row=2, column=0, sticky="w", pady=(10, 0))

        self.card = Card(body, "Your QR pass")
        self.card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self.right = self.card.body
        self.right.rowconfigure(0, weight=1)
        self._pil = None
        self._show_placeholder()

    def _clear_right(self):
        for w in self.right.winfo_children():
            w.destroy()

    def _show_placeholder(self):
        self._clear_right()
        ttk.Label(self.right, text="Your QR pass will appear here\nafter you submit the form.",
                  style="CardMuted.TLabel", justify="center", anchor="center").grid(
            row=0, column=0, sticky="nsew")

    def submit(self):
        try:
            visitor = self.form.build_visitor()
        except ValueError as e:
            messagebox.showwarning("Missing information", str(e))
            return
        try:
            import qrcode
        except ImportError:
            messagebox.showerror("GateLog", "QR codes need the qrcode library:\n\npip install qrcode[pil]")
            return
        vp = self.db.create_pass(visitor)
        qr = qrcode.QRCode(box_size=8, border=2)
        qr.add_data(VisitorPass.payload(vp.code))
        qr.make(fit=True)
        made = qr.make_image(fill_color="black", back_color="white")
        pil = made.get_image() if hasattr(made, "get_image") else made
        self._pil = pil.convert("RGB").resize((250, 250))
        self._photo = ImageTk.PhotoImage(self._pil)
        self._show_pass(vp)
        self.form.clear()

    def _show_pass(self, vp):
        self._clear_right()
        view = ttk.Frame(self.right, style="Card.TFrame")
        view.grid(row=0, column=0, sticky="n")
        tk.Label(view, image=self._photo, bg=WHITE, bd=0, highlightbackground=BORDER,
                 highlightthickness=1).grid(row=0, column=0, pady=(0, 12))
        ttk.Label(view, text=vp.name, style="Card.TLabel", font=(FONT, 14, "bold")).grid(row=1, column=0)
        ttk.Label(view, text=f"{vp.visitor_type}  |  {vp.details}", style="CardMuted.TLabel").grid(
            row=2, column=0, pady=(2, 0))
        tk.Label(view, text=vp.code, bg=TINT, fg=NAVY, font=("Consolas", 14, "bold"),
                 padx=16, pady=6).grid(row=3, column=0, pady=(12, 0))
        ttk.Label(view, text=f"Valid until {vp.expires_at}", style="CardMuted.TLabel").grid(
            row=4, column=0, pady=(8, 0))
        ttk.Label(view, text="Show this QR to the guard at the gate.", style="Card.TLabel",
                  foreground=GREEN).grid(row=5, column=0, pady=(4, 14))
        bar = ttk.Frame(view, style="Card.TFrame")
        bar.grid(row=6, column=0, sticky="ew")
        bar.columnconfigure((0, 1), weight=1, uniform="b")
        ttk.Button(bar, text="Save QR image", style="Accent.TButton",
                   command=lambda: self._save(vp)).grid(row=0, column=0, sticky="ew", padx=(0, 5))
        ttk.Button(bar, text="New registration", command=self._show_placeholder).grid(
            row=0, column=1, sticky="ew", padx=(5, 0))

    def _save(self, vp):
        path = filedialog.asksaveasfilename(defaultextension=".png", initialfile=f"pass_{vp.code}.png",
                                            filetypes=[("PNG image", "*.png")])
        if path:
            self._pil.save(path)
            messagebox.showinfo("GateLog", "QR image saved.")


class StaffLoginScreen(Screen):
    def __init__(self, parent, app):
        super().__init__(parent, app)
        self.header("Admin / Staff Login", "Authorized staff only",
                    left=("< Back", lambda: app.show(WelcomeScreen)))
        card = Card(self, "Log in", padding=28)
        card.place(relx=0.5, rely=0.47, anchor="center")
        card.body.columnconfigure(0, minsize=330)
        self.user, self.pw = tk.StringVar(), tk.StringVar()
        e1 = labeled_entry(card.body, 0, "Username", self.user)
        e2 = labeled_entry(card.body, 1, "Password", self.pw, show="*", last=True)
        ttk.Button(card.body, text="Log in", style="Accent.TButton", command=self.login).grid(
            row=4, column=0, sticky="ew", pady=(20, 0))
        self.msg = ttk.Label(card.body, text=" ", style="Card.TLabel", foreground=RED, anchor="center")
        self.msg.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        e1.focus_set()
        e1.bind("<Return>", lambda e: e2.focus_set())
        e2.bind("<Return>", lambda e: self.login())

    def login(self):
        staff = self.db.authenticate(self.user.get(), self.pw.get())
        if staff is None:
            self.msg.config(text="Wrong username or password.")
            self.pw.set("")
            return
        self.app.staff = staff
        self.app.show(StaffScreen)


class StaffScreen(Screen):
    STATS = [("inside", "Inside now"), ("today", "Visits today"), ("active", "Active passes")]

    def __init__(self, parent, app):
        super().__init__(parent, app)
        self.header("GateLog - Staff", f"Logged in as {app.staff.name}",
                    right=("Log out", self.logout))
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=PAGE_PAD, pady=(16, 0))
        self.stat_labels = {}
        for i, (key, label) in enumerate(self.STATS):
            bar.columnconfigure(i, weight=1, uniform="stat")
            tile = tk.Frame(bar, bg=WHITE, highlightbackground=BORDER, highlightcolor=BORDER, highlightthickness=1)
            tile.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0 if i == 2 else 8))
            num = tk.Label(tile, text="0", bg=WHITE, fg=NAVY, font=(FONT, 20, "bold"))
            num.pack(side="left", padx=(18, 10), pady=8)
            tk.Label(tile, text=label, bg=WHITE, fg=MUTED, font=(FONT, 10)).pack(side="left")
            self.stat_labels[key] = num
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=PAGE_PAD, pady=(16, PAGE_PAD))
        self.tabs = [(TimeInTab, "Time In"), (InsideTab, "Inside Now"), (LogsTab, "Visitor Logs"),
                     (PassesTab, "Passes"), (AccountsTab, "Staff")]
        for cls, label in self.tabs:
            self.nb.add(cls(self.nb, self), text=label)
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.refresh())
        self.refresh()

    def refresh_stats_only(self):
        s = self.db.stats()
        for key, label in self.stat_labels.items():
            label.config(text=str(s[key]))

    def refresh(self):
        self.refresh_stats_only()
        self.nb.nametowidget(self.nb.select()).refresh()

    def logout(self):
        self.app.staff = None
        self.app.show(WelcomeScreen)


# ------------------------------------------------------------------ staff tabs
class TimeInTab(ttk.Frame):
    def __init__(self, parent, screen):
        super().__init__(parent, padding=16)
        self.screen, self.db = screen, screen.db
        self.columnconfigure(0, weight=1, uniform="c")
        self.columnconfigure(1, weight=1, uniform="c")
        self.rowconfigure(0, weight=1)

        left = ttk.Frame(self)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        scan = Card(left, "Scan visitor pass", padding=18)
        scan.grid(row=0, column=0, sticky="ew")
        box = scan.body
        box.columnconfigure(0, weight=1)
        self.code = tk.StringVar()
        self.entry = ttk.Entry(box, textvariable=self.code, font=("Consolas", 13))
        self.entry.grid(row=0, column=0, sticky="ew")
        self.entry.bind("<Return>", lambda e: self.do_scan())
        ttk.Button(box, text="Check", style="Accent.TButton", command=self.do_scan).grid(
            row=0, column=1, padx=(8, 0))
        ttk.Button(box, text="Scan with camera", command=self.camera).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Label(box, text="USB scanner: click the box and scan, or type the pass code.",
                  style="CardMuted.TLabel").grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))

        self.result = tk.Frame(left, bg=WHITE, highlightbackground=BORDER, highlightcolor=BORDER, highlightthickness=1)
        self.result.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        self.res_status = tk.Label(self.result, text="READY", bg=GREY, fg=WHITE, font=(FONT, 20, "bold"), pady=10)
        self.res_status.pack(fill="x")
        self.res_msg = tk.Label(self.result, text="Scan a pass to begin.", bg=WHITE, fg=TEXT,
                                font=(FONT, 11, "bold"), wraplength=380, justify="left")
        self.res_msg.pack(anchor="w", padx=18, pady=(14, 4))
        self.res_info = tk.Label(self.result, text="", bg=WHITE, fg=LABEL, font=(FONT, 10),
                                 justify="left", wraplength=380)
        self.res_info.pack(anchor="w", padx=18, pady=(0, 12))
        self.btn_out = ttk.Button(self.result, text="Record Time Out", style="Accent.TButton")

        right = Card(self, "No QR? Type visitor details", padding=18)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right.body.rowconfigure(1, weight=1)
        self.form = VisitorForm(right.body)
        self.form.grid(row=0, column=0, sticky="new")
        ttk.Button(right.body, text="Record Time In", style="Accent.TButton", command=self.manual).grid(
            row=1, column=0, sticky="sew")

    def refresh(self):
        self.entry.focus_set()

    def show(self, status, message, info="", log_id=None):
        self.res_status.config(text=status, bg=STATUS_COLORS.get(status, GREY))
        self.res_msg.config(text=message)
        self.res_info.config(text=info)
        if log_id is not None:
            self.btn_out.config(command=lambda: self.time_out(log_id))
            self.btn_out.pack(padx=18, pady=(0, 16), anchor="w")
        else:
            self.btn_out.pack_forget()

    def do_scan(self):
        text = self.code.get().strip()
        if not text:
            return
        r = self.db.scan(text)
        info = ""
        if r.visitor_pass:
            vp = r.visitor_pass
            info = (f"Name: {vp.name}\nType: {vp.visitor_type}\nPurpose: {vp.purpose}\n"
                    f"Details: {vp.details}\nExpires: {vp.expires_at}")
        self.show(r.status, r.message, info, r.log_id if r.status == "INSIDE" else None)
        self.code.set("")
        self.entry.focus_set()
        self.screen.refresh_stats_only()

    def camera(self):
        CameraScanner(self, self._camera_result)

    def _camera_result(self, text):
        self.code.set(text)
        self.do_scan()

    def time_out(self, log_id):
        try:
            self.db.time_out(log_id)
        except ValueError as e:
            messagebox.showwarning("GateLog", str(e))
            return
        self.show("TIME OUT", "Time Out recorded. Goodbye!")
        self.screen.refresh_stats_only()

    def manual(self):
        try:
            visitor = self.form.build_visitor()
        except ValueError as e:
            messagebox.showwarning("Missing information", str(e))
            return
        self.db.manual_time_in(visitor)
        self.show("TIME IN", f"Time In recorded for {visitor.name}.",
                  f"Type: {visitor.visitor_type}\nPurpose: {visitor.purpose()}\nDetails: {visitor.describe()}")
        self.form.clear()
        self.screen.refresh_stats_only()


class InsideTab(ttk.Frame):
    COLS = [("name", "Name", 170), ("type", "Type", 80), ("purpose", "Purpose", 230),
            ("details", "Details", 230), ("time_in", "Time In", 140)]

    def __init__(self, parent, screen):
        super().__init__(parent, padding=16)
        self.screen, self.db = screen, screen.db
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(bar, text="Visitors who are currently inside", style="Heading.TLabel").pack(side="left")
        ttk.Button(bar, text="Refresh", command=screen.refresh).pack(side="right")
        ttk.Button(bar, text="Record Time Out", style="Accent.TButton", command=self.time_out).pack(side="right", padx=8)
        frame, self.tree = make_tree(self, self.COLS)
        frame.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda e: self.time_out())

    def refresh(self):
        fill_tree(self.tree, self.db.inside_now(), lambda r: r["log_id"],
                  lambda r: (r["name"], r["visitor_type"], r["purpose"], r["details"], r["time_in"]))

    def time_out(self):
        log_id = selected_id(self.tree, "a visitor")
        if log_id is None:
            return
        try:
            self.db.time_out(log_id)
        except ValueError as e:
            messagebox.showwarning("GateLog", str(e))
        self.screen.refresh()


class LogsTab(ttk.Frame):
    COLS = [("id", "ID", 45), ("name", "Name", 150), ("type", "Type", 70), ("purpose", "Purpose", 170),
            ("details", "Details", 170), ("time_in", "Time In", 145), ("time_out", "Time Out", 145)]

    def __init__(self, parent, screen):
        super().__init__(parent, padding=16)
        self.screen, self.db = screen, screen.db
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(bar, text="Search", style="Heading.TLabel").pack(side="left")
        self.search = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.search, width=30)
        e.pack(side="left", padx=10)
        e.bind("<KeyRelease>", lambda ev: self.refresh())
        ttk.Button(bar, text="Export CSV", command=self.export).pack(side="right")
        ttk.Button(bar, text="Delete", style="Danger.TButton", command=self.delete).pack(side="right", padx=8)
        ttk.Button(bar, text="Edit", command=self.edit).pack(side="right")
        frame, self.tree = make_tree(self, self.COLS)
        frame.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda e: self.edit())

    def refresh(self):
        fill_tree(self.tree, self.db.search_logs(self.search.get()), lambda r: r["log_id"],
                  lambda r: (r["log_id"], r["name"], r["visitor_type"], r["purpose"], r["details"],
                             r["time_in"], r["time_out"] or ""))

    def edit(self):
        log_id = selected_id(self.tree, "a record")
        if log_id is not None:
            EditLogDialog(self, self.db, log_id, self.screen.refresh)

    def delete(self):
        log_id = selected_id(self.tree, "a record")
        if log_id is None:
            return
        if messagebox.askyesno("Delete record", "Delete this visitor log permanently?"):
            self.db.delete_log(log_id)
            self.screen.refresh()

    def export(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="visitor_logs.csv",
                                            filetypes=[("CSV file", "*.csv")])
        if path:
            n = self.db.export_csv(path, self.search.get())
            messagebox.showinfo("GateLog", f"Exported {n} record(s) to:\n{path}")


class EditLogDialog(tk.Toplevel):
    def __init__(self, parent, db, log_id, on_saved):
        super().__init__(parent, bg=BG)
        self.db, self.log_id, self.on_saved = db, log_id, on_saved
        row = db.get_log(log_id)
        self.title("Edit visitor log")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        card = Card(self, padding=22)
        card.pack(padx=18, pady=18)
        frm = card.body
        self.vars = {}
        fields = [("name", "Name", row["name"]), ("purpose", "Purpose", row["purpose"]),
                  ("details", "Details", row["details"]), ("time_in", "Time In", row["time_in"]),
                  ("time_out", "Time Out", row["time_out"] or "")]
        frm.columnconfigure(0, weight=0)
        frm.columnconfigure(1, weight=1)
        for r, (key, label, val) in enumerate(fields):
            ttk.Label(frm, text=label, style="Card.TLabel").grid(row=r, column=0, sticky="w", pady=6)
            self.vars[key] = tk.StringVar(value=val)
            ttk.Entry(frm, textvariable=self.vars[key], width=40).grid(row=r, column=1, sticky="ew",
                                                                       padx=(16, 0), pady=6)
        ttk.Label(frm, text="Times: YYYY-MM-DD HH:MM:SS  (leave Time Out blank if still inside)",
                  style="CardMuted.TLabel").grid(row=len(fields), column=0, columnspan=2, sticky="w", pady=(6, 14))
        bar = ttk.Frame(frm, style="Card.TFrame")
        bar.grid(row=len(fields) + 1, column=0, columnspan=2, sticky="e")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Save", style="Accent.TButton", command=self.save).pack(side="right", padx=8)
        center_window(self, parent)
        self.grab_set()

    def save(self):
        v = {k: x.get() for k, x in self.vars.items()}
        try:
            self.db.update_log(self.log_id, v["name"], v["purpose"], v["details"], v["time_in"], v["time_out"])
        except ValueError as e:
            messagebox.showwarning("GateLog", str(e), parent=self)
            return
        self.destroy()
        self.on_saved()


class PassesTab(ttk.Frame):
    COLS = [("code", "Pass code", 110), ("name", "Name", 160), ("type", "Type", 80),
            ("created", "Created", 135), ("expires", "Expires", 135), ("status", "Status", 90)]

    def __init__(self, parent, screen):
        super().__init__(parent, padding=16)
        self.screen, self.db = screen, screen.db
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(bar, text="Show", style="Heading.TLabel").pack(side="left")
        self.flt = tk.StringVar(value="ALL")
        box = ttk.Combobox(bar, textvariable=self.flt, state="readonly", width=14,
                           values=["ALL", "ACTIVE", "USED", "EXPIRED", "CANCELLED"])
        box.pack(side="left", padx=10)
        box.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        ttk.Button(bar, text="Cancel selected pass", style="Danger.TButton", command=self.cancel).pack(side="right")
        frame, self.tree = make_tree(self, self.COLS)
        frame.grid(row=1, column=0, sticky="nsew")

    def refresh(self):
        fill_tree(self.tree, self.db.list_passes(self.flt.get()), lambda p: p.pass_id,
                  lambda p: (p.code, p.name, p.visitor_type, p.created_at, p.expires_at, p.status))

    def cancel(self):
        pass_id = selected_id(self.tree, "a pass")
        if pass_id is None:
            return
        if not messagebox.askyesno("Cancel pass", "Cancel this pass? The visitor will not be able to use it."):
            return
        try:
            self.db.cancel_pass(pass_id)
        except ValueError as e:
            messagebox.showwarning("GateLog", str(e))
        self.screen.refresh()


class AccountsTab(ttk.Frame):
    def __init__(self, parent, screen):
        super().__init__(parent, padding=16)
        self.screen, self.db = screen, screen.db
        self.columnconfigure(0, weight=1, uniform="c")
        self.columnconfigure(1, weight=1, uniform="c")
        self.rowconfigure(0, weight=1)

        self.a = {k: tk.StringVar() for k in ("name", "user", "pw", "pw2")}
        add = Card(self, "Add a staff account", padding=20)
        add.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self._build(add.body, self.a, [("Full name", "name", ""), ("Username", "user", ""),
                                       ("Password (min 6)", "pw", "*"), ("Confirm password", "pw2", "*")],
                    "Create account", self.add_staff)

        self.c = {k: tk.StringVar() for k in ("pw", "pw2")}
        chg = Card(self, "Change my password", padding=20)
        chg.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self._build(chg.body, self.c, [("New password", "pw", "*"), ("Confirm password", "pw2", "*")],
                    "Change password", self.change)

    @staticmethod
    def _build(body, variables, rows, button_text, command):
        """Stacked fields, with the button pinned to the bottom so both cards line up."""
        for r, (label, key, mask) in enumerate(rows):
            labeled_entry(body, r, label, variables[key], show=mask, last=(r == len(rows) - 1))
        body.rowconfigure(100, weight=1)
        ttk.Button(body, text=button_text, style="Accent.TButton", command=command).grid(
            row=100, column=0, sticky="sew", pady=(18, 0))

    def refresh(self):
        pass

    def add_staff(self):
        a = {k: v.get() for k, v in self.a.items()}
        if a["pw"] != a["pw2"]:
            messagebox.showwarning("GateLog", "Passwords do not match.")
            return
        try:
            self.db.add_staff(a["name"], a["user"], a["pw"])
        except ValueError as e:
            messagebox.showwarning("GateLog", str(e))
            return
        for v in self.a.values():
            v.set("")
        messagebox.showinfo("GateLog", "Staff account created.")

    def change(self):
        c = {k: v.get() for k, v in self.c.items()}
        if c["pw"] != c["pw2"]:
            messagebox.showwarning("GateLog", "Passwords do not match.")
            return
        try:
            self.db.change_password(self.screen.app.staff.staff_id, c["pw"])
        except ValueError as e:
            messagebox.showwarning("GateLog", str(e))
            return
        for v in self.c.values():
            v.set("")
        messagebox.showinfo("GateLog", "Password changed.")


# ------------------------------------------------------------------ main window
class LogbookApp(tk.Tk):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.staff = None
        self.title("GateLog - Digital Visitor Monitoring System")
        self.minsize(960, 680)
        self.configure(bg=BG)
        self._style()
        self.container = tk.Frame(self, bg=BG)
        self.container.pack(fill="both", expand=True)
        self.current = None
        self.protocol("WM_DELETE_WINDOW", self._quit)
        self.show(WelcomeScreen)
        center_window(self, width=1040, height=720)

    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        self.option_add("*Font", (FONT, 10))
        edge = "#C3CCDA"

        # frames and labels
        st.configure(".", background=BG, foreground=TEXT, font=(FONT, 10))
        st.configure("TFrame", background=BG)
        st.configure("Card.TFrame", background=WHITE)
        st.configure("TLabel", background=BG, foreground=TEXT)
        st.configure("Heading.TLabel", background=BG, foreground=NAVY, font=(FONT, 11, "bold"))
        st.configure("Muted.TLabel", background=BG, foreground=MUTED)
        st.configure("Card.TLabel", background=WHITE, foreground=LABEL)
        st.configure("CardMuted.TLabel", background=WHITE, foreground=MUTED)

        # inputs
        for name in ("TEntry", "TCombobox"):
            st.configure(name, fieldbackground=WHITE, foreground=TEXT, bordercolor=edge,
                         lightcolor=edge, darkcolor=edge, padding=6)
            st.map(name, bordercolor=[("focus", NAVY)], lightcolor=[("focus", NAVY)],
                   darkcolor=[("focus", NAVY)])
        st.configure("TCombobox", arrowsize=16, background=TINT, arrowcolor=NAVY)
        st.map("TCombobox", fieldbackground=[("readonly", WHITE)], selectbackground=[("readonly", WHITE)],
               selectforeground=[("readonly", TEXT)])

        # buttons (no dotted focus ring)
        st.layout("TButton", [("Button.border", {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [
                ("Button.label", {"sticky": "nswe"})]})]})])
        for name, bg, hover, fg in (("TButton", TINT, "#D9E4F3", NAVY),
                                    ("Accent.TButton", NAVY, NAVY_HOVER, WHITE),
                                    ("Danger.TButton", RED, "#991B1B", WHITE)):
            border = edge if name == "TButton" else bg
            st.configure(name, background=bg, foreground=fg, bordercolor=border, lightcolor=bg,
                         darkcolor=bg, focuscolor=bg, font=(FONT, 10, "bold"), padding=(16, 8), relief="flat")
            st.map(name, background=[("active", hover), ("pressed", hover)],
                   lightcolor=[("active", hover), ("pressed", hover)],
                   darkcolor=[("active", hover), ("pressed", hover)],
                   foreground=[("active", fg), ("pressed", fg)])

        # tabs
        st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 0))
        st.layout("TNotebook.Tab", [("Notebook.tab", {"sticky": "nswe", "children": [
            ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
                ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
        st.configure("TNotebook.Tab", padding=(24, 10), font=(FONT, 10, "bold"), background="#DCE4F0",
                     foreground=LABEL, bordercolor=BORDER, lightcolor="#DCE4F0", darkcolor="#DCE4F0")
        st.map("TNotebook.Tab", background=[("selected", BG), ("active", TINT)],
               foreground=[("selected", NAVY)], lightcolor=[("selected", BG)], darkcolor=[("selected", BG)],
               padding=[("selected", (24, 10))], expand=[("selected", (0, 0, 0, 0))])

        # tables
        st.configure("Treeview", rowheight=30, font=(FONT, 10), background=WHITE, fieldbackground=WHITE,
                     bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
        st.map("Treeview", background=[("selected", "#C9D9EE")], foreground=[("selected", TEXT)])
        st.configure("Treeview.Heading", font=(FONT, 10, "bold"), background="#E3EAF5", foreground=NAVY,
                     relief="flat", padding=(8, 7), bordercolor=BORDER)
        st.map("Treeview.Heading", background=[("active", "#D5E0F0")])
        for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            st.configure(name, background="#C9D2E0", troughcolor=BG, bordercolor=BG, arrowcolor=NAVY)

    def show(self, screen_cls):
        if self.current is not None:
            self.current.on_close()
            self.current.destroy()
        self.current = screen_cls(self.container, self)
        self.current.pack(fill="both", expand=True)

    def _quit(self):
        self.db.close()
        self.destroy()
