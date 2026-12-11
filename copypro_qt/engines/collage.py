"""Collage packing via a weighted binary space partition that always fills the page."""

from __future__ import annotations

import copy
import io

from PIL import Image

from copypro_qt.legacy import ct


# ── Tree helpers ──────────────────────────────────────────────────────────────

def _leaf(key, weight=1.0):
    return {"type": "leaf", "key": str(key), "weight": max(0.05, float(weight))}


def _split(left, right):
    return {"type": "split", "left": left, "right": right}


def subtree_weight(node):
    if not node:
        return 0.0
    if node["type"] == "leaf":
        return max(0.05, float(node.get("weight", 1.0)))
    return subtree_weight(node["left"]) + subtree_weight(node["right"])


def leaf_keys(node):
    if not node:
        return []
    if node["type"] == "leaf":
        return [node["key"]]
    return leaf_keys(node["left"]) + leaf_keys(node["right"])


def collect_weights(node):
    """Map job key → weight from an existing tree."""
    out = {}
    if not node:
        return out
    if node["type"] == "leaf":
        out[node["key"]] = max(0.05, float(node.get("weight", 1.0)))
        return out
    out.update(collect_weights(node["left"]))
    out.update(collect_weights(node["right"]))
    return out


def build_tree(keys, weight_map=None):
    """Build a balanced BSP over keys. Weights default to 1.0."""
    weight_map = weight_map or {}
    keys = [str(k) for k in keys]
    if not keys:
        return None

    def pack(group):
        if len(group) == 1:
            key = group[0]
            return _leaf(key, weight_map.get(key, 1.0))
        mid = (len(group) + 1) // 2
        return _split(pack(group[:mid]), pack(group[mid:]))

    return pack(keys)


def ensure_tree(tree, keys, *, reset_weights=False):
    """Keep the tree when key order matches; otherwise rebuild, preserving weights by key."""
    keys = [str(k) for k in keys]
    if not keys:
        return None
    weights = {} if reset_weights else collect_weights(tree)
    if reset_weights:
        weights = {k: 1.0 for k in keys}
    if tree is None or leaf_keys(tree) != keys:
        return build_tree(keys, weights)
    return tree


def find_leaf(node, key, path=()):
    if not node:
        return None, None
    if node["type"] == "leaf":
        return (node, path) if node["key"] == str(key) else (None, None)
    found, found_path = find_leaf(node["left"], key, path + ("L",))
    if found:
        return found, found_path
    return find_leaf(node["right"], key, path + ("R",))


def node_at(tree, path):
    node = tree
    for step in path:
        if not node or node["type"] != "split":
            return None
        node = node["left"] if step == "L" else node["right"]
    return node


def set_leaf_weight(tree, key, weight):
    """Set one photo's weight (Scale %). Returns a deep-copied tree."""
    tree = copy.deepcopy(tree)
    leaf, _path = find_leaf(tree, key)
    if leaf:
        leaf["weight"] = max(0.05, float(weight))
    return tree


def scale_subtree_weights(node, factor):
    if not node:
        return
    if node["type"] == "leaf":
        node["weight"] = max(0.05, float(node.get("weight", 1.0)) * factor)
        return
    scale_subtree_weights(node["left"], factor)
    scale_subtree_weights(node["right"], factor)


def set_split_fraction(tree, path, frac):
    """
    Drag a shared edge: redistribute left/right subtree weights so the split
    matches frac, preserving relative weights within each side.
    """
    tree = copy.deepcopy(tree)
    node = node_at(tree, path)
    if not node or node.get("type") != "split":
        return tree
    frac = min(0.92, max(0.08, float(frac)))
    left_w = subtree_weight(node["left"])
    right_w = subtree_weight(node["right"])
    total = left_w + right_w
    if total <= 0:
        return tree
    target_l = frac * total
    target_r = total - target_l
    if left_w > 0:
        scale_subtree_weights(node["left"], target_l / left_w)
    if right_w > 0:
        scale_subtree_weights(node["right"], target_r / right_w)
    return tree


def swap_leaf_keys(tree, key_a, key_b):
    """Swap which photos occupy two slots; weights stay with the slots (stable geometry)."""
    tree = copy.deepcopy(tree)
    a, _ = find_leaf(tree, key_a)
    b, _ = find_leaf(tree, key_b)
    if not a or not b or a is b:
        return tree
    a["key"], b["key"] = b["key"], a["key"]
    return tree


