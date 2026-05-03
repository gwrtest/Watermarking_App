from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Optional, Tuple, Literal

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser

from PIL import Image, ImageTk, ImageDraw, ImageFont


# --- Pillow resampling compatibility (new Pillow uses Image.Resampling.*) ---
# Resize resampling filters include BICUBIC and LANCZOS. [5](https://pythonexamples.org/python-pillow-add-watermark-to-image/)
if hasattr(Image, "Resampling"):
    RESAMPLE_LANCZOS: Final[int] = Image.Resampling.LANCZOS
    RESAMPLE_BICUBIC: Final[int] = Image.Resampling.BICUBIC
else:
    RESAMPLE_LANCZOS = Image.LANCZOS
    RESAMPLE_BICUBIC = Image.BICUBIC


OPEN_TYPES: Final[list[tuple[str, str]]] = [
    ("Image files", "*.png *.jpg *.jpeg *.bmp *.gif *.tiff *.webp"),
    ("All files", "*.*"),
]

SAVE_TYPES: Final[list[tuple[str, str]]] = [
    ("PNG", "*.png"),
    ("JPEG", "*.jpg *.jpeg"),
    ("WEBP", "*.webp"),
    ("BMP", "*.bmp"),
]

Placement = Literal["Top-Left", "Top-Right", "Bottom-Left", "Bottom-Right", "Center"]


