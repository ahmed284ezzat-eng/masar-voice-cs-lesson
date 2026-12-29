"""The progress window: what is in the SQLite database, on one screen.

Three questions the learner can answer from here:

    how many times did I run the lesson, and what did I score
    which question do I keep getting wrong
    what did I answer, and when

There is also a button that writes every attempt to a CSV file, which opens in
Excel, and the database path, so the file can be found and inspected with any
SQLite tool.
"""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import arabic_text

BG = "#0b1424"
PANEL = "#101b2e"
PANEL_2 = "#16243c"
LINE = "#25354f"
TEXT = "#f3f7ff"
MUTED = "#a8b9d6"
ACCENT = "#5eead4"
AMBER = "#ffd166"
BAD = "#ff9d9d"

DIGITS = "٠١٢٣٤٥٦٧٨٩"


def ad(value):
    return "".join(DIGITS[int(ch)] if ch.isdigit() else ch for ch in str(value))


class ProgressWindow:
    def __init__(self, parent, store):
        self.store = store
        self.win = tk.Toplevel(parent)
        self.win.title("تقدمي — مَسار")
        self.win.geometry("880x620+60+40")
        self.win.configure(bg=BG)
        self.win.transient(parent)

        self._style()
        self._build()
        self.refresh()
        self.win.bind("<Escape>", lambda event: self.win.destroy())
        self.win.after(120, self.win.focus_force)

    def _style(self):
        style = ttk.Style(self.win)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Masar.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, bordercolor=LINE, rowheight=26)
        style.configure("Masar.Treeview.Heading", background=PANEL_2, foreground=ACCENT,
                        relief="flat")
        style.map("Masar.Treeview", background=[("selected", LINE)])

    def _build(self):
        head = tk.Frame(self.win, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(head, text=arabic_text.shape("تقدمي في درس المتغيّرات"), bg=BG, fg=ACCENT,
                 font=("TkDefaultFont", 15, "bold")).pack(side="right")
        self.summary = tk.Label(head, text="", bg=BG, fg=TEXT, font=("TkDefaultFont", 11),
                                anchor="e", justify="right")
        self.summary.pack(side="left")

        body = tk.Frame(self.win, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        tk.Label(body, text=arabic_text.shape("آخر المحاولات"), bg=BG, fg=MUTED,
                 anchor="e").pack(fill="x", pady=(0, 2))
        self.sessions = self._tree(body, ("score", "date"), ("النتيجة", "التاريخ"))
        self.sessions.pack(fill="both", expand=True, pady=(0, 10))

        tk.Label(body, text=arabic_text.shape("كل سؤال لوحده"), bg=BG, fg=MUTED,
                 anchor="e").pack(fill="x", pady=(0, 2))
        self.questions = self._tree(
            body, ("question", "accuracy", "correct", "tries"),
            ("السؤال", "النسبة", "صح", "مرات"))
        self.questions.pack(fill="both", expand=True, pady=(0, 10))

        tk.Label(body, text=arabic_text.shape("قاعدة البيانات"), bg=BG, fg=MUTED,
                 anchor="e").pack(fill="x", pady=(0, 2))
        self.db_label = tk.Label(body, text="", bg=BG, fg=MUTED, anchor="e",
                                 font=("TkDefaultFont", 9), wraplength=840, justify="right")
        self.db_label.pack(fill="x")

        buttons = tk.Frame(self.win, bg=BG)
        buttons.pack(fill="x", padx=16, pady=(0, 14))
        tk.Button(buttons, text=arabic_text.shape("تحديث"), command=self.refresh,
                  bg=ACCENT, fg="#032a24", relief="flat", bd=0, padx=14, pady=7
                  ).pack(side="right", padx=(0, 8))
        tk.Button(buttons, text=arabic_text.shape("حفظ CSV"), command=self.export,
                  bg=PANEL, fg=TEXT, activebackground=LINE, relief="flat", bd=0,
                  padx=14, pady=7).pack(side="right", padx=(0, 8))
        tk.Button(buttons, text=arabic_text.shape("إغلاق"), command=self.win.destroy,
                  bg=PANEL, fg=TEXT, activebackground=LINE, relief="flat", bd=0,
                  padx=14, pady=7).pack(side="left")

    def _tree(self, parent, columns, headings):
        frame = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=6,
                            style="Masar.Treeview")
        # first column on the right, like Arabic reading order
        ordered = list(reversed(columns))
        tree.configure(displaycolumns=ordered)
        for column, heading in zip(columns, headings):
            tree.heading(column, text=arabic_text.shape(heading), anchor="e")
            tree.column(column, anchor="e", stretch=True, width=140)
        scroll = tk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="left", fill="y")
        tree.pack(side="right", fill="both", expand=True)
        frame.tree = tree
        return frame

    def alive(self):
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    def focus(self):
        try:
            self.win.lift()
            self.win.focus_force()
        except tk.TclError:
            pass

    def refresh(self):
        summary = self.store.summary()
        self.summary.configure(text=arabic_text.shape(
            "الدروس: %s   ·   الإجابات: %s   ·   الصح: %s   ·   الدقة: %s٪"
            % (ad(summary["sessions"]), ad(summary["answers"]),
               ad(summary["correct"]), ad("%.0f" % summary["accuracy"]))))

        tree = self.sessions.tree
        tree.delete(*tree.get_children())
        for row in self.store.recent_sessions(12):
            when = (row["finished_at"] or row["started_at"] or "")[:16].replace("T", " ")
            score = "-" if row["score"] is None else "%s / %s" % (ad(row["score"]), ad(row["total"]))
            tree.insert("", "end", values=(arabic_text.shape(score), arabic_text.shape(when)))

        tree = self.questions.tree
        tree.delete(*tree.get_children())
        for row in self.store.question_stats():
            tree.insert("", "end", values=(
                arabic_text.shape("السؤال %s" % ad(row["question_no"])),
                arabic_text.shape("%s٪" % ad("%.0f" % row["accuracy"])),
                ad(row["correct"]), ad(row["attempts"])))

        self.db_label.configure(text=arabic_text.shape(self.store.path))

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self.win, title="حفظ التقدم", defaultextension=".csv",
            initialfile="masar-progress.csv",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            count = self.store.export_csv(path)
        except Exception as exc:
            messagebox.showerror("مش قادر أحفظ", str(exc), parent=self.win)
            return
        messagebox.showinfo("تم", "اتحفظ %s إجابة في الملف:\n%s" % (ad(count), path),
                            parent=self.win)
