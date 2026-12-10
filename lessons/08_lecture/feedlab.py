"""Two helpers for the feed workshop: find the feed folder and load its posts.

The folder is the one the Arbiter Data Donation extension writes (`Arbiter Scroll Data`).
In this class it goes in `data/my-feed`. Everything here runs inside your Codespace.
"""
import json
import os
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
COLUMNS = [
    "post_id", "platform", "content_type", "author", "text", "hashtags", "mentions",
    "links", "repost_of_author", "views", "interactions", "likes", "published_at",
    "collected_at", "is_ad", "ad_reason", "follows", "author_followers", "author_verified",
    "video_paths", "photo_paths",
]


def _read_rows(path):
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # the extension may be half way through writing the last line
    return rows


VIDEO_TYPES = {".mp4", ".mov", ".webm", ".m4v"}
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}


def _posts_from_media(folder):
    """Build one row per post from media/<platform>/<account>/<post>_<file>.<type>."""
    found = {}
    for path in sorted((Path(folder) / "media").glob("*/*/*")):
        kind = path.suffix.lower()
        if kind not in VIDEO_TYPES | PHOTO_TYPES:
            continue
        platform, author = path.parts[-3], path.parts[-2]
        post_id = path.stem.split("_")[0]
        row = found.setdefault((platform, post_id), {
            "post_id": post_id, "platform": platform, "content_type": "photo", "author": author,
            "text": "", "hashtags": [], "mentions": [], "links": [], "repost_of_author": "",
            "views": 0, "interactions": 0, "likes": 0, "published_at": None,
            "collected_at": pd.Timestamp(path.stat().st_mtime, unit="s", tz="UTC").isoformat(),
            "is_ad": False, "ad_reason": "", "follows": "unknown", "author_followers": None,
            "author_verified": False, "video_paths": [], "photo_paths": []})
        if kind in VIDEO_TYPES:
            row["content_type"] = "video"
            row["video_paths"].append(str(path))
        else:
            row["photo_paths"].append(str(path))
    return list(found.values())


def count_posts(folder):
    """How many posts this folder holds, from posts.jsonl or else from its media files."""
    folder = Path(folder)
    if (folder / "posts.jsonl").is_file():
        return len(_read_rows(folder / "posts.jsonl"))
    return len(_posts_from_media(folder)) if (folder / "media").is_dir() else 0


def find_feed(candidates=None, min_posts=50):
    """Return the first folder that holds at least `min_posts` posts.

    Order: the FEED_DIR setting, data/my-feed, then the sample feed that
    comes with the class (data/sample).
    """
    if candidates is None:
        candidates = [
            os.environ.get("FEED_DIR"),
            HERE / "data" / "my-feed",
            HERE / "data" / "sample",
        ]
    seen = []
    for folder in candidates:
        if not folder:
            continue
        try:
            found = count_posts(folder)
        except OSError:
            found = 0
        seen.append(f"{folder}: {found} posts")
        if found >= min_posts:
            return Path(folder)
    raise FileNotFoundError(
        f"I looked for a feed with at least {min_posts} posts and found:\n  "
        + "\n  ".join(seen)
    )


def _follows(value):
    if value is True:
        return "followed"
    if value is False:
        return "not followed"
    return "unknown"


def _ad_reason(row):
    """Why a post counts as an ad, or "" when it does not.

    The platform's own promoted mark comes first. Facebook gives ordinary posts a
    publish time and gives sponsored posts none, so a Facebook post without one is an ad too.
    """
    extra = row.get("donation") or {}
    if extra.get("is_promoted") or row.get("content_type") == "ad":
        return "marked promoted"
    if row.get("platform") == "facebook" and not row.get("published_at"):
        return "no publish time"
    return ""


def _media_paths(folder, assets, kind):
    paths = []
    for asset in assets or []:
        local = asset.get("local_path")
        if asset.get("type") == kind and local and (folder / local).is_file():
            paths.append(str(folder / local))
    return paths


def load_posts(folder):
    """Make a table with one row per post.

    Reads posts.jsonl when the folder has one. A folder that holds only saved
    photos and videos gives a row per post too, with the account and platform
    taken from the folder names and an empty caption.
    """
    folder = Path(folder)
    path = folder / "posts.jsonl"
    if not path.is_file():
        if not (folder / "media").is_dir():
            raise FileNotFoundError(f"There is no posts.jsonl and no media folder in {folder}")
        posts = pd.DataFrame(_posts_from_media(folder), columns=COLUMNS)
        for column in ["published_at", "collected_at"]:
            posts[column] = pd.to_datetime(posts[column], utc=True, errors="coerce")
        return posts
    records = []
    for row in _read_rows(path):
        extra = row.get("donation") or {}
        records.append({
            "post_id": str(row.get("post_id", "")),
            "platform": row.get("platform", ""),
            "content_type": row.get("content_type", "post"),
            "author": row.get("author") or "",
            "text": row.get("text") or "",
            "hashtags": [tag.lower().lstrip("#") for tag in row.get("hashtags") or []],
            "mentions": [name.lower().lstrip("@") for name in row.get("mentions") or []],
            "links": row.get("links") or [],
            "repost_of_author": row.get("repost_of_author") or "",
            "views": row.get("views") or 0,
            "interactions": row.get("interactions") or 0,
            "likes": (row.get("reactions") or {}).get("likes") or 0,
            "published_at": row.get("published_at"),
            "collected_at": extra.get("collected_at"),
            "is_ad": bool(_ad_reason(row)), "ad_reason": _ad_reason(row),
            "follows": _follows(extra.get("viewer_follows_author")),
            "author_followers": extra.get("author_followers"),
            "author_verified": bool(extra.get("author_verified")),
            "video_paths": _media_paths(folder, row.get("media_assets"), "video"),
            "photo_paths": _media_paths(folder, row.get("media_assets"), "image"),
        })
    posts = pd.DataFrame(records, columns=COLUMNS)
    posts = posts.drop_duplicates(subset=["platform", "post_id"]).reset_index(drop=True)
    for column in ["published_at", "collected_at"]:
        posts[column] = pd.to_datetime(posts[column], utc=True, errors="coerce")
    return posts