def clamp_int(value: float | int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


def try_load_default_truetype(size: int) -> ImageFont.ImageFont:
    """
    Try to load a scalable TrueType font so size changes affect saved output.
    ImageFont.load_default() is bitmap/fixed size (tiny on large images). [3](https://widewiki.com/posts/python/geek-pie/pillow-for-image-manipulation-resize-rotate-and-more/)
    """
    candidates = [
        "DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for c in candidates:
        try:
            return ImageFont.truetype(c, size=size)  # scalable TrueType [3](https://widewiki.com/posts/python/geek-pie/pillow-for-image-manipulation-resize-rotate-and-more/)
        except OSError:
            continue
    return ImageFont.load_default()  # last-resort fallback [3](https://widewiki.com/posts/python/geek-pie/pillow-for-image-manipulation-resize-rotate-and-more/)


def load_font(font_path: str, size: int) -> ImageFont.ImageFont:
    size = max(10, int(size))
    if font_path:
        try:
            if Path(font_path).is_file():
                return ImageFont.truetype(font_path, size=size)  # [3](https://widewiki.com/posts/python/geek-pie/pillow-for-image-manipulation-resize-rotate-and-more/)
        except OSError:
            pass
    return try_load_default_truetype(size)


@dataclass(frozen=True)
class WatermarkSettings:
    text: str
    size_percent: int          # 1..30
    opacity_percent: int       # 0..100
    angle_deg: int             # -45..45
    margin_px: int             # 0..200
    spacing_px: int            # 10..300 (used in tiling)
    tile: bool                 # cover whole image in watermarks
    placement: Placement       # starting area / placement
    color_rgb: Tuple[int, int, int]
    font_path: str


def make_text_stamp(text: str, font: ImageFont.ImageFont, fill_rgba: Tuple[int, int, int, int]) -> Image.Image:
    """
    Create a small transparent RGBA image containing the text.
    Uses textbbox for accurate sizing. [3](https://widewiki.com/posts/python/geek-pie/pillow-for-image-manipulation-resize-rotate-and-more/)
    """
    pad = 12
    dummy = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(dummy)
    bbox = d.textbbox((0, 0), text, font=font)  # [3](https://widewiki.com/posts/python/geek-pie/pillow-for-image-manipulation-resize-rotate-and-more/)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    stamp = Image.new("RGBA", (text_w + pad * 2, text_h + pad * 2), (0, 0, 0, 0))
    ds = ImageDraw.Draw(stamp)
    ds.text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=fill_rgba)
    return stamp


def placement_xy(placement: Placement, width: int, height: int, stamp_w: int, stamp_h: int, margin: int) -> Tuple[int, int]:
    """Compute x,y for the chosen starting area/placement."""
    if placement == "Top-Left":
        return margin, margin
    if placement == "Top-Right":
        return width - stamp_w - margin, margin
    if placement == "Bottom-Left":
        return margin, height - stamp_h - margin
    if placement == "Center":
        return (width - stamp_w) // 2, (height - stamp_h) // 2
    # Bottom-Right
    return width - stamp_w - margin, height - stamp_h - margin


def tiled_positions(start: int, limit: int, step: int, item_size: int) -> list[int]:
    """
    Generate positions that cover the whole axis, starting at `start`,
    going forward and backward by `step` until out of bounds.
    """
    positions: list[int] = []
    # forward
    x = start
    while x < limit:
        positions.append(x)
        x += step
    # backward
    x = start - step
    while x > -item_size:
        positions.append(x)
        x -= step
    return positions


def render_watermark(base_img: Image.Image, s: WatermarkSettings) -> Image.Image:
    """
    Render watermark on full-resolution base image using an RGBA overlay and alpha compositing.
    alpha_composite requires same-size RGBA layers. [4](https://pythonspot.com/tk-file-dialogs/)
    """
    base_rgba = base_img.convert("RGBA")
    width, height = base_rgba.size

    if not s.text.strip():
        return base_rgba

    shortest = min(width, height)
    font_size = max(10, int(shortest * (s.size_percent / 100.0)))
    font = load_font(s.font_path, font_size)

    r, g, b = s.color_rgb
    alpha = int(255 * (s.opacity_percent / 100.0))
    fill = (r, g, b, alpha)

    stamp = make_text_stamp(s.text, font, fill)

    if s.angle_deg != 0:
        stamp = stamp.rotate(s.angle_deg, expand=True, resample=RESAMPLE_BICUBIC)

    stamp_w, stamp_h = stamp.size

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    if not s.tile:
        # Single watermark at selected placement
        x, y = placement_xy(s.placement, width, height, stamp_w, stamp_h, s.margin_px)
        overlay.alpha_composite(stamp, (x, y))
    else:
        # Tile watermarks across the whole image
        step_x = max(1, stamp_w + s.spacing_px)
        step_y = max(1, stamp_h + s.spacing_px)

        start_x, start_y = placement_xy(s.placement, width, height, stamp_w, stamp_h, s.margin_px)

        xs = tiled_positions(start_x, width, step_x, stamp_w)
        ys = tiled_positions(start_y, height, step_y, stamp_h)

        for y in ys:
            for x in xs:
                overlay.alpha_composite(stamp, (x, y))

    return Image.alpha_composite(base_rgba, overlay)  # [4](https://pythonspot.com/tk-file-dialogs/)


class WatermarkApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Watermarking App")
        self.geometry("1150x720")
        self.minsize(1000, 640)

        self.base_img: Optional[Image.Image] = None
        self.base_path: Optional[str] = None

        self.preview_imgtk: Optional[ImageTk.PhotoImage] = None
        self.last_full_render: Optional[Image.Image] = None

        self.font_path: str = ""

        # Tk slider uses floats; we convert to int at settings build-time.
        self.text_var = tk.StringVar(value="@yourwebsite.com")
        self.size_var = tk.DoubleVar(value=6.0)
        self.opacity_var = tk.DoubleVar(value=40.0)
        self.angle_var = tk.DoubleVar(value=0.0)
        self.margin_var = tk.DoubleVar(value=24.0)
        self.spacing_var = tk.DoubleVar(value=80.0)

        # New features
        self.tile_var = tk.BooleanVar(value=False)
        self.placement_var = tk.StringVar(value="Bottom-Right")

        self.color_hex = tk.StringVar(value="#ffffff")
        self.color_rgb: Tuple[int, int, int] = (255, 255, 255)

        self._pending_after: Optional[str] = None

        self._build_ui()
        self._wire_events()

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        left = ttk.Frame(self, padding=12)
        left.grid(row=0, column=0, sticky="nsw")

        right = ttk.Frame(self, padding=12)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        ttk.Label(left, text="Watermark Controls", font=("Segoe UI", 12, "bold")).pack(anchor="w")

        ttk.Button(left, text="Open Image…", command=self.open_image).pack(fill="x", pady=(10, 2))
        self.file_label = ttk.Label(left, text="No image loaded", wraplength=330)
        self.file_label.pack(anchor="w", pady=(0, 10))

        ttk.Label(left, text="Watermark text:").pack(anchor="w")
        ttk.Entry(left, textvariable=self.text_var).pack(fill="x", pady=(0, 10))

        # Placement / starting area (NEW)
        ttk.Label(left, text="Watermark placement:").pack(anchor="w")
        placement_combo = ttk.Combobox(
            left,
            state="readonly",
            textvariable=self.placement_var,
            values=["Top-Left", "Top-Right", "Bottom-Left", "Bottom-Right", "Center"],
        )
        placement_combo.pack(fill="x", pady=(2, 10))

        # Color chooser (native dialog) [2](https://www.bomberbot.com/python/python-pillow-creating-watermarks-for-your-images/)
        ttk.Label(left, text="Text color:").pack(anchor="w")
        color_row = ttk.Frame(left)
        color_row.pack(fill="x", pady=(2, 10))

        self.swatch = tk.Canvas(color_row, width=28, height=16, highlightthickness=1, highlightbackground="#666")
        self.swatch.pack(side="left")
        self._update_swatch()

        ttk.Label(color_row, textvariable=self.color_hex).pack(side="left", padx=8)
        ttk.Button(color_row, text="Choose…", command=self.choose_color).pack(side="right")

        # Sliders with live values
        self._labeled_scale(left, "Text size (%):", self.size_var, 1, 30, "%")
        self._labeled_scale(left, "Opacity:", self.opacity_var, 0, 100, "%")
        self._labeled_scale(left, "Angle:", self.angle_var, -45, 45, "°")
        self._labeled_scale(left, "Margin:", self.margin_var, 0, 200, "px")

        # Tile mode (NEW)
        ttk.Checkbutton(
            left,
            text="Cover whole image (tile watermarks)",
            variable=self.tile_var,
            command=self.queue_preview_refresh,
        ).pack(anchor="w", pady=(10, 2))

        self._labeled_scale(left, "Tile spacing:", self.spacing_var, 10, 300, "px")

        ttk.Button(left, text="Choose Font (optional)…", command=self.choose_font).pack(fill="x", pady=(10, 2))
        self.font_label = ttk.Label(left, text="Using a scalable default font", wraplength=330)
        self.font_label.pack(anchor="w", pady=(0, 10))

        ttk.Separator(left).pack(fill="x", pady=10)

        ttk.Button(left, text="💾 Save Watermarked Image…", command=self.save_image).pack(fill="x")
        ttk.Button(left, text="Reset", command=self.reset).pack(fill="x", pady=(6, 0))

        # Preview panel
        ttk.Label(right, text="Preview", font=("Segoe UI", 12, "bold")).grid(row=0, column=0, sticky="w")
        self.canvas = tk.Canvas(right, bg="#1e1e1e", highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        self.status = ttk.Label(right, text="Load an image to begin.")
        self.status.grid(row=2, column=0, sticky="we", pady=(8, 0))

        self.bind("<Configure>", lambda _e: self.queue_preview_refresh())

    def _labeled_scale(self, parent: ttk.Frame, label: str, var: tk.DoubleVar,
                       lo: int, hi: int, suffix: str) -> None:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text=label).pack(side="left")

        value_label = ttk.Label(row, text=f"{int(var.get())}{suffix}")
        value_label.pack(side="right")

        def on_slide(v: str) -> None:
            value_label.config(text=f"{int(float(v))}{suffix}")
            self.queue_preview_refresh()

        ttk.Scale(parent, from_=lo, to=hi, variable=var, command=on_slide).pack(fill="x")

    def _wire_events(self) -> None:
        self.text_var.trace_add("write", lambda *_: self.queue_preview_refresh())
        self.placement_var.trace_add("write", lambda *_: self.queue_preview_refresh())

    def _update_swatch(self) -> None:
        self.swatch.delete("all")
        self.swatch.create_rectangle(0, 0, 30, 20, fill=self.color_hex.get(), outline="")

    def current_settings(self) -> WatermarkSettings:
        placement_value = self.placement_var.get()
        # Safe cast: combo limits options to Placement strings
        placement: Placement = placement_value  # type: ignore[assignment]

        return WatermarkSettings(
            text=self.text_var.get(),
            size_percent=clamp_int(self.size_var.get(), 1, 30),
            opacity_percent=clamp_int(self.opacity_var.get(), 0, 100),
            angle_deg=clamp_int(self.angle_var.get(), -45, 45),
            margin_px=clamp_int(self.margin_var.get(), 0, 200),
            spacing_px=clamp_int(self.spacing_var.get(), 10, 300),
            tile=bool(self.tile_var.get()),
            placement=placement,
            color_rgb=self.color_rgb,
            font_path=self.font_path,
        )

    def queue_preview_refresh(self) -> None:
        if self._pending_after is not None:
            try:
                self.after_cancel(self._pending_after)
            except tk.TclError:
                pass
        self._pending_after = self.after(30, self.refresh_preview)

    # --- Dialog actions ---
    def open_image(self) -> None:
        path = filedialog.askopenfilename(title="Open Image", filetypes=OPEN_TYPES)  # [1](https://www.geeksforgeeks.org/python/python-pillow-creating-a-watermark/)
        if not path:
            return
        try:
            self.base_img = Image.open(path)
            self.base_path = path
            self.file_label.config(text=os.path.basename(path))
            self.status.config(text="Adjust settings — preview updates live.")
            self.queue_preview_refresh()
        except OSError as e:
            messagebox.showerror("Error", f"Could not open image:\n{e}")

    def choose_font(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose Font (TTF/OTF)",
            filetypes=[("Font files", "*.ttf *.otf"), ("All files", "*.*")]
        )
        if not path:
            return
        self.font_path = path
        self.font_label.config(text=os.path.basename(path))
        self.queue_preview_refresh()

    def choose_color(self) -> None:
        result = colorchooser.askcolor(color=self.color_hex.get(), title="Choose watermark text color")  # [2](https://www.bomberbot.com/python/python-pillow-creating-watermarks-for-your-images/)
        if result is None or result[0] is None or result[1] is None:
            return
        r_f, g_f, b_f = result[0]
        self.color_rgb = (int(round(r_f)), int(round(g_f)), int(round(b_f)))
        self.color_hex.set(result[1])
        self._update_swatch()
        self.queue_preview_refresh()

    def reset(self) -> None:
        self.text_var.set("yourwebsite.com")
        self.size_var.set(6.0)
        self.opacity_var.set(40.0)
        self.angle_var.set(0.0)
        self.margin_var.set(24.0)
        self.spacing_var.set(80.0)
        self.tile_var.set(False)
        self.placement_var.set("Bottom-Right")

        self.color_rgb = (255, 255, 255)
        self.color_hex.set("#ffffff")
        self._update_swatch()

        self.font_path = ""
        self.font_label.config(text="Using a scalable default font")
        self.queue_preview_refresh()

    # --- Rendering ---
    def refresh_preview(self) -> None:
        self._pending_after = None
        if self.base_img is None:
            self.canvas.delete("all")
            self.status.config(text="Load an image to begin.")
            return

        settings = self.current_settings()

        try:
            full = render_watermark(self.base_img, settings)
            self.last_full_render = full
        except OSError as e:
            messagebox.showerror("Error", f"Failed to render watermark:\n{e}")
            return

        canvas_w = max(1, self.canvas.winfo_width())
        canvas_h = max(1, self.canvas.winfo_height())

        img_w, img_h = full.size
        scale = min(canvas_w / img_w, canvas_h / img_h, 1.0)

        prev_w = max(1, int(img_w * scale))
        prev_h = max(1, int(img_h * scale))

        preview = full.resize((prev_w, prev_h), RESAMPLE_LANCZOS)  # [5](https://pythonexamples.org/python-pillow-add-watermark-to-image/)
        self.preview_imgtk = ImageTk.PhotoImage(preview)

        self.canvas.delete("all")
        self.canvas.create_image(canvas_w // 2, canvas_h // 2, image=self.preview_imgtk, anchor="center")
        self.status.config(text=f"Preview: {img_w}×{img_h}  |  Showing: {prev_w}×{prev_h}  |  Zoom: {int(scale*100)}%")

    def save_image(self) -> None:
        if self.base_img is None:
            messagebox.showinfo("Nothing to save", "Please open an image first.")
            return

        settings = self.current_settings()
        out = self.last_full_render
        if out is None:
            try:
                out = render_watermark(self.base_img, settings)
            except OSError as e:
                messagebox.showerror("Error", f"Failed to render output:\n{e}")
                return

        default_name = "watermarked.png"
        if self.base_path:
            stem = Path(self.base_path).stem
            default_name = f"{stem}_watermarked.png"

        path = filedialog.asksaveasfilename(
            title="Save Watermarked Image",
            defaultextension=".png",
            initialfile=default_name,
            filetypes=SAVE_TYPES,
        )  # [1](https://www.geeksforgeeks.org/python/python-pillow-creating-a-watermark/)
        if not path:
            return

        try:
            ext = Path(path).suffix.lower()
            if ext in (".jpg", ".jpeg"):
                out.convert("RGB").save(path, quality=95)
            else:
                out.save(path)
            messagebox.showinfo("Saved", f"Saved to:\n{path}")
        except OSError as e:
            messagebox.showerror("Error", f"Could not save:\n{e}")


if __name__ == "__main__":
    app = WatermarkApp()
    app.mainloop()