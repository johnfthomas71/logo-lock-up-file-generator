import io

import streamlit as st
from PIL import Image, ImageChops, ImageFilter


def estimate_bg_color(img: Image.Image) -> tuple:
    """Estimate background color by sampling the four corners."""
    img = img.convert("RGBA")
    w, h = img.size
    coords = [
        (0, 0),
        (w - 1, 0),
        (0, h - 1),
        (w - 1, h - 1),
    ]
    samples = [img.getpixel(c) for c in coords]
    r = sum(p[0] for p in samples) // len(samples)
    g = sum(p[1] for p in samples) // len(samples)
    b = sum(p[2] for p in samples) // len(samples)
    a = sum(p[3] for p in samples) // len(samples)
    return (r, g, b, a)


def process_logo_pro(uploaded_file, threshold: int, mode: str = "white"):
    """
    Process a logo into either:
      - white-on-transparent ("white" mode), or
      - original colors on opaque background trimmed to artwork ("color" mode),
    and return both the processed logo and the binary mask used for extraction.
    """
    # 1. Load image and ensure RGBA
    img = Image.open(uploaded_file).convert("RGBA")

    # 2. Estimate background color from corners
    bg_color = estimate_bg_color(img)

    # Already-transparent files: the alpha channel is the cutout. Comparing colors
    # would treat the background as black and erase dark logos (e.g. navy).
    if bg_color[3] < 128:
        alpha = img.getchannel("A")
        # Ignore nearly invisible pixels when trimming
        bbox = alpha.point(lambda p: 255 if p > 8 else 0).getbbox()
        if mode == "color":
            logo = img
        else:
            logo = Image.new("RGBA", img.size, (255, 255, 255, 0))
            logo.putalpha(alpha)
        if bbox:
            logo, alpha = logo.crop(bbox), alpha.crop(bbox)
        return logo, alpha

    # 3. Difference from background color
    bg_img = Image.new("RGBA", img.size, bg_color)
    diff = ImageChops.difference(img, bg_img)

    # 4. Build luminance mask
    mask = diff.convert("L")
    mask = mask.filter(ImageFilter.GaussianBlur(radius=0.3))
    mask = mask.point(lambda p: 0 if p < threshold else 255)

    # Keep a copy for debugging/preview
    mask_preview = mask.copy()

    # 5. Combine with any existing alpha to get a trim mask
    _, _, _, a = img.split()
    combined_alpha = ImageChops.multiply(a, mask)

    # 6. Find bounding box of non-transparent content
    bbox = combined_alpha.getbbox()

    if mode == "color":
        # COLOR MODE: use bbox only to trim; keep original colors, no holes
        if bbox:
            cropped = img.crop(bbox)
            logo = cropped.convert("RGBA")

            # Make entire cropped logo fully opaque
            full_alpha = Image.new("L", logo.size, 255)
            logo.putalpha(full_alpha)
            mask_preview = mask_preview.crop(bbox)
        else:
            logo = img
        return logo, mask_preview

    # 7. WHITE MODE: existing behavior, applied after bbox
    white_logo = Image.new("RGBA", img.size, (255, 255, 255, 0))
    white_logo.putalpha(combined_alpha)

    if bbox:
        white_logo = white_logo.crop(bbox)
        mask_preview = mask_preview.crop(bbox)

    return white_logo, mask_preview


def scale_to_height(img: Image.Image, h: int) -> Image.Image:
    aspect = img.width / img.height
    return img.resize((max(1, int(h * aspect)), h), Image.Resampling.LANCZOS)