# ---- Charts -----------------------------------------------------------------

BLUE = "#257de0"
GREY = "#b8b8b8"
# One fixed colour per community, in this order. Communities past the eighth are grey.
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def style():
    """Quiet chart defaults: no box around the plot, light grid, readable text."""
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.edgecolor": "#666666", "axes.labelcolor": "#191919",
        "xtick.color": "#666666", "ytick.color": "#191919",
        "axes.grid": True, "grid.color": "#e6e6e6", "axes.axisbelow": True,
        "figure.dpi": 110, "font.size": 10, "axes.titlesize": 11,
        "axes.titleweight": "bold", "axes.titlelocation": "left",
    })


def sample_videos(limit=5):
    """Short clips that come with the class, for feeds that saved no video."""
    found = sorted((HERE / "data" / "sample").glob("media/**/*.mp4"))
    return [str(path) for path in found[:limit]]


def draw_network(G, communities, ring_nodes=(), labels=None, ax=None, top_labels=12):
    """Draw accounts as dots and links as lines.

    Dot size is the number of posts seen (the node's "posts" value). Colour is
    the community. A dark ring marks the accounts in `ring_nodes`.
    """
    import matplotlib.pyplot as plt
    import networkx as nx
    if ax is None:
        _, ax = plt.subplots(figsize=(9, 7))
    ax.grid(False)
    ax.axis("off")
    if G.number_of_nodes() == 0:
        ax.text(0.5, 0.5, "No accounts to draw yet", ha="center", va="center")
        return ax
    group_of = {node: i for i, group in enumerate(communities) for node in group}
    position = nx.spring_layout(G, seed=1, weight="weight", k=1.6 / max(1, G.number_of_nodes()) ** 0.5)
    nodes = list(G.nodes)
    sizes = [30 + 14 * G.nodes[node].get("posts", 1) for node in nodes]
    colours = [PALETTE[group_of[node]] if group_of.get(node, 99) < len(PALETTE) else GREY
               for node in nodes]
    rings = ["#191919" if node in set(ring_nodes) else "white" for node in nodes]
    nx.draw_networkx_edges(G, position, ax=ax, edge_color="#d0d0d0", width=0.7)
    nx.draw_networkx_nodes(G, position, nodelist=nodes, node_size=sizes, node_color=colours,
                           edgecolors=rings, linewidths=1.4, ax=ax)
    biggest = sorted(nodes, key=lambda node: G.nodes[node].get("posts", 1), reverse=True)
    nx.draw_networkx_labels(G, position, labels={n: n for n in biggest[:top_labels]},
                            font_size=7, font_color="#191919", ax=ax)
    for i, group in enumerate(communities[:len(PALETTE)]):
        name = (labels or {}).get(i, f"community {i + 1}")
        ax.scatter([], [], color=PALETTE[i], label=f"{name} ({len(group)})")
    if ring_nodes:
        ax.scatter([], [], facecolor="white", edgecolor="#191919", linewidths=1.4,
                   label="you do not follow")
    ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), frameon=False, fontsize=8)
    return ax


def quiet():
    """Hide download bars and library warnings so cell output shows only your results."""
    import logging
    import warnings
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    os.environ["HF_HUB_VERBOSITY"] = "error"
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    warnings.filterwarnings("ignore")
    for name in ["huggingface_hub", "sentence_transformers", "faster_whisper"]:
        logging.getLogger(name).setLevel(logging.ERROR)
    # Two libraries ship the same video code and macOS prints a notice when the second loads.
    # Load both here with the notice sent nowhere.
    saved = os.dup(2)
    with open(os.devnull, "w") as nowhere:
        os.dup2(nowhere.fileno(), 2)
        try:
            import cv2  # noqa: F401
            import av  # noqa: F401
        except Exception:
            pass
        finally:
            os.dup2(saved, 2)
            os.close(saved)
    try:
        import transformers
        transformers.logging.set_verbosity_error()
        transformers.logging.disable_progress_bar()
        import ctranslate2
        ctranslate2.set_log_level(logging.ERROR)
    except Exception:
        pass  # a missing library is reported by check_setup.py, with the fix


def cached(name, items, function, every=25):
    """Run `function` on each item and remember the answers in cache/<name>.json.

    Reading photos and listening to videos is slow. The first run does the work
    and saves it; a second run finds the saved answers and finishes at once.
    """
    import json
    import time
    store = Path("cache") / f"{name}.json"
    store.parent.mkdir(exist_ok=True)
    known = json.loads(store.read_text(encoding="utf-8")) if store.is_file() else {}
    todo = [item for item in items if item not in known]
    start = time.time()
    for number, item in enumerate(todo, start=1):
        known[item] = function(item)
        if number % every == 0 or number == len(todo):
            store.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")
            print(f"{number} of {len(todo)} done ({time.time() - start:.0f} s)")
    return [known[item] for item in items]
