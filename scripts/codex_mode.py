"""Local PDF text exchange for the current Codex conversation. No API, network, or model loader."""
import argparse
from collections import Counter, defaultdict
import csv
from functools import lru_cache
import hashlib
import json
import math
import shutil
import sys
import time
from pathlib import Path
import re
import tempfile

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_layout as layout_tools
from codex_graphics import figure_rows, fill_labels


HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
CITE = re.compile(r"\[\d+(?:[,–-]\d+)*\]")
VALUE = re.compile(r"(?<![\d.,])\d+(?:,\d{3})*(?:\.\d+)?%?")
NO_START = set("，。；：、？！）》」』】〉”’%.,!?;:)]}…")
NO_END = set("（《「『【〈“‘([{")
TOKEN = re.compile(r"\[\d+(?:[,–-]\d+)*\]|\^\{[+–−0-9-]+\}|[a-zA-Z0-9α-ωΑ-Ω]+(?:[.’_+:/@-][a-zA-Z0-9α-ωΑ-Ω]+)*|.")
SCRIPT = re.compile(r"(\[\d+(?:[,–-]\d+)*\]|\^\{[+–−0-9-]+\}|(?<=κ)w|(?<=F)1(?!\d)|(?<=H)0(?!\d)|(?<=τ)B)")
FACES = {"body": "SerifCN-Regular", "bold": "SerifCN-Bold",
         "label": "SansCN-Regular", "heading": "SansCN-Bold"}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def norm(s):
    return re.sub(r"\s+", " ", s.replace("\xad", "")).strip()


def line_data(line):
    spans = [s for s in line["spans"] if s["text"]]
    if not spans:
        return None
    biggest = max(spans, key=lambda s: (len(s["text"].strip()) * s["size"], s["size"]))
    text, superscript = "", ""
    for s in spans:
        part = s["text"]
        if s["flags"] & 1 and re.fullmatch(r"[\d,\s–-]+", part):
            superscript += part
        else:
            if superscript:
                mark = re.sub(r"\s+", "", superscript)
                text += f"[{mark}]" if mark and mark[0].isdigit() else superscript
                superscript = ""
            text += part
    if superscript:
        text += "[" + re.sub(r"\s+", "", superscript) + "]"
    if not norm(text):
        return None
    face = "label" if not biggest["flags"] & 4 or re.search(
        r"Sans|Arial|Graphik|Helvetica|Calibri", biggest["font"], re.I) else "body"
    if biggest["flags"] & 16 or "bold" in biggest["font"].lower():
        face = "bold" if face == "body" else "heading"
    return dict(t=norm(text), b=[round(v, 3) for v in line["bbox"]],
                d=[round(v, 6) for v in line["dir"]], s=round(biggest["size"], 2),
                style=face, color=biggest["color"] & 0xffffff)


def group_lines(lines):
    group = []
    for r in lines:
        if r is None:
            continue
        if group:
            a = group[-1]
            x, y, xx, yy = a["b"]
            x1, y1, xx1, yy1 = r["b"]
            h = max(a["s"], r["s"])
            # Keep table cells, rotated labels and section titles independently editable.
            if (a["d"] != [1, 0] or r["d"] != [1, 0]
                    or y1-y < h*.48 or y1-yy > .92*h or max(x,x1) >= min(xx,xx1)
                    or min(a["s"],r["s"]) < h*.77
                    or (a["style"] in {"bold","heading"}) != (r["style"] in {"bold","heading"})):
                yield group
                group = []
        group.append(r)
    if group:
        yield group


def scan(doc):
    items, empty, alerts = [], [], []
    for pn, page in enumerate(doc, 1):
        start = len(items)
        if page.rotation:
            page.remove_rotation()
        blocks = page.get_text("dict", flags=0)["blocks"]
        for bi, block in enumerate(blocks):
            rows = (line_data(line) for line in block.get("lines", []))
            for k, group in enumerate(group_lines(rows), 1):
                text = " ".join(r["t"] for r in group)
                text = re.sub(r"(?<=[a-z])-\s+(?=[a-z])", "", text)
                if not any(c.isalpha() for c in text):
                    continue
                box = fitz.Rect(group[0]["b"])
                for r in group[1:]:
                    box |= fitz.Rect(r["b"])
                leader = max(group, key=lambda v: len(v["t"]))
                items.append(dict(id=f"{pn}.{bi}" + (f".{k}" if k>1 else ""), page=pn,
                                  src=text, bbox=list(map(lambda z: round(z,3),box)),
                                  erase=[r["b"] for r in group], d=leader["d"], size=leader["s"],
                                  style=leader["style"], color=leader["color"]))
        if start == len(items):
            empty.append(pn)
        if page.get_images() or len(page.get_drawings()) > 12 or start == len(items):
            alerts.append(pn)
    return {"pages":len(doc),"requires_visual_review":alerts,"no_editable_text":empty,"items":items}