def build_lockup(logos, size_adjusts, offsets, spacing: int, bg: tuple) -> Image.Image:
    """
    Place two or more logos side by side, left to right.

    size_adjusts: pixels added to (positive) or removed from (negative) each height.
    offsets: pixels each logo moves down (positive) or up (negative) from center.
    """
    PAD_PIXELS = 6

    # Base height comes from the first two logos, so adding a third one
    # never changes the size of the first two.
    base_h = max(logo.height for logo in logos[:2])

    scaled = [
        scale_to_height(logo, max(1, base_h + adjust))
        for logo, adjust in zip(logos, size_adjusts)
    ]

    # Center every logo in the content band, then apply its vertical offset
    content_h = max(img.height for img in scaled)
    ys = [
        PAD_PIXELS + (content_h - img.height) // 2 + offset
        for img, offset in zip(scaled, offsets)
    ]

    # Grow the canvas so a shifted logo is never clipped
    shift = max(0, PAD_PIXELS - min(ys))
    ys = [y + shift for y in ys]
    canvas_h = max(y + img.height for y, img in zip(ys, scaled)) + PAD_PIXELS
    canvas_w = sum(img.width for img in scaled) + spacing * (len(scaled) - 1)
    canvas = Image.new("RGBA", (canvas_w, canvas_h), bg)

    # Paste using alpha; background only shows where logos are transparent
    x = 0
    for img, y in zip(scaled, ys):
        canvas.paste(img, (x, y), img)
        x += img.width + spacing

    return canvas


def clean_name(name: str, fallback: str) -> str:
    return name.strip().lower().replace(" ", "_") or fallback


def size_slider(label: str, disabled: bool = False) -> int:
    return st.slider(
        f"Resize {label} logo (pixels)",
        min_value=-150,
        max_value=150,
        value=0,
        step=1,
        disabled=disabled,
        help="Negative values shrink the logo; positive values enlarge it.",
    )


def offset_slider(label: str, disabled: bool = False) -> int:
    return st.slider(
        f"Move {label} logo vertically (pixels)",
        min_value=-100,
        max_value=100,
        value=0,
        step=1,
        disabled=disabled,
        help=(
            "Shifts the logo up (negative) or down (positive) from its centered "
            "position. The canvas grows as needed so nothing is clipped."
        ),
    )


def color_mode_radio(label: str, key: str) -> str:
    choice = st.radio(
        f"{label} logo color treatment",
        ("Convert to white", "Maintain original image colors"),
        index=0,
        help=(
            "Use 'Maintain original image colors' for brands that must stay in color "
            "(for example, the Microsoft logo)."
        ),
        key=key,
    )
    return "white" if choice.startswith("Convert") else "color"


# --- UI SETUP ---
st.set_page_config(page_title="Logo Lockup Tool", layout="centered")
st.title("🏗️ Professional Logo Lockup Generator")
st.write(
    "This version uses **luminance masking + alpha blending** to keep logos solid and sharp."
)

# --- STEP 1: NAMES ---
st.subheader("1. Company Names")
col_n1, col_n2, col_n3 = st.columns(3)
with col_n1:
    comp1 = st.text_input("Left Company", value="MongoDB")
with col_n2:
    comp2 = st.text_input("Center/Right Company", value="", placeholder="Company Name")
with col_n3:
    comp3 = st.text_input(
        "Rightmost Company (optional)", value="", placeholder="Company Name"
    )

# --- STEP 2: UPLOADS ---
st.subheader("2. Upload Logos")
u1, u2, u3 = st.columns(3)
with u1:
    file1 = st.file_uploader("Upload Left Logo", type=["png", "jpg", "jpeg"], key="l")
    left_mode = color_mode_radio("Left", "left_color_mode")
with u2:
    file2 = st.file_uploader(
        "Upload Center/Right Logo", type=["png", "jpg", "jpeg"], key="r"
    )
    right_mode = color_mode_radio("Center/Right", "right_color_mode")
with u3:
    file3 = st.file_uploader(
        "Upload Rightmost Logo (optional)", type=["png", "jpg", "jpeg"], key="r2"
    )
    third_mode = color_mode_radio("Rightmost", "third_color_mode")