def leaf_weight(tree, key, default=1.0):
    leaf, _ = find_leaf(tree, key)
    if leaf:
        return max(0.05, float(leaf.get("weight", default)))
    return float(default)


# ── Layout ────────────────────────────────────────────────────────────────────

def layout_tree(tree, paper, gap, margin, keys):
    """
    Walk the BSP and fill the inner page.

    Returns (items, edges) where:
      items = [(index, x_mm, y_mm, w_mm, h_mm), ...]
      edges = [{"axis": "v"|"h", "x", "y", "length", "gap", "path"}, ...]
    """
    if not tree or not keys:
        return [], []
    key_to_index = {str(k): i for i, k in enumerate(keys)}
    page_w, page_h = float(paper[0]), float(paper[1])
    inner_w = max(1.0, page_w - 2 * float(margin))
    inner_h = max(1.0, page_h - 2 * float(margin))
    gutter = max(0.0, float(gap))
    items = []
    edges = []

    def walk(node, x, y, w, h, path):
        if not node:
            return
        if node["type"] == "leaf":
            index = key_to_index.get(node["key"])
            if index is not None:
                items.append((index, x, y, max(0.1, w), max(0.1, h)))
            return
        left_w = subtree_weight(node["left"])
        right_w = subtree_weight(node["right"])
        total = max(1e-6, left_w + right_w)
        frac = left_w / total
        if w >= h:
            avail = max(0.1, w - (gutter if node["right"] is not None else 0.0))
            w1 = avail * frac
            w2 = avail - w1
            walk(node["left"], x, y, w1, h, path + ("L",))
            walk(node["right"], x + w1 + gutter, y, w2, h, path + ("R",))
            edges.append({
                "axis": "v",
                "x": x + w1,
                "y": y,
                "length": h,
                "gap": gutter,
                "path": path,
                "frac": frac,
                "span": avail,
            })
        else:
            avail = max(0.1, h - (gutter if node["right"] is not None else 0.0))
            h1 = avail * frac
            h2 = avail - h1
            walk(node["left"], x, y, w, h1, path + ("L",))
            walk(node["right"], x, y + h1 + gutter, w, h2, path + ("R",))
            edges.append({
                "axis": "h",
                "x": x,
                "y": y + h1,
                "length": w,
                "gap": gutter,
                "path": path,
                "frac": frac,
                "span": avail,
            })

    walk(tree, float(margin), float(margin), inner_w, inner_h, ())
    items.sort(key=lambda row: row[0])
    return items, edges


def placements(tree, paper, gap, margin, keys):
    """Back-compat helper: items only."""
    items, _edges = layout_tree(tree, paper, gap, margin, keys)
    return items


# ── Size nudge ────────────────────────────────────────────────────────────────

def nudge_leaf_mm(tree, key, items, keys, delta_mm=3.0):
    """Grow/shrink one photo by about delta_mm on its longer side (local weight tweak)."""
    key = str(key)
    try:
        index = list(keys).index(key)
    except ValueError:
        return tree
    size = 40.0
    for item_index, _x, _y, w, h in items:
        if item_index == index:
            size = max(float(w), float(h), 8.0)
            break
    factor = max(0.55, min(1.8, (size + float(delta_mm)) / size))
    return set_leaf_weight(tree, key, leaf_weight(tree, key, 1.0) * factor)


# ── Render / export ───────────────────────────────────────────────────────────

_PREVIEW_CACHE = {}
_PREVIEW_CACHE_ORDER = []
_PREVIEW_CACHE_LIMIT = 64
_PREVIEW_MAX_SIDE = 720


def clear_preview_cache(keys=None):
    """Drop cached preview sources. Pass keys to clear a subset."""
    global _PREVIEW_CACHE_ORDER
    if keys is None:
        for image in _PREVIEW_CACHE.values():
            try:
                image.close()
            except Exception:
                pass
        _PREVIEW_CACHE.clear()
        _PREVIEW_CACHE_ORDER = []
        return
    wanted = {str(k) for k in keys}
    for key in list(_PREVIEW_CACHE):
        if key in wanted:
            try:
                _PREVIEW_CACHE.pop(key).close()
            except Exception:
                pass
            if key in _PREVIEW_CACHE_ORDER:
                _PREVIEW_CACHE_ORDER.remove(key)