def prepare(source, work, pdf, mode="auto", ocr="auto"):
    if work.exists():
        raise ValueError("工作目录已存在。请用原目录继续填写 zh/*.tsv 或选择新的目录。")
    started=time.perf_counter()
    data = scan(pdf)
    data.update(schema=1, source_sha256=digest(source), pymupdf=fitz.VersionBind,
                layout_mode=mode, compact=mode!="basic")
    work.mkdir(parents=True)
    (work / "zh").mkdir()
    dump(work / "manifest.json", data)
    with (work / "source.tsv").open("w",encoding="utf-8",newline="\n") as f:
        for it in data["items"]:
            f.write(it["id"]+"\t"+it["src"]+"\n")
    (work / "glossary.csv").write_text("source,target,tgt_lng\n", encoding="utf-8-sig")
    status = {"work":str(work), "items":len(data["items"]), **{
        k:data[k] for k in ("pages","no_editable_text","requires_visual_review")}}
    status.update(layout_tools.write_requests(work, data["items"], data["compact"]))
    status["queue_seconds"]=round(time.perf_counter()-started,3)
    if data["compact"]:
        print("清单已就绪，可以读取 translate.tsv。正在本机分析图表。",file=sys.stderr,flush=True)
        plan=layout_tools.plan(work,data,pdf,mode,ocr)
        status.update({k:plan[k] for k in ("backend","model_pages","ocr","warnings")})
        status["figure_pages"]=list(plan["graphic_regions"])
    status["prepare_seconds"]=round(time.perf_counter()-started,3)
    dump(work/"prepare.json",status)
    print(json.dumps(status,ensure_ascii=False))


def read_tsv(work, data):
    valid = {i["id"] for i in data["items"]}
    result = {}
    for path in sorted((work / "zh").glob("*.tsv")):
        for n,row in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not row.strip():
                continue
            key, _, text = row.partition("\t")
            text = text.strip().replace("\\n","\n")
            if key not in valid or key in result or not text or "\t" in text:
                raise ValueError(f"{path.name} 第 {n} 行编号未知、重复或译文格式有误：{key}。")
            result[key] = text
    if data.get("compact"):
        layout_tools.expand(data["items"], result)
    missing = sorted(valid - set(result))
    if missing:
        raise ValueError(f"缺少 {len(missing)} 个块，例如 {', '.join(missing[:12])}。")
    return result


def get_glossary(work):
    with (work / "glossary.csv").open(encoding="utf-8-sig",newline="") as f:
        rows = list(csv.DictReader(f))
    seen = set()
    for row in rows:
        key = (row.get("source") or "").strip()
        if (not key or key in seen or not (row.get("target") or "").strip()
                or row.get("tgt_lng") != "zh-CN"):
            raise ValueError(f"术语缺项、语言错误或原词重复：{key}。")
        seen.add(key)
    if not seen:
        raise ValueError("请在 glossary.csv 填写本次术语。")
    return len(seen)