# --- STEP 3: BACKGROUND SELECTION ---
st.subheader("3. Background")
bg_choice = st.radio(
    "Background color",
    (
        "Transparent (#00000000)",
        "Black (#061621)",
        "Green (#023430)",
    ),
    index=0,
    help=(
        "Choose the background. Logos remain pure white or in original color; "
        "the background fills only where there is no logo."
    ),
)

# Map radio choice to RGBA color AND label for filename/preview
if bg_choice.startswith("Transparent"):
    canvas_bg = (0x00, 0x00, 0x00, 0x00)
    bg_label = "transparent"
elif bg_choice.startswith("Black"):
    canvas_bg = (0x06, 0x16, 0x21, 255)
    bg_label = "black"
else:
    canvas_bg = (0x02, 0x34, 0x30, 255)
    bg_label = "green"

# --- STEP 4: FOREGROUND SENSITIVITY ---
st.subheader("4. Extraction Sensitivity")
st.markdown(
    "Higher values keep fewer pixels (helps remove big white blocks); "
    "lower values keep more (helps preserve faint edges)."
)
fg_threshold = st.slider(
    "Foreground sensitivity (threshold)",
    min_value=10,
    max_value=80,
    value=40,
    step=1,
    help=(
        "Controls how different a pixel must be from the original background to be kept. "
        "Increase this if you see a big white box; decrease if fine logo details disappear."
    ),
)

show_masks = st.checkbox(
    "Show extraction masks (debug view)",
    value=False,
    help=(
        "When enabled, shows the binary masks used to cut the logos out of their "
        "original backgrounds."
    ),
)

# --- STEP 5: LAYOUT CONTROLS ---
st.subheader("5. Layout Controls")
spacing_px = st.slider(
    "Horizontal spacing between logos (pixels)",
    min_value=50,
    max_value=400,
    value=50,
    step=1,
    help="Adjust the gap between neighboring logos.",
)

no_third = file3 is None
c1, c2, c3 = st.columns(3)
with c1:
    left_adjust = size_slider("left")
with c2:
    right_adjust = size_slider("center/right")
    right_offset = offset_slider("center/right")
with c3:
    third_adjust = size_slider("rightmost", disabled=no_third)
    third_offset = offset_slider("rightmost", disabled=no_third)

# --- MAIN PIPELINE + FINAL PREVIEW ---
if file1 and file2:
    try:
        with st.spinner("Processing logos and building lockup…"):
            inputs = [
                ("Left", file1, left_mode, comp1, left_adjust, 0),
                ("Center/Right", file2, right_mode, comp2, right_adjust, right_offset),
            ]
            if file3:
                inputs.append(
                    ("Rightmost", file3, third_mode, comp3, third_adjust, third_offset)
                )

            processed = [
                process_logo_pro(f, fg_threshold, mode=mode)
                for _, f, mode, _, _, _ in inputs
            ]
            canvas = build_lockup(
                [logo for logo, _ in processed],
                [item[4] for item in inputs],
                [item[5] for item in inputs],
                spacing_px,
                canvas_bg,
            )

        st.markdown(f"### Final Preview – {bg_label.capitalize()} background")
        st.container(border=True).image(canvas)

        if show_masks:
            st.subheader("Mask Debug View")
            for col, item, (_, mask) in zip(
                st.columns(len(inputs)), inputs, processed
            ):
                with col:
                    st.image(
                        mask, caption=f"{item[0]} logo mask", use_column_width=True
                    )

        names = [
            clean_name(item[3], f"company{i}") for i, item in enumerate(inputs, 1)
        ]
        modes = [item[2] for item in inputs]
        fname = "_".join(names + modes + [bg_label, "logo_lockup"]) + ".png"

        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        buf.seek(0)

        st.download_button(
            label=f"Download {fname}",
            data=buf.getvalue(),
            file_name=fname,
            mime="image/png",
        )
    except Exception as e:
        st.error(f"Error: {e}")