def _cache_put(key, image):
    key = str(key)
    old = _PREVIEW_CACHE.pop(key, None)
    if old is not None and old is not image:
        try:
            old.close()
        except Exception:
            pass
    if key in _PREVIEW_CACHE_ORDER:
        _PREVIEW_CACHE_ORDER.remove(key)
    _PREVIEW_CACHE[key] = image
    _PREVIEW_CACHE_ORDER.append(key)
    while len(_PREVIEW_CACHE_ORDER) > _PREVIEW_CACHE_LIMIT:
        dropped = _PREVIEW_CACHE_ORDER.pop(0)
        gone = _PREVIEW_CACHE.pop(dropped, None)
        if gone is not None:
            try:
                gone.close()
            except Exception:
                pass


def _downsample(image, max_side=_PREVIEW_MAX_SIDE):
    iw, ih = image.size
    longest = max(iw, ih)
    if longest <= max_side:
        return image
    scale = max_side / float(longest)
    sized = image.resize(
        (max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))),
        Image.Resampling.BILINEAR,
    )
    if sized is not image:
        try:
            image.close()
        except Exception:
            pass
    return sized


def _open_tile(path, dpi, sources):
    source = (sources or {}).get(path)
    if source:
        file_path, page_no = source
        if page_no is not None:
            return ct.open_pdf_page(file_path, page_no, dpi=dpi).convert("RGB")
        path = file_path
    return ct.load_raster_source(path, {}, dpi=dpi)


def _preview_source(path, sources):
    """Cached, downsampled decode for collage preview (avoids re-reading disk every frame)."""
    key = str(path)
    cached = _PREVIEW_CACHE.get(key)
    if cached is not None:
        if key in _PREVIEW_CACHE_ORDER:
            _PREVIEW_CACHE_ORDER.remove(key)
            _PREVIEW_CACHE_ORDER.append(key)
        return cached
    image = _open_tile(path, 72, sources)
    try:
        image = _downsample(image.convert("RGB"))
    except Exception:
        pass
    _cache_put(key, image)
    return image


def render_sheet(files, paper, items, dpi, bg, crops, preview=False, sources=None):
    sheet = Image.new("RGB", (ct.mm_to_px(paper[0], dpi), ct.mm_to_px(paper[1], dpi)), bg)
    resample = Image.Resampling.BILINEAR if preview else Image.Resampling.LANCZOS
    for index, x, y, w, h in items:
        path = files[index]
        crop = (crops or {}).get(path) or {"cx": 0.5, "cy": 0.5, "zoom": 1.0}
        if preview:
            image = _preview_source(path, sources)
            own = False
        else:
            image = _open_tile(path, dpi, sources)
            own = True
        try:
            tile = ct.cover_fit_image(
                image,
                ct.mm_to_px(w, dpi),
                ct.mm_to_px(h, dpi),
                crop.get("cx", 0.5),
                crop.get("cy", 0.5),
                crop.get("zoom", 1.0),
                resample,
            )
            sheet.paste(tile, (ct.mm_to_px(x, dpi), ct.mm_to_px(y, dpi)))
            tile.close()
        finally:
            if own:
                try:
                    image.close()
                except Exception:
                    pass
    return sheet


def preview_bytes(image):
    """JPEG bytes for fast preview transfer (much cheaper than PNG)."""
    buffer = io.BytesIO()
    try:
        image.save(buffer, "JPEG", quality=72, optimize=False)
        return buffer.getvalue()
    finally:
        buffer.close()
        try:
            image.close()
        except Exception:
            pass


def write_pdf(files, dest, paper, items, dpi, bg, crops, sources=None):
    sheet = render_sheet(files, paper, items, dpi, bg, crops, preview=False, sources=sources)
    pdf = ct.fitz.open()
    buffer = io.BytesIO()
    try:
        sheet.save(buffer, "PNG", compress_level=3)
        page = pdf.new_page(width=paper[0] * 72 / 25.4, height=paper[1] * 72 / 25.4)
        page.insert_image(page.rect, stream=buffer.getvalue())
        pdf.save(dest, garbage=3, deflate=True)
    finally:
        buffer.close()
        sheet.close()
        pdf.close()


def write_jpeg(files, dest, paper, items, dpi, bg, crops, quality=90, sources=None):
    sheet = render_sheet(files, paper, items, dpi, bg, crops, preview=False, sources=sources)
    try:
        sheet.save(dest, "JPEG", quality=int(quality), dpi=(dpi, dpi))
    finally:
        sheet.close()