class Fonts:
    def __init__(self, folder=None):
        folder = folder or Path.home()/".cache"/"babeldoc"/"fonts"
        self.faces = {}
        for key, suffix in FACES.items():
            path = folder/("SourceHan"+suffix+".ttf")
            if not path.is_file():
                path = folder/"SourceHanSansCN-Regular.ttf"
            if path.is_file():
                self.faces[key] = ("PTCN"+key, fitz.Font(fontfile=str(path)), str(path))
            else:
                # Embed the bundled font. The predefined PDF china-s resource uses
                # full-width Latin letters, inconsistent with Font.text_length.
                self.faces[key] = ("PTCNfallback", fitz.Font("china-s"), None)
        self.bound = set()
        self.characters = defaultdict(set)
        self.refs = {}
        self.panel = None

    def start_page(self, page):
        # Commit translated text as one overlay, rather than rewrapping the
        # entire page content stream for every line and superscript.
        self.panel = page.new_shape()

    def finish_page(self):
        if self.panel is not None:
            self.panel.commit(overlay=True)
            self.panel = None

    def bind(self, page, name, file, font):
        """Share an embedded font within one document without replacing source resources."""
        doc = page.parent
        entry = (id(doc), name)
        ref = self.refs.get(entry)
        current = [r[0] for r in page.get_fonts() if r[4] == name]
        if current and current != [ref]:
            raise ValueError(f"第 {page.number+1} 页字体资源 {name} 同名，请另取资源名。")
        if not current and ref:
            # Follow indirect resource dictionaries explicitly. Never replace
            # inherited dictionaries or remove an existing font mapping.
            parent, path = page.xref, ""
            for field in ("Resources", "Font"):
                kind, v = doc.xref_get_key(parent, path + field)
                if kind == "xref":
                    parent, path = int(v.split()[0]), ""
                elif kind == "dict":
                    path += field + "/"
                else:
                    break
            else:
                if doc.xref_get_key(parent, path + name)[0] == "null":
                    doc.xref_set_key(parent, path + name, f"{ref} 0 R")
                    current = [r[0] for r in page.get_fonts() if r[4] == name]
        if not current:
            args = {"fontfile":file} if file else {"fontbuffer":font.buffer}
            self.refs[entry] = page.insert_font(fontname=name, **args)

    def fix_unicode(self, doc):
        """Resolve CJK glyph aliases to the actual Unicode used by this translation."""
        identifiers = {v[0]:v[1] for v in self.faces.values()}
        seen = set()
        for page in doc:
            for ref, _, _, _, name, enc in page.get_fonts():
                if ref in seen or enc != "Identity-H" or name not in identifiers:
                    continue
                if (page.number,name) not in self.bound:
                    continue
                seen.add(ref)
                font = identifiers[name]
                charmap = {}
                for c in sorted(self.characters[name]):
                    gid = font.has_glyph(ord(c))
                    if gid:
                        charmap.setdefault(gid,c)
                lines = [f"<{gid:04X}> <{ch.encode('utf-16-be').hex()}>"
                         for gid,ch in sorted(charmap.items())]
                if not lines:
                    continue
                result = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
                          "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
                          "/CMapName /PT-UCS def", "/CMapType 2 def",
                          "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange"]
                for i in range(0,len(lines),100):
                    part = lines[i:i+100]
                    result.extend([f"{len(part)} beginbfchar",*part,"endbfchar"])
                result.extend(["endcmap","CMapName currentdict /CMap defineresource pop","end","end"])
                cmap = doc.get_new_xref()
                doc.update_object(cmap,"<<>>")
                doc.update_stream(cmap,("\n".join(result)+"\n").encode("ascii"))
                doc.xref_set_key(ref,"ToUnicode",f"{cmap} 0 R")

    @lru_cache(maxsize=32768)
    def unit(self, face, text):
        return self.faces[face][1].text_length(text, fontsize=1)

    def put(self, page, pt, s, face, size, color, angle=0):
        if not s:
            return
        name, font, file = self.faces[face]
        ident = (page.number, name)
        if ident not in self.bound:
            self.bind(page, name, file, font)
            self.bound.add(ident)
        bad = {v for v in s if not v.isspace() and not font.has_glyph(ord(v))}
        if bad:
            raise ValueError(f"第 {page.number+1} 页字体缺少字符 {sorted(bad)}，请换字体或用等效记法。")
        self.characters[name].update(s)
        origin = fitz.Point(pt)
        surface = self.panel if self.panel is not None else page
        surface.insert_text(origin, s, fontname=name, fontsize=size, color=color,
                            morph=(origin, fitz.Matrix(angle)) if angle else None)

    def wrap(self, face, text, limit):
        lines = []
        for para in text.split("\n"):
            row, width = "", 0
            # Bind opening and closing punctuation before line wrapping. Moving
            # just the final character would break e.g. "(2025)." or "GPT-4o，".
            words = []
            for token in TOKEN.findall(para):
                if (words and (token[0] in NO_START or words[-1][-1] in NO_END
                               or token.startswith("^{") or CITE.fullmatch(token))
                        and self.unit(face,words[-1]+token) <= limit):
                    words[-1] += token
                else:
                    words.append(token)
            for word in words:
                parts = [word] if self.unit(face,word) <= limit else list(word)
                for token in parts:
                    dx = self.unit(face,token)
                    if width+dx > limit+1e-5 and row:
                        if row.rstrip():
                            lines.append(row.rstrip())
                        row, width = "", 0
                    if not row and token == " ":
                        continue
                    row += token
                    width += dx
            lines.append(row.rstrip())
        return lines


