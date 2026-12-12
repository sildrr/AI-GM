"""Build a local, page-addressable visual catalog for the adventure library."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

IMAGE_LINK = re.compile(r"!\[([^\]]*)\]\(([^()\s]+)\)")
IMAGE_SUFFIXES = {".webp", ".png", ".jpg", ".jpeg", ".gif", ".svg"}
SITE = "https://5e.kiwee.top"
PDF_TITLES = {
    "lost-mine-of-phandelver": {
        5: ("剑湾北部 · 区域地图", "剑湾 无冬城 三猪小径 区域 大地图 Sword Coast Neverwinter Triboar Trail map"),
        9: ("克拉摩窝点 · 洞穴地图", "克拉格 克拉格的洞穴 克拉摩 地精据点 第一章 洞穴 吊桥 溪流 Cragmaw Hideout Klarg cave map"),
        15: ("凡达林 · 城镇地图", "凡达林 凡达林镇 Phandalin town map"),
        20: ("红标帮藏身处 · 地下地图", "红标帮 崔森德庄园 Redbrand Hideout Tresendar Manor map"),
        29: ("雷树镇废墟 · 地图", "雷树 雷树村 毒息 Thundertree ruins Venomfang map"),
        34: ("克拉摩城堡 · 地图", "克拉摩堡 格罗尔 Cragmaw Castle King Grol map"),
        40: ("回声洞 · 矿坑地图", "回音洞 回声洞 失落矿坑 Wave Echo Cave mine map"),
    },
    "wild-sheep-chase": {
        4: ("诺克的塔楼 · 地图", "森林 树屋 诺克 Noke’s Tower The House in the Woods map"),
    },
    "death-house": {
        8: ("死亡之屋 · 楼层和地牢地图", "鬼屋 德斯特宅 层 地牢 地下室 Durst Manor Death House dungeon map"),
    },
    "wolves-of-welton": {
        5: ("威尔顿和周边 · 地图", "村庄 区域 Welton and the Surrounding Area map"),
        6: ("狼穴入口 · 地图", "巢穴 入口 Welton Wolves’ Den wolf den map"),
        12: ("威尔顿和周边 · 整页地图", "村庄 区域 Welton and the Surrounding Area map"),
        13: ("狼穴 · 整页地图", "洞穴 巢穴 Welton Wolves’ Den wolf den map"),
    },
    "the-haunting": {
        24: ("科比特老宅 · 地图与图示", "科比特宅 老宅地图 Corbitt House floor plan"),
        25: ("科比特老宅 · 楼层地图", "楼层 地图 一楼 二楼 Corbitt House floor plan"),
    },
    "the-lightless-beacon": {
        16: ("灯塔岛 · 灯塔地图", "灯塔 岛屿 平面图 Beacon Island Lighthouse map"),
        17: ("灯塔岛 · 灯塔图示", "灯塔 平面图 立面图 Beacon Island Lighthouse map"),
        18: ("灯塔岛 · 灯塔图示", "灯塔 平面图 立面图 Beacon Island Lighthouse map"),
    },
    "scritch-scratch": {
        11: ("穆斯科比 · 村庄图示", "地图 Muscoby village"),
        16: ("老古尔廷小屋 · 图示", "地图 Old Gurteen cottage"),
        25: ("窸窣抓挠 · 地图", "村庄 小屋 map"),
        26: ("窸窣抓挠 · 地图", "村庄 小屋 map"),
    },
}


def link_path(link):
    return Path(unquote(urlsplit(link).path))


class VisualIndex:
    def __init__(self, output):
        self.output = Path(output)
        self.images = self.output / "visuals"
        self.images.mkdir(parents=True, exist_ok=True)
        self.sources = self.output / "visual-sources"
        self.records = []
        self.missing = []
        self.downloads = {}

    def add(self, image, slug, suffix, title, locator, source, *, kind="illustration", section="", keywords="", nearby=""):
        from PIL import Image

        with Image.open(image) as original:
            # Compose transparency against paper so lines and labels remain legible.
            rgba = original.convert("RGBA")
            rgba.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
            paper = Image.new("RGB", rgba.size, "white")
            paper.paste(rgba, mask=rgba.getchannel("A"))
            buffer = BytesIO()
            paper.save(buffer, "JPEG", quality=90, optimize=True, subsampling=0)
        data = buffer.getvalue()
        digest = sha256(data).hexdigest()
        filename = self.images / (digest + ".jpg")
        if not filename.exists():
            filename.write_bytes(data)
        self.records.append(dict(
            id=f"{slug}:visual:{suffix}", collection_id=slug, title=title, kind=kind,
            section=section, locator=locator, source=source, audience="gm_only",
            width=paper.width, height=paper.height, sha256=digest,
            keywords=keywords, nearby=nearby[:10000],
        ))

    def pdf(self, slug, path, source, *, pages=None, label=""):
        import pymupdf

        with pymupdf.open(path) as pdf:
            pages = range(1, len(pdf) + 1) if pages is None else pages
            for number in pages:
                page = pdf[number - 1]
                text = page.get_text(sort=True)
                compact = " ".join(text.split())
                first_line = next((line.strip() for line in text.splitlines()
                                   if len(line.strip()) > 5), "")
                named = None if label else PDF_TITLES.get(slug, {}).get(number)
                locator = dict(kind="pdf_page", page=number)
                figures = [pymupdf.Rect(info["bbox"]) & page.rect for info in page.get_image_info()]
                figures = sorted(set(tuple(rect) for rect in figures if rect.width >= 64 and rect.height >= 56),
                                 key=lambda rect: (rect[1], rect[0]))
                prefix = f"{label}-" if label else ""
                suffix = f"{prefix}p{number:03}"
                default_title = f"{label + ' · ' if label else ''}第 {number} 页"
                if named or figures or page.get_drawings():
                    title, keywords = named or (default_title, "")
                    self.pdf_image(page, page.rect, slug, suffix, title, locator, source,
                                   kind="map" if named else "pdf_page", section=first_line,
                                   keywords=keywords, nearby=compact)
                # This PDF flattens artwork and backgrounds into overlapping print tiles.
                # A page rendering preserves complete figures and captions.
                crops = [] if slug == "scritch-scratch" else [
                    coords for coords in figures if pymupdf.Rect(coords).get_area() <= page.rect.get_area() * .88
                ]
                main_figure = max(crops, key=lambda coords: pymupdf.Rect(coords).get_area(), default=None) if named else None
                for index, coords in enumerate(crops, 1):
                    rect = pymupdf.Rect(coords)
                    is_map = coords == main_figure and slug in {
                        "lost-mine-of-phandelver", "wild-sheep-chase", "death-house", "wolves-of-welton",
                    }
                    title = f"{named[0]}（裁图）" if is_map else f"{default_title} · 插图 {index}"
                    self.pdf_image(page, rect, slug, f"{suffix}-fig{index:02}", title,
                                   dict(locator, bounds=list(coords)), source,
                                   kind="map" if is_map else "illustration",
                                   keywords=named[1] if is_map else "", section=first_line, nearby=compact)

    def pdf_image(self, page, rect, slug, suffix, title, locator, source, **metadata):
        import pymupdf

        scale = 2200 / max(rect.width, rect.height)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=rect, alpha=False)
        self.add(BytesIO(pixmap.tobytes("ppm")), slug, suffix, title, locator, source, **metadata)

    def markdown(self, slug, path, source, assets, *, fetch=False):
        existing = {Path(item["path"]).name: item for item in assets if item["status"] == "downloaded"}
        references, seen, headings = [], set(), []
        lines = path.read_text(encoding="utf-8").splitlines()
        for line_no, line in enumerate(lines, 1):
            if heading := re.match(r"^(#{1,6})\s+(.+)", line):
                level, title = len(heading[1]), heading[2]
                headings = [item for item in headings if item[0] < level] + [(level, title)]
            for title, link in IMAGE_LINK.findall(line):
                relative = link_path(link)
                if relative.suffix.lower() not in IMAGE_SUFFIXES or link in seen:
                    continue
                seen.add(link)
                references.append((line_no, " / ".join(item[1] for item in headings),
                                   title, relative, link, existing.get(relative.name, {})))

        if fetch:
            sources = {part for _, _, _, relative, link, _ in references
                       if not (path.parent / "images" / relative.name).is_file()
                       and (part := self.remote(link))}
            self.fetch(sources)
        used = set()
        for line_no, section, title, relative, link, entry in references:
            name = relative.name
            candidate = path.parent / "images" / name
            remote = self.remote(link)
            if remote and not candidate.is_file():
                candidate = self.cache_file(remote)
            if not candidate.is_file():
                self.missing.append(dict(collection_id=slug, source=source, line=line_no, reference=link,
                                         reason=self.downloads.get(remote, "无本地图片")))
                continue
            used.add(name)
            self.add(candidate, slug, f"l{line_no:05}-{sha256(link.encode()).hexdigest()[:10]}",
                     entry.get("caption") or title or f"{section or path.stem} · {name}",
                     dict(kind="markdown_lines", start_line=line_no, end_line=line_no),
                     source, kind=entry.get("kind", "illustration"), section=entry.get("section") or section,
                     keywords=" ".join([relative.stem, title, entry.get("variant", "")]),
                     nearby="\n".join(lines[max(0, line_no - 9):line_no + 8]))
        for name, entry in existing.items():
            if name in used or Path(name).suffix.lower() not in IMAGE_SUFFIXES:
                continue
            self.add(path.parent / "images" / name, slug, f"asset-{sha256(name.encode()).hexdigest()[:12]}",
                     entry.get("caption") or name, dict(kind="asset", filename=name), source,
                     kind=entry["kind"], section=entry.get("section", ""), keywords=entry.get("variant", ""))

    def html(self, slug, root, origin):
        entries = json.loads((root / "assets.json").read_text(encoding="utf-8"))
        for index, item in enumerate(entries, 1):
            path = root / item["file"] if item.get("file") else None
            if not path or not path.is_file():
                self.missing.append(dict(collection_id=slug, source=origin, reference=item["url"], reason="无本地图片"))
                continue
            stem = path.stem
            titles = {
                "5.9-croaker-cave": ("Croaker Cave · 蛙鸣洞穴地图", "洞穴 地图"),
                "5.10-salsvault": ("Salsvault · 萨尔斯宝库地图", "宝库 地图"),
                "06-006.sailing-to-eiselcross": ("Sailing to Eiselcross · 航海插图", "航海 冰原"),
            }
            title, keywords = titles.get(stem, (item.get("alt") or stem, ""))
            if sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError(f"Visual source checksum mismatch: {path}")
            self.add(path, slug, f"html-{index:03}", title,
                     dict(kind="html_image", url=item["url"]), origin, keywords=keywords)

    def remote(self, link):
        parsed = urlsplit(link)
        if parsed.netloc not in ("", "5e.kiwee.top") or not parsed.path.startswith(("/img/adventure/", "/img/variantrules/GoS/")):
            return None
        return SITE + parsed.path

    def cache_file(self, url):
        return self.sources / (sha256(url.encode()).hexdigest() + link_path(url).suffix.lower())

    def fetch(self, urls):
        from PIL import Image

        self.sources.mkdir(parents=True, exist_ok=True)
        todo = sorted(url for url in urls if not self.cache_file(url).is_file())

        def download(url):
            for _ in range(2):
                try:
                    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as response:
                        data = response.read(24_000_001)
                    if len(data) > 24_000_000:
                        return url, "来源图片超过 24 MB"
                    with Image.open(BytesIO(data)) as image:
                        image.verify()
                    self.cache_file(url).write_bytes(data)
                    return url, ""
                except (OSError, ValueError) as error:
                    reason = str(error)[:160]
            return url, reason

        with ThreadPoolExecutor(max_workers=8) as pool:
            for key, reason in pool.map(download, todo):
                if reason:
                    self.downloads[key] = reason
