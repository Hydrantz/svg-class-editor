#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SVG Class Editor (Tkinter) — v1.4
- Load an SVG file
- Multi-select elements
- Batch class assign (set/append/remove)
- Preview of selected objects (now includes basic <path> support via curve approximation)
  * Supported shapes: rect, circle, ellipse, line, polyline, polygon, path
  * Transforms: not fully supported (basic translate() extraction attempt for unknown shapes)
  * Path commands: M/m, L/l, H/h, V/v, C/c, S/s, Q/q, T/t, Z/z
    (Arcs A/a are not implemented; they are approximated as straight lines between endpoints)

Author: ChatGPT
"""

import os
import re
import math
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import xml.etree.ElementTree as ET

PREMADE_CLASSES = [
    "svg-color-black-stroke",
    "svg-color-black-fill",
    "svg-color-gray-stroke",
    "svg-color-gray-fill",
    "svg-color-blue-stroke",
    "svg-color-blue-fill",
    "svg-color-yellow-stroke",
    "svg-color-yellow-fill",
    "svg-color-text-stroke",
    "svg-color-text-fill",
    "svg-color-transparent-stroke",
    "svg-color-transparent-fill",
]

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag

def parse_float(val, default=0.0):
    if val is None:
        return default
    try:
        return float(re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(val))[0])
    except Exception:
        return default

def parse_points(s):
    pts = []
    if not s:
        return pts
    nums = re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", s)
    for i in range(0, len(nums)-1, 2):
        x = float(nums[i]); y = float(nums[i+1])
        pts.append((x, y))
    return pts

# ---- Path parsing helpers ----
_number_re = re.compile(r"[+-]?(?:\d*\.\d+|\d+)(?:[eE][+-]?\d+)?")

def _tokenize_path(d):
    if not d:
        return []
    tokens = []
    i = 0
    cmd = None
    while i < len(d):
        c = d[i]
        if c.isalpha():
            tokens.append(c)
            i += 1
        elif c in " ,\t\r\n":
            i += 1
        else:
            m = _number_re.match(d, i)
            if not m:
                i += 1
            else:
                tokens.append(m.group(0))
                i = m.end()
    return tokens

def _cubic(p0, p1, p2, p3, t):
    u = 1 - t
    return (
        u**3 * p0[0] + 3*u**2*t*p1[0] + 3*u*t**2*p2[0] + t**3*p3[0],
        u**3 * p0[1] + 3*u**2*t*p1[1] + 3*u*t**2*p2[1] + t**3*p3[1],
    )

def _quad(p0, p1, p2, t):
    u = 1 - t
    return (
        u*u*p0[0] + 2*u*t*p1[0] + t*t*p2[0],
        u*u*p0[1] + 2*u*t*p1[1] + t*t*p2[1],
    )

def path_to_polyline(d, curve_steps=24):
    tokens = _tokenize_path(d)
    if not tokens:
        return []
    it = iter(tokens)
    polylines = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    prev_ctrl = None
    cmd = None

    def add_point(poly, p):
        if not poly or poly[-1] != p:
            poly.append(p)

    while True:
        try:
            token = next(it)
        except StopIteration:
            break

        if token.isalpha():
            cmd = token
            continue

        if cmd is None:
            break

        params = [token]

        if cmd in ('M','m','L','l','T','t'):
            group = 2
        elif cmd in ('H','h','V','v'):
            group = 1
        elif cmd in ('C','c'):
            group = 6
        elif cmd in ('S','s','Q','q'):
            group = 4
        elif cmd in ('A','a'):
            group = 7
        elif cmd in ('Z','z'):
            if polylines and polylines[-1]:
                add_point(polylines[-1], start)
                cur = start
            prev_ctrl = None
            continue
        else:
            group = 0

        while True:
            while len(params) < group:
                try:
                    nxt = next(it)
                except StopIteration:
                    break
                if nxt.isalpha():
                    cmd = nxt
                    break
                params.append(nxt)
            if len(params) < group:
                break

            nums = list(map(float, params[:group]))
            params = params[group:]

            rel = cmd.islower()
            op = cmd.lower()
            if not polylines or (polylines and not polylines[-1]):
                polylines.append([])

            poly = polylines[-1]

            if op == 'm':
                nx = nums[0] + (cur[0] if rel else 0.0)
                ny = nums[1] + (cur[1] if rel else 0.0)
                cur = (nx, ny)
                start = cur
                polylines.append([])
                prev_ctrl = None
            elif op == 'l':
                nx = nums[0] + (cur[0] if rel else 0.0)
                ny = nums[1] + (cur[1] if rel else 0.0)
                add_point(poly, cur); add_point(poly, (nx, ny))
                cur = (nx, ny); prev_ctrl = None
            elif op == 'h':
                nx = nums[0] + (cur[0] if rel else 0.0)
                ny = cur[1]
                add_point(poly, cur); add_point(poly, (nx, ny))
                cur = (nx, ny); prev_ctrl = None
            elif op == 'v':
                nx = cur[0]
                ny = nums[0] + (cur[1] if rel else 0.0)
                add_point(poly, cur); add_point(poly, (nx, ny))
                cur = (nx, ny); prev_ctrl = None
            elif op == 'c':
                c1 = (nums[0] + (cur[0] if rel else 0.0), nums[1] + (cur[1] if rel else 0.0))
                c2 = (nums[2] + (cur[0] if rel else 0.0), nums[3] + (cur[1] if rel else 0.0))
                p3 = (nums[4] + (cur[0] if rel else 0.0), nums[5] + (cur[1] if rel else 0.0))
                p0 = cur
                seg = []
                for i in range(curve_steps+1):
                    t = i/curve_steps
                    seg.append(_cubic(p0, c1, c2, p3, t))
                add_point(poly, seg[0])
                for p in seg[1:]:
                    add_point(poly, p)
                prev_ctrl = c2
                cur = p3
            elif op == 's':
                if prev_ctrl is None:
                    c1 = cur
                else:
                    c1 = (2*cur[0]-prev_ctrl[0], 2*cur[1]-prev_ctrl[1])
                c2 = (nums[0] + (cur[0] if rel else 0.0), nums[1] + (cur[1] if rel else 0.0))
                p3 = (nums[2] + (cur[0] if rel else 0.0), nums[3] + (cur[1] if rel else 0.0))
                p0 = cur
                seg = []
                for i in range(curve_steps+1):
                    t = i/curve_steps
                    seg.append(_cubic(p0, c1, c2, p3, t))
                add_point(poly, seg[0])
                for p in seg[1:]:
                    add_point(poly, p)
                prev_ctrl = c2
                cur = p3
            elif op == 'q':
                c1 = (nums[0] + (cur[0] if rel else 0.0), nums[1] + (cur[1] if rel else 0.0))
                p2 = (nums[2] + (cur[0] if rel else 0.0), nums[3] + (cur[1] if rel else 0.0))
                p0 = cur
                seg = []
                for i in range(curve_steps+1):
                    t = i/curve_steps
                    seg.append(_quad(p0, c1, p2, t))
                add_point(poly, seg[0])
                for p in seg[1:]:
                    add_point(poly, p)
                prev_ctrl = c1
                cur = p2
            elif op == 't':
                if prev_ctrl is None:
                    c1 = cur
                else:
                    c1 = (2*cur[0]-prev_ctrl[0], 2*cur[1]-prev_ctrl[1])
                p2 = (nums[0] + (cur[0] if rel else 0.0), nums[1] + (cur[1] if rel else 0.0))
                p0 = cur
                seg = []
                for i in range(curve_steps+1):
                    t = i/curve_steps
                    seg.append(_quad(p0, c1, p2, t))
                add_point(poly, seg[0])
                for p in seg[1:]:
                    add_point(poly, p)
                prev_ctrl = c1
                cur = p2
            elif op == 'a':
                x = nums[5] + (cur[0] if rel else 0.0)
                y = nums[6] + (cur[1] if rel else 0.0)
                add_point(poly, cur); add_point(poly, (x, y))
                cur = (x, y); prev_ctrl = None
            elif op == 'z':
                add_point(poly, start)
                cur = start; prev_ctrl = None

            if not params:
                continue
            else:
                it = iter(params + list(it))
                params = []

    polylines = [pl for pl in polylines if len(pl) >= 2]
    return polylines

class SVGClassEditor(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SVG Class Editor")
        self.geometry("1300x800")
        self.minsize(1000, 650)

        self.current_path = None
        self.tree = None
        self.root_el = None
        self.elements = []
        self.filtered_indices = []
        self.selected_indices = []

        self.svg_viewbox = (0, 0, 800, 600)
        self._build_ui()

    def _build_ui(self):
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Open SVG…", command=self.open_svg, accelerator="Ctrl+O")
        file_menu.add_command(label="Save", command=self.save_svg, accelerator="Ctrl+S")
        file_menu.add_command(label="Save As…", command=self.save_as_svg)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.quit)
        menubar.add_cascade(label="File", menu=file_menu)
        self.config(menu=menubar)

        self.bind_all("<Control-o>", lambda e: self.open_svg())
        self.bind_all("<Control-s>", lambda e: self.save_svg())

        topbar = ttk.Frame(self, padding=(8, 8))
        topbar.pack(side=tk.TOP, fill=tk.X)
        self.path_var = tk.StringVar(value="No file loaded")
        ttk.Button(topbar, text="Open SVG…", command=self.open_svg).pack(side=tk.LEFT)
        ttk.Label(topbar, textvariable=self.path_var).pack(side=tk.LEFT, padx=(10, 0))

        filter_frame = ttk.Frame(self, padding=(8, 0))
        filter_frame.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(filter_frame, text="Filter (tag/id/class contains):").pack(side=tk.LEFT)
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", self.apply_filter)
        ttk.Entry(filter_frame, textvariable=self.filter_var, width=40).pack(side=tk.LEFT, padx=6)
        ttk.Button(filter_frame, text="Clear", command=lambda: self.filter_var.set("")).pack(side=tk.LEFT)

        qs_frame = ttk.LabelFrame(self, text="Quick Select by Shape", padding=(8, 4))
        qs_frame.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(2, 0))

        self._qs_vars = {}
        for shape in ("rect", "circle", "ellipse", "line", "polyline", "polygon", "path"):
            var = tk.BooleanVar(value=False)
            self._qs_vars[shape] = var
            ttk.Checkbutton(qs_frame, text=shape, variable=var).pack(side=tk.LEFT, padx=(0, 6))

        ttk.Separator(qs_frame, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        ttk.Button(qs_frame, text="Select matching", command=self.quick_select_by_type).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(qs_frame, text="Add to selection", command=lambda: self.quick_select_by_type(add=True)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(qs_frame, text="All", command=self._qs_check_all).pack(side=tk.LEFT)
        ttk.Button(qs_frame, text="None", command=self._qs_check_none).pack(side=tk.LEFT, padx=(2, 0))

        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        left_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=2)

        columns = ("idx", "tag", "id", "class")
        self.treeview = ttk.Treeview(left_frame, columns=columns, show="headings", selectmode="extended")
        self.treeview.heading("idx", text="#"); self.treeview.column("idx", width=60, anchor=tk.E, stretch=False)
        self.treeview.heading("tag", text="Tag"); self.treeview.column("tag", width=140, stretch=True)
        self.treeview.heading("id", text="ID"); self.treeview.column("id", width=220, stretch=True)
        self.treeview.heading("class", text="Classes"); self.treeview.column("class", width=360, stretch=True)

        yscroll = ttk.Scrollbar(left_frame, orient=tk.VERTICAL, command=self.treeview.yview)
        self.treeview.configure(yscrollcommand=yscroll.set)
        self.treeview.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yscroll.pack(side=tk.LEFT, fill=tk.Y)
        self.treeview.bind("<<TreeviewSelect>>", self.on_tree_select)

        right_frame = ttk.Frame(paned, padding=(8, 0))
        paned.add(right_frame, weight=3)

        info_frame = ttk.LabelFrame(right_frame, text="Selected Elements", padding=8)
        info_frame.pack(fill=tk.X)
        self.sel_count_var = tk.StringVar(value="0 elements selected")
        ttk.Label(info_frame, textvariable=self.sel_count_var).grid(row=0, column=0, sticky=tk.W)

        mframe = ttk.LabelFrame(right_frame, text="Batch Class Editor", padding=8)
        mframe.pack(fill=tk.X, pady=(8, 0))
        self.current_classes_label = ttk.Label(mframe, text="Common classes among selection: (n/a)")
        self.current_classes_label.grid(row=0, column=0, columnspan=4, sticky=tk.W)

        ttk.Label(mframe, text="Class tokens:").grid(row=1, column=0, sticky=tk.W, pady=(6, 0))
        self.class_listbox = tk.Listbox(mframe, height=8, selectmode=tk.EXTENDED)
        self.class_listbox.grid(row=2, column=0, rowspan=5, sticky="nsew", padx=(0,8))
        mframe.grid_columnconfigure(0, weight=1)

        self.new_class_var = tk.StringVar()
        ttk.Label(mframe, text="New class:").grid(row=2, column=1, sticky=tk.W)
        ttk.Entry(mframe, textvariable=self.new_class_var, width=28).grid(row=2, column=2, sticky=tk.W)
        ttk.Button(mframe, text="Add to list", command=self.add_class).grid(row=2, column=3, sticky=tk.W, padx=4)

        ttk.Label(mframe, text="Premade:").grid(row=3, column=1, sticky=tk.W, pady=(4, 0))
        self.premade_var = tk.StringVar()
        premade_cb = ttk.Combobox(mframe, textvariable=self.premade_var, values=PREMADE_CLASSES,
                                  state="readonly", width=26)
        premade_cb.grid(row=3, column=2, sticky=tk.W, pady=(4, 0))
        ttk.Button(mframe, text="Add to list", command=self.add_premade_class).grid(row=3, column=3, sticky=tk.W, padx=4, pady=(4, 0))

        ttk.Button(mframe, text="Remove Selected", command=self.remove_selected_classes).grid(row=4, column=2, columnspan=2, sticky=tk.W, pady=4)
        ttk.Button(mframe, text="Clear List", command=self.clear_all_classes).grid(row=5, column=2, columnspan=2, sticky=tk.W, pady=4)

        ttk.Separator(mframe, orient=tk.HORIZONTAL).grid(row=6, column=1, columnspan=3, sticky="ew", pady=8)

        ttk.Label(mframe, text="Apply mode:").grid(row=7, column=1, sticky=tk.W)
        self.apply_mode = tk.StringVar(value="set")
        ttk.Radiobutton(mframe, text="Set exactly (replace)", variable=self.apply_mode, value="set").grid(row=7, column=2, sticky=tk.W)
        ttk.Radiobutton(mframe, text="Append (merge)", variable=self.apply_mode, value="append").grid(row=7, column=3, sticky=tk.W)
        ttk.Radiobutton(mframe, text="Remove (subtract)", variable=self.apply_mode, value="remove").grid(row=8, column=2, sticky=tk.W)

        ttk.Button(mframe, text="Apply To Selected", command=self.apply_classes_to_selected).grid(row=8, column=3, sticky=tk.W, pady=(6,0))

        pframe = ttk.LabelFrame(right_frame, text="Preview (approximate, now with paths)", padding=8)
        pframe.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self.canvas = tk.Canvas(pframe, background="#ffffff")
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", lambda e: self.redraw_preview())

        btm = ttk.Frame(right_frame, padding=(0, 8))
        btm.pack(fill=tk.X)
        ttk.Button(btm, text="Save", command=self.save_svg).pack(side=tk.LEFT)
        ttk.Button(btm, text="Save As…", command=self.save_as_svg).pack(side=tk.LEFT, padx=6)

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(self, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W).pack(side=tk.BOTTOM, fill=tk.X)

    # ---- File ops ----
    def open_svg(self):
        path = filedialog.askopenfilename(title="Open SVG", filetypes=[("SVG files", "*.svg"), ("All files", "*.*")])
        if not path:
            return
        try:
            self.tree = ET.parse(path)
            self.root_el = self.tree.getroot()
            self.current_path = path
            self.path_var.set(path)
            self._parse_viewbox()
            self._collect_elements()
            self._populate_treeview()
            self.status_var.set(f"Loaded {os.path.basename(path)} with {len(self.elements)} elements")
        except Exception as e:
            messagebox.showerror("Open SVG", f"Failed to open SVG:\n{e}")
            self.status_var.set("Failed to open SVG")

    def save_svg(self):
        if self.tree is None:
            messagebox.showwarning("Save SVG", "No SVG is loaded."); return
        if not self.current_path:
            self.save_as_svg(); return
        try:
            self.tree.write(self.current_path, encoding="utf-8", xml_declaration=True)
            self.status_var.set(f"Saved to {self.current_path}")
            messagebox.showinfo("Save SVG", "Saved successfully.")
        except Exception as e:
            messagebox.showerror("Save SVG", f"Failed to save SVG:\n{e}")
            self.status_var.set("Failed to save")

    def save_as_svg(self):
        if self.tree is None:
            messagebox.showwarning("Save As", "No SVG is loaded."); return
        path = filedialog.asksaveasfilename(title="Save SVG As", defaultextension=".svg", filetypes=[("SVG files", "*.svg")])
        if not path:
            return
        try:
            self.tree.write(path, encoding="utf-8", xml_declaration=True)
            self.current_path = path
            self.path_var.set(path)
            self.status_var.set(f"Saved as {path}")
            messagebox.showinfo("Save SVG", "Saved successfully.")
        except Exception as e:
            messagebox.showerror("Save SVG", f"Failed to save SVG:\n{e}")
            self.status_var.set("Failed to save")

    # ---- Data ----
    def _parse_viewbox(self):
        vb = self.root_el.get("viewBox")
        if vb:
            nums = re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", vb)
            if len(nums) >= 4:
                self.svg_viewbox = tuple(map(float, nums[:4])); return
        w = parse_float(self.root_el.get("width"), 800.0)
        h = parse_float(self.root_el.get("height"), 600.0)
        self.svg_viewbox = (0.0, 0.0, w, h)

    def _collect_elements(self):
        self.elements = []
        for el in self.root_el.iter():
            if el is self.root_el: continue
            self.elements.append(el)
        self.filtered_indices = list(range(len(self.elements)))
        self.selected_indices = []

    def _populate_treeview(self):
        self.treeview.delete(*self.treeview.get_children())
        for pos, idx in enumerate(self.filtered_indices, start=1):
            el = self.elements[idx]
            tag = local_name(el.tag)
            el_id = el.get("id", "")
            el_class = el.get("class", "")
            self.treeview.insert("", tk.END, iid=str(idx), values=(pos, tag, el_id, el_class))
        self._update_selection_info()

    def apply_filter(self, *args):
        q = self.filter_var.get().strip().lower()
        if not self.elements: return
        if not q:
            self.filtered_indices = list(range(len(self.elements)))
        else:
            res = []
            for i, el in enumerate(self.elements):
                tag = local_name(el.tag).lower()
                el_id = (el.get("id", "") or "").lower()
                el_class = (el.get("class", "") or "").lower()
                if q in f"{tag} {el_id} {el_class}":
                    res.append(i)
            self.filtered_indices = res
        self._populate_treeview()

    # ---- Selection & Editing ----
    def on_tree_select(self, event):
        sels = self.treeview.selection()
        self.selected_indices = [int(iid) for iid in sels]
        self._update_selection_info()
        self.redraw_preview()

    def _update_selection_info(self):
        n = len(self.selected_indices)
        self.sel_count_var.set(f"{n} element{'s' if n!=1 else ''} selected")
        if n == 0:
            self.current_classes_label.config(text="Common classes among selection: (n/a)")
            self.class_listbox.delete(0, tk.END)
            return

        class_sets = []
        for idx in self.selected_indices:
            el = self.elements[idx]
            tokens = {c for c in (el.get('class','').split()) if c}
            class_sets.append(tokens)

        common = set.intersection(*class_sets) if class_sets else set()
        self.current_classes_label.config(
            text=f"Common classes among selection: {', '.join(sorted(common)) if common else '(none)'}"
        )

        self.class_listbox.delete(0, tk.END)
        for c in sorted(common):
            self.class_listbox.insert(tk.END, c)

    def add_class(self):
        token = self.new_class_var.get().strip()
        if not token: return
        if " " in token:
            messagebox.showwarning("Invalid class", "Class names cannot contain spaces."); return
        existing = [self.class_listbox.get(i) for i in range(self.class_listbox.size())]
        if token in existing:
            self.new_class_var.set(""); return
        self.class_listbox.insert(tk.END, token)
        self.new_class_var.set("")

    def add_premade_class(self):
        token = self.premade_var.get()
        if not token: return
        existing = [self.class_listbox.get(i) for i in range(self.class_listbox.size())]
        if token not in existing:
            self.class_listbox.insert(tk.END, token)

    def remove_selected_classes(self):
        sel = list(self.class_listbox.curselection())
        for i in reversed(sel):
            self.class_listbox.delete(i)

    def clear_all_classes(self):
        self.class_listbox.delete(0, tk.END)

    def apply_classes_to_selected(self):
        if not self.selected_indices:
            messagebox.showwarning("No selection", "Please select one or more elements."); return
        tokens = [self.class_listbox.get(i) for i in range(self.class_listbox.size())]
        mode = self.apply_mode.get()
        changed = 0
        for idx in self.selected_indices:
            el = self.elements[idx]
            cur = el.get("class", "").split()
            cur_set = set([c for c in cur if c])

            if mode == "set":
                new_set = set(tokens)
            elif mode == "append":
                new_set = cur_set.union(tokens)
            elif mode == "remove":
                new_set = cur_set.difference(tokens)
            else:
                new_set = cur_set

            if new_set:
                el.set("class", " ".join(sorted(new_set)))
            else:
                if "class" in el.attrib:
                    del el.attrib["class"]
            changed += 1
            self._refresh_row(idx)

        self.status_var.set(f"Applied classes to {changed} element(s).")
        self._update_selection_info()
        self.redraw_preview()

    def _refresh_row(self, idx: int):
        el = self.elements[idx]
        tag = local_name(el.tag)
        el_id = el.get("id", "")
        el_class = el.get("class", "")
        try:
            self.treeview.item(str(idx), values=(self._position_in_filtered(idx), tag, el_id, el_class))
        except tk.TclError:
            pass

    def _position_in_filtered(self, idx: int) -> int:
        try:
            return self.filtered_indices.index(idx) + 1
        except ValueError:
            return 0

    # ---- Quick Select ----
    def _qs_check_all(self):
        for var in self._qs_vars.values():
            var.set(True)

    def _qs_check_none(self):
        for var in self._qs_vars.values():
            var.set(False)

    def quick_select_by_type(self, add=False):
        chosen_tags = {tag for tag, var in self._qs_vars.items() if var.get()}
        if not chosen_tags:
            return
        matching_iids = [
            str(idx)
            for idx in self.filtered_indices
            if local_name(self.elements[idx].tag) in chosen_tags
        ]
        if not matching_iids:
            self.status_var.set("No matching elements found in current view.")
            return
        if add:
            current = set(self.treeview.selection())
            matching_iids = list(current | set(matching_iids))
        self.treeview.selection_set(matching_iids)
        if matching_iids:
            self.treeview.see(matching_iids[0])
        self.status_var.set(f"Selected {len(matching_iids)} element(s) by shape type.")

    # ---- Preview ----
    def redraw_preview(self):
        self.canvas.delete("all")
        if self.tree is None or not self.selected_indices:
            self._draw_viewbox_frame(); return

        minx, miny, vw, vh = self.svg_viewbox
        cw = self.canvas.winfo_width() or 1
        ch = self.canvas.winfo_height() or 1
        scale = min(cw / max(vw, 1e-6), ch / max(vh, 1e-6))
        offset_x = (cw - vw * scale) / 2.0 - minx * scale
        offset_y = (ch - vh * scale) / 2.0 - miny * scale

        def tx(x): return x * scale + offset_x
        def ty(y): return y * scale + offset_y

        self._draw_viewbox_frame()

        for idx in self.selected_indices:
            el = self.elements[idx]
            tag = local_name(el.tag)
            try:
                if tag == "rect":
                    x = parse_float(el.get("x"), 0); y = parse_float(el.get("y"), 0)
                    w = parse_float(el.get("width"), 0); h = parse_float(el.get("height"), 0)
                    self.canvas.create_rectangle(tx(x), ty(y), tx(x+w), ty(y+h), outline="#000000")
                elif tag == "circle":
                    cx = parse_float(el.get("cx"), 0); cy = parse_float(el.get("cy"), 0)
                    r = parse_float(el.get("r"), 0)
                    self.canvas.create_oval(tx(cx-r), ty(cy-r), tx(cx+r), ty(cy+r), outline="#000000")
                elif tag == "ellipse":
                    cx = parse_float(el.get("cx"), 0); cy = parse_float(el.get("cy"), 0)
                    rx = parse_float(el.get("rx"), 0); ry = parse_float(el.get("ry"), 0)
                    self.canvas.create_oval(tx(cx-rx), ty(cy-ry), tx(cx+rx), ty(cy+ry), outline="#000000")
                elif tag == "line":
                    x1 = parse_float(el.get("x1"), 0); y1 = parse_float(el.get("y1"), 0)
                    x2 = parse_float(el.get("x2"), 0); y2 = parse_float(el.get("y2"), 0)
                    self.canvas.create_line(tx(x1), ty(y1), tx(x2), ty(y2))
                elif tag in ("polyline", "polygon"):
                    pts = parse_points(el.get("points", ""))
                    if len(pts) >= 2:
                        flat = []
                        for (x, y) in pts:
                            flat.extend([tx(x), ty(y)])
                        if tag == "polygon":
                            flat.extend([flat[0], flat[1]])
                        self.canvas.create_line(*flat)
                elif tag == "path":
                    d = el.get("d", "")
                    polylines = path_to_polyline(d, curve_steps=24)
                    for pl in polylines:
                        if len(pl) < 2: continue
                        flat = []
                        for (x, y) in pl:
                            flat.extend([tx(x), ty(y)])
                        self.canvas.create_line(*flat)
                else:
                    x = parse_float(el.get("x"))
                    y = parse_float(el.get("y"))
                    if not (x or y):
                        tr = el.get("transform", "")
                        m = re.search(r"translate\(\s*([-+]?\d*\.?\d+)[,\s]+([-+]?\d*\.?\d+)\s*\)", tr)
                        if m:
                            x = float(m.group(1)); y = float(m.group(2))
                    if x or y:
                        cx = tx(x); cy = ty(y)
                        self.canvas.create_line(cx-5, cy, cx+5, cy, fill="#777777")
                        self.canvas.create_line(cx, cy-5, cx, cy+5, fill="#777777")

                label = el.get("id") or f"#{idx}"
                lx = parse_float(el.get("x"), 0); ly = parse_float(el.get("y"), 0)
                self.canvas.create_text(tx(lx)+6, ty(ly)+6, anchor="nw", text=label, fill="#444444")
            except Exception:
                pass

        self.canvas.create_text(10, 10, anchor="nw",
                                text="Preview is approximate; arcs & full transforms not rendered.",
                                fill="#aa0000")

    def _draw_viewbox_frame(self):
        minx, miny, vw, vh = self.svg_viewbox
        cw = self.canvas.winfo_width() or 1
        ch = self.canvas.winfo_height() or 1
        scale = min(cw / max(vw, 1e-6), ch / max(vh, 1e-6))
        offset_x = (cw - vw * scale) / 2.0 - minx * scale
        offset_y = (ch - vh * scale) / 2.0 - miny * scale
        x0 = offset_x; y0 = offset_y; x1 = offset_x + vw * scale; y1 = offset_y + vh * scale
        self.canvas.create_rectangle(x0, y0, x1, y1, outline="#888888", dash=(3,3))

def main():
    app = SVGClassEditor()
    app.mainloop()

if __name__ == "__main__":
    main()