def paint(page, fonts, item, text, options):
    """Fill one box. Work in a local coordinate system also for angled axis labels."""
    box = fitz.Rect(options.get("bbox", item["bbox"]))
    if box.is_empty or box.is_infinite or not (page.rect+(-.2,-.2,.2,.2)).contains(box):
        raise ValueError(f"无效或越界的文本框 {item['id']}。")
    face = options.get("style", item["style"])
    align = options.get("align", "left")
    if face not in FACES or align not in {"left","center","right"}:
        raise ValueError(f"无效字体或对齐方式 {item['id']}。")
    color = fitz.sRGB_to_pdf(int(options.get("color",item["color"])))
    ux,uy = item["d"]
    deg = -math.degrees(math.atan2(uy,ux))
    target = float(options.get("size", item["size"]))
    if not 0 < target < 400:
        raise ValueError(f"无效字号 {item['id']}。")
    rotated = abs(deg) > .01
    cx,cy = (box.x0+box.x1)/2, (box.y0+box.y1)/2
    if rotated:
        height = item["size"]
        width = max(box.width*abs(ux)+box.height*abs(uy)-2*height*abs(ux*uy),1)
    else:
        height,width = box.height,box.width
    nsrc = len(item["erase"])
    max_pt = target if rotated or nsrc == 1 or "size" in options else target*1.075
    # Guard tiny source boxes and pathological unbreakable words.
    for j in range(110):
        size = max_pt * (1-j*.006)
        rows = text.split("\n") if rotated else fonts.wrap(face,text,width/size)
        wide = max(fonts.unit(face,r) for r in rows) * size
        minimum_step = 1.29 if nsrc >= 6 else 1.15
        if (wide <= width+.02 and ((len(rows)-1)*minimum_step+1)*size <= height+.12
                and (not rotated or len(rows)==1)):
            break
    else:
        raise ValueError(f"{item['id']} 回填过密，请精简或调整 layout.json 后再生成。")
    step = min(size*1.55, (height-size)/max(1,len(rows)-1))
    free = height - size - (len(rows)-1)*step
    # Fit original bounding box using the reference CJK baseline.
    pad = free*.50 if len(rows)==1 or align=="center" else min(free*.35, size*.18)
    y = -height*.5 + pad + .872*size
    for row in rows:
        measured = fonts.unit(face,row)*size
        x = -.5*width + (width-measured)*{"left":0,"right":1,"center":.5}[align]
        if rotated:
            fonts.put(page,(cx+x*ux-y*uy, cy+x*uy+y*ux),row,face,size,color,deg)
        else:
            # Reference markers and the two common statistic subscripts stay compact.
            for index,run in enumerate(SCRIPT.split(row)):
                if not run:
                    continue
                ref = bool(CITE.fullmatch(run))
                power = index % 2 == 1 and run.startswith("^{")
                if power:
                    run = run[2:-1]
                sub = index % 2 == 1 and not ref and not power
                shift = -.31 if ref or power else (.14 if sub else 0)
                fs = size*(.72 if ref or sub or power else 1)
                fonts.put(page, (cx+x,cy+y+size*shift),run,face,fs,
                          (0,.38,.59) if ref else color)
                x += fonts.unit(face,run)*fs
        y += step
    return {"pt":round(size,2),"ratio":round(size/target,2),"lines":len(rows)}


def erase_text(page, item):
    ux,uy = item["d"]
    for box in item["erase"]:
        rect = fitz.Rect(box)
        if abs(ux*uy) < .0001:
            # Only intersect the centre strip of each line; neighbouring rows stay intact.
            dx, dy = (0, rect.height*.16) if abs(ux)>.5 else (rect.width*.16, 0)
            page.add_redact_annot(rect+(dx,dy,-dx,-dy), fill=False, cross_out=False)
        else:
            height = item["size"]
            width = rect.width*abs(ux)+rect.height*abs(uy)-2*height*abs(ux*uy)
            steps = max(1, math.ceil(width/(.50*height)))
            centre = (rect.tl+rect.br)*.5
            for k in range(steps):
                pt = centre + fitz.Point(ux,uy) * (width*((k+.5)/steps-.5))
                b = .18*height
                page.add_redact_annot((pt.x-b,pt.y-b,pt.x+b,pt.y+b), fill=False,cross_out=False)


def render(source, work, pdf, dest, fonts_path, review=None):
    started=time.perf_counter()
    data = json.loads((work/"manifest.json").read_text(encoding="utf-8"))
    if data.get("schema") != 1 or data["source_sha256"] != digest(source) or data["pages"] != len(pdf):
        raise ValueError("原文或工作目录不匹配，请检查 PDF 和 manifest.json。")
    if dest.exists() or dest.suffix.lower() != ".pdf":
        raise ValueError("请指定尚不存在的 PDF 路径。")
    if review is not None and (review.exists() or review.resolve()==dest.resolve()
            or review.resolve() in dest.resolve().parents):
        raise ValueError("请使用独立且尚不存在的校对目录。")
    rows = read_tsv(work,data)
    plan={}
    if data.get("compact"):
        if not (work/"prepare.json").is_file():
            raise ValueError("版面分析尚未完成。请先检查提取命令的结果。")
        plan=json.loads((work/"regions.json").read_text(encoding="utf-8"))
        if plan["source_sha256"]!=data["source_sha256"]:
            raise ValueError("版面识别数据与原文不匹配。")
    graphics,unresolved=figure_rows(work,data)
    terms = get_glossary(work)
    config = work / "layout.json"
    layout = json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else {}
    allowed = {"bbox","style","align","size","color","order"}
    if set(layout)-set(rows) or any(not isinstance(v,dict) or set(v)-allowed for v in layout.values()):
        raise ValueError("layout.json 中有未知编号或无效样式。")
    by_page = defaultdict(list)
    report = {"pages":len(pdf),"terms":terms,"kept":[],"translated":{},
              "automatic_styles":{}, "graphics_filled":{}, "ocr_to_review":unresolved,
              "figure_pages":[int(n) for n in plan.get("graphic_regions",{})],
              "numbers_to_review":[], "citations_to_review":[],
              "no_editable_text":data["no_editable_text"],"requires_visual_review":data["requires_visual_review"]}
    for it in data["items"]:
        key = it["id"]
        zh,src = rows[key],it["src"]
        if zh == "=":
            report["kept"].append(key)
            continue
        by_page[it["page"]].append(it)
        for pattern, label in ((CITE,"citations_to_review"),(VALUE,"numbers_to_review")):
            a,b = [Counter(z.replace(",","") for z in pattern.findall(s)) for s in (src,zh)]
            if a != b:
                report[label].append({"id":key, "source_only":list((a-b).elements()),
                                      "target_only":list((b-a).elements())})
    fonts = Fonts(fonts_path)
    failures = []
    for pn,page in enumerate(pdf,1):
        if page.rotation:
            page.remove_rotation()
        items = sorted(by_page[pn],key=lambda it:float(layout.get(it["id"],{}).get("order",0)))
        if not items and not graphics.get(pn):
            continue
        if any(a.type[0]==fitz.PDF_ANNOT_REDACT for a in page.annots()):
            raise ValueError(f"第 {pn} 页已有未执行的删改批注，请先提供干净的原文。")
        overrides={}
        original_words = [fitz.Rect(r[:4]) for r in page.get_text("words")] if data.get("compact") or graphics.get(pn) else []
        if data.get("compact"):
            obstacles = original_words.copy()
            obstacles.extend(fitz.Rect(r) for kind,r,*_ in page.get_bboxlog()
                             if kind in ("stroke-path","fill-path","fill-image"))
            for it in items:
                k=it["id"]
                if k in layout:
                    continue
                style=layout_tools.auto_style(it,rows[k],page,obstacles,
                    plan["regions"].get(str(pn),[]),fonts)
                if style:
                    overrides[k]=style
            report["automatic_styles"].update(overrides)
        if items:
            for it in items:
                erase_text(page,it)
            page.apply_redactions(images=0,graphics=0,text=0)
        fonts.start_page(page)
        if graphics.get(pn):
            try:
                report["graphics_filled"].update(fill_labels(page,graphics[pn],fonts,paint,original_words))
            except ValueError as exc:
                failures.append({"page":pn,"id":"figure","reason":str(exc)})
        for it in items:
            k = it["id"]
            try:
                report["translated"][k] = paint(page,fonts,it,rows[k],layout.get(k,overrides.get(k,{})))
            except ValueError as exc:
                failures.append({"page":pn,"id":k,"reason":str(exc)})
        fonts.finish_page()
    if failures:
        dump(work/"fit-errors.json",{"destination":str(dest),"errors":failures})
        raise ValueError(f"共 {len(failures)} 处待修订，未生成译稿。见 fit-errors.json。"
                         + " ".join(i["reason"] for i in failures[:4]))
    report["small_text"] = [k for group in ("translated","graphics_filled")
                            for k,v in report[group].items() if v["ratio"] < .82]
    if not any(HAN.search(z) for z in rows.values()) and not any(
            HAN.search(t) for group in graphics.values() for _,t in group):
        raise ValueError("没有可回填的中文内容。扫描稿请先在副本中逐页处理。")
    dest.parent.mkdir(parents=True,exist_ok=True)
    pdf.subset_fonts()
    fonts.fix_unicode(pdf)
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix=".pt-layout-") as tmp:
        path = Path(tmp)/"draft.pdf"
        pdf.save(path,garbage=3,deflate=True)
        with fitz.open(path) as check:
            if len(check)!=data["pages"]:
                raise ValueError("回填后页数发生变化。")
            report["han_per_page"] = [len(HAN.findall(p.get_text())) for p in check]
        with path.open("rb") as reader, dest.open("xb") as writer:
            shutil.copyfileobj(reader,writer)
    report["render_seconds"]=round(time.perf_counter()-started,3)
    report["draft"]=str(dest)
    dump(work/"render.json", report)
    if review is not None:
        from audit import review as audit_pages
        checked=audit_pages(source,dest,review)
        report["audit"]={"directory":str(review),"blocked_pages":checked["blocked_pages"],
                         "findings_by_type":checked["findings_by_type"]}
        # This is a review order, not permission to omit the remaining figures.
        focus=defaultdict(list)
        for page in checked["blocked_pages"]:
            focus[page].append("audit_blocked")
        for pn,n in enumerate(report["han_per_page"],1):
            if not n:
                focus[pn].append("no_han")
        for pn in {int(i[1:].split(".")[0]) for i in unresolved}:
            focus[pn].append("ocr_unresolved")
        for key in ("numbers_to_review","citations_to_review","small_text"):
            for n in sorted({int((v if isinstance(v,str) else v["id"]).lstrip("g").split(".")[0])
                             for v in report[key]}):
                focus[n].append(key)
        for pn in sorted(set(report["figure_pages"]+report["requires_visual_review"])):
            focus[pn].append("check_figure")
        report["audit"]["priority_pages"]=list(focus)
        dump(review/"focus.json",{"draft":str(dest),"review_first":focus,
                                  "all_review_pages":checked["review_pages"]})
        dump(work/"render.json",report)
    print(json.dumps({"draft":str(dest),"filled":len(report["translated"]),"kept":len(report["kept"]),
                      "graphics_filled":len(report["graphics_filled"]),
                      "ocr_to_review":len(unresolved),"figure_pages":report["figure_pages"],
                      "render_seconds":report["render_seconds"], "audit":report.get("audit"),
                      "check":str(work/"render.json"),"manual_pages":report["no_editable_text"],
                      "small_text":report["small_text"]},ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser(description="供当前 Codex 对话按文本块翻译并回填，纯本地文档处理")
    parser.add_argument("source",type=Path)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--render",type=Path)
    parser.add_argument("--fonts",type=Path)
    parser.add_argument("--layout",choices=("auto","babeldoc","basic"),default="auto")
    parser.add_argument("--ocr",choices=("auto","off"),default="auto")
    parser.add_argument("--review",type=Path)
    args=parser.parse_args()
    if args.review and not args.render:
        parser.error("--review 仅与 --render 配合使用。")
    if args.render and (args.layout!="auto" or args.ocr!="auto"):
        parser.error("--layout 与 --ocr 只在提取阶段选择。")
    fitz.TOOLS.set_small_glyph_heights(True)
    try:
        with fitz.open(args.source) as pdf:
            if pdf.needs_pass or not pdf.is_pdf or not len(pdf):
                raise ValueError("需要未加密或已解锁的有效 PDF。")
            if args.render:
                render(args.source,args.work,pdf,args.render,args.fonts,args.review)
            else:
                prepare(args.source,args.work,pdf,args.layout,args.ocr)
    except (OSError, KeyError, TypeError, RuntimeError, ValueError) as exc:
        parser.exit(2, f"Codex 模式：{exc}\n")


if __name__=="__main__":
    main()
