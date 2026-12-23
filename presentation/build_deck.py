"""벤치마크 발표 덱 생성 (python-pptx). 무채색, 16:9."""
import sys
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
from pptx.oxml.ns import qn
from lxml import etree

OUT = sys.argv[1]
FONT = "Apple SD Gothic Neo"

INK = RGBColor(0x1F, 0x1F, 0x1F)
MUTED = RGBColor(0x6B, 0x6B, 0x6B)
CARD = RGBColor(0xF2, 0xF2, 0xF2)
LINE = RGBColor(0xD0, 0xD0, 0xD0)
DARK = RGBColor(0x26, 0x26, 0x26)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_ON_DARK = RGBColor(0xBF, 0xBF, 0xBF)
SERIES = [RGBColor(0x3A, 0x3A, 0x3A), RGBColor(0x8C, 0x8C, 0x8C), RGBColor(0xCC, 0xCC, 0xCC)]
KINDS = ["SQL", "SPARQL", "RDF"]
DBS = ["works_cycles", "mondial_geo", "synthea", "movie_3", "hockey"]

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]
W = 13.333
M = 0.6  # 좌우 여백


def set_font(run, size, bold=False, color=INK):
    f = run.font
    f.size, f.bold, f.color.rgb, f.name = Pt(size), bold, color, FONT
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = etree.SubElement(rpr, qn(tag))
        el.set("typeface", FONT)


def text(slide, x, y, w, h, paras, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
         space_after=6, name=None):
    """paras: str 또는 [str | (str, {opts}) | [(run, opts), ...]]"""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    if isinstance(paras, str):
        paras = [paras]
    for i, p in enumerate(paras):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = align
        para.space_after = Pt(space_after)
        runs = p if isinstance(p, list) else [p]
        for r in runs:
            t, o = (r, {}) if isinstance(r, str) else r
            run = para.add_run()
            run.text = t
            set_font(run, o.get("size", size), o.get("bold", bold), o.get("color", color))
    return tb


def bullets(slide, x, y, w, h, items, size=16, color=INK):
    tb = text(slide, x, y, w, h, items, size=size, color=color, space_after=10)
    for para in tb.text_frame.paragraphs:
        pPr = para._p.get_or_add_pPr()
        pPr.set("marL", str(Emu(Inches(0.25))))
        pPr.set("indent", str(-Emu(Inches(0.25))))
        bu = etree.SubElement(pPr, qn("a:buChar"))
        bu.set("char", "•")
    return tb


def box(slide, x, y, w, h, fill=CARD, line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE, name=None):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = 0.08
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(1)
    s.shadow.inherit = False
    if name:
        s.name = name
    return s


def arrow(slide, x1, y1, x2, y2, color=MUTED):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(2)
    ln = c.line._get_or_add_ln()
    tail = etree.SubElement(ln, qn("a:tailEnd"))
    tail.set("type", "triangle")
    return c


def bg(slide, color):
    f = slide.background.fill
    f.solid()
    f.fore_color.rgb = color


def title(slide, t, sub=None):
    text(slide, M, 0.45, W - 2 * M, 0.8, t, size=26, bold=True, name="Title")
    if sub:
        text(slide, M, 1.2, W - 2 * M, 0.45, sub, size=15, color=MUTED, name="Subtitle")


def page_no(slide, n, dark=False):
    text(slide, W - M - 0.6, 7.0, 0.6, 0.3, str(n), size=10, color=LIGHT_ON_DARK if dark else MUTED, align=PP_ALIGN.RIGHT)


def notes(slide, s):
    slide.notes_slide.notes_text_frame.text = s


def style_chart(chart, legend=True, val_fmt='0', val_max=None, val_min=0):
    chart.font.size = Pt(12)
    chart.font.name = FONT
    chart.font.color.rgb = MUTED
    chart.has_title = False
    if legend:
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(12)
        chart.legend.font.color.rgb = INK
    va = chart.value_axis
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = RGBColor(0xE3, 0xE3, 0xE3)
    va.format.line.fill.background()
    va.tick_labels.number_format = val_fmt
    va.tick_labels.number_format_is_linked = False
    va.tick_labels.font.size = Pt(11)
    if val_max is not None:
        va.maximum_scale = val_max
    va.minimum_scale = val_min
    ca = chart.category_axis
    ca.format.line.color.rgb = LINE
    ca.tick_labels.font.size = Pt(12)
    ca.tick_labels.font.color.rgb = INK
    plot = chart.plots[0]
    plot.gap_width = 70
    plot.overlap = -8
    for i, s in enumerate(plot.series):
        s.format.fill.solid()
        s.format.fill.fore_color.rgb = SERIES[i]
        s.format.line.color.rgb = RGBColor(0x59, 0x59, 0x59) if i == 2 else SERIES[i]
        s.format.line.width = Pt(0.75)
        s.invert_if_negative = False


def label_last_point(chart, fmt, size=12):
    """'전체' 묶음(마지막 카테고리)에만 값 표시."""
    for s in chart.plots[0].series:
        pt = s.points[len(list(s.values)) - 1]
        dl = pt.data_label
        dl.has_text_frame = False
        dl.position = XL_LABEL_POSITION.OUTSIDE_END
        dl.font.size = Pt(size)
        dl.font.bold = True
        dl.font.color.rgb = INK
        dLbl = dl._dLbl
        numFmt = dLbl.find(qn("c:numFmt"))
        if numFmt is None:
            numFmt = etree.SubElement(dLbl, qn("c:numFmt"))
            # numFmt 는 idx 다음 위치에 와야 한다
            dLbl.remove(numFmt)
            dLbl.insert(1, numFmt)
        numFmt.set("formatCode", fmt)
        numFmt.set("sourceLinked", "0")
        for tag in ("c:showLegendKey", "c:showVal", "c:showCatName", "c:showSerName", "c:showPercent", "c:showBubbleSize"):
            el = dLbl.find(qn(tag))
            if el is None:
                el = etree.SubElement(dLbl, qn(tag))
            el.set("val", "1" if tag == "c:showVal" else "0")


# ---------------------------------------------------------------- 데이터
ACC = {  # 정답 수 / 60
    "works_cycles": (37, 33, 35), "mondial_geo": (29, 32, 32), "synthea": (37, 36, 34),
    "movie_3": (36, 33, 34), "hockey": (28, 29, 29),
}
ACC_ALL = (167, 163, 164)
MED = {"works_cycles": (6.5, 6.6, 5.3), "mondial_geo": (7.8, 6.8, 4.4), "synthea": (6.7, 5.2, 7.9),
       "movie_3": (5.8, 5.1, 4.4), "hockey": (7.2, 6.4, 6.8)}
MED_ALL = (6.6, 6.0, 6.2)
CALLS = {"works_cycles": (3.8, 3.9, 2.1), "mondial_geo": (5.5, 4.5, 3.0), "synthea": (4.7, 3.6, 3.5),
         "movie_3": (3.5, 2.9, 1.9), "hockey": (4.5, 4.1, 2.1)}
CALLS_ALL = (4.4, 3.8, 2.5)
CATS = DBS + ["전체"]

n = 0

# ================================================================ 1. 표지
s = prs.slides.add_slide(BLANK); n += 1
bg(s, DARK)
text(s, M, 2.2, W - 2 * M, 0.5, "BENCHMARK REPORT", size=14, bold=True, color=LIGHT_ON_DARK)
text(s, M, 2.75, W - 2 * M, 1.6, "온톨로지 기반 DB 질의 에이전트\n벤치마크 결과", size=40, bold=True, color=WHITE, space_after=0)
text(s, M, 4.75, W - 2 * M, 0.5, "BIRD 5개 DB · 300문항 · SQL / SPARQL / RDF 세 가지 질의 방식 비교", size=18, color=LIGHT_ON_DARK)
text(s, M, 6.6, 4, 0.4, "2026. 12", size=12, color=LIGHT_ON_DARK)
notes(s, "온톨로지를 활용한 DB 질의 에이전트를 BIRD 벤치마크의 5개 DB, 300개 질문으로 평가한 결과를 공유합니다. "
         "발표 순서는 평가 대상, 데이터셋과 DB 스펙, 벤치마크 결과, 마무리입니다.")

# ================================================================ 3. 섹션: 메커니즘
def section(num, name, sub):
    global n
    s = prs.slides.add_slide(BLANK); n += 1
    bg(s, DARK)
    text(s, M, 2.6, 3, 1.0, num, size=54, bold=True, color=LIGHT_ON_DARK)
    text(s, M, 3.7, W - 2 * M, 0.9, name, size=36, bold=True, color=WHITE)
    text(s, M, 4.6, W - 2 * M, 0.5, sub, size=16, color=LIGHT_ON_DARK)
    page_no(s, n, dark=True)
    return s

s = section("01", "평가 대상", "온톨로지 생성과 DB 연결 방법")
notes(s, "먼저 평가 대상인 온톨로지가 어떻게 만들어졌는지, 그리고 이 온톨로지를 DB와 어떻게 연결해 평가했는지 설명드리겠습니다.")

# ================================================================ 4. 온톨로지 생성
s = prs.slides.add_slide(BLANK); n += 1
title(s, "온톨로지 생성", "평가 대상 온톨로지가 만들어지는 과정")
steps = [
    ("입력", "Oracle DB 스키마\n(테이블 · 컬럼 · 외래키)"),
    ("기본 매핑", "테이블 → 클래스\n외래키 → 관계"),
    ("LLM 보강", "설명 · 관계 추가\n다른 LLM이 검증"),
    ("온톨로지", "DB별 OWL 1개"),
]
bw, bh, by = 2.65, 2.5, 2.15
bgap = (W - 2 * M - 4 * bw) / 3
for i, (h, d) in enumerate(steps):
    x = M + i * (bw + bgap)
    box(s, x, by, bw, bh, fill=DARK if i == 3 else CARD, name=f"Step {i + 1}")
    on_dark = i == 3
    text(s, x + 0.25, by + 0.25, 0.6, 0.4, f"{i + 1:02d}", size=14, bold=True, color=LIGHT_ON_DARK if on_dark else MUTED)
    text(s, x + 0.25, by + 0.65, bw - 0.5, 0.5, h, size=18, bold=True, color=WHITE if on_dark else INK)
    text(s, x + 0.25, by + 1.2, bw - 0.5, 1.25, d, size=13, color=LIGHT_ON_DARK if on_dark else MUTED, space_after=0)
    if i < 3:
        arrow(s, x + bw + 0.08, by + bh / 2, x + bw + bgap - 0.08, by + bh / 2)
box(s, M, 5.15, W - 2 * M, 1.45, fill=WHITE, line=LINE, name="Provenance")
text(s, M + 0.35, 5.35, W - 2 * M - 0.7, 0.4, "원본 출처 기록", size=15, bold=True)
text(s, M + 0.35, 5.8, W - 2 * M - 0.7, 0.7,
     "모든 클래스에는 원본 테이블, 모든 속성에는 원본 테이블 · 컬럼을 출처(prov:wasDerivedFrom)로 기록",
     size=14, color=MUTED)
page_no(s, n)
notes(s, "온톨로지는 DB 스키마에서 만듭니다. 먼저 테이블은 클래스로, 외래키는 관계로 기계적으로 옮깁니다. "
         "그다음 LLM이 테이블마다 스키마와 외래키, 앞서 만든 온톨로지를 참고해 설명과 관계를 추가하고, 다른 LLM이 이를 검증합니다. "
         "결과는 DB마다 하나의 OWL 온톨로지이고, 모든 클래스와 속성에는 원본 테이블과 컬럼이 출처로 기록됩니다.")

# ================================================================ 5. DB와 온톨로지 연결 2가지
s = prs.slides.add_slide(BLANK); n += 1
title(s, "온톨로지와 DB를 연결하는 2가지 방법", "생성된 온톨로지를 평가하는 방식")
methods = [
    ("방법 1 · SPARQL", "온톨로지 → SQL", [
        "에이전트가 SPARQL로 온톨로지를 검색",
        "클래스 · 관계와 원본 테이블 · 컬럼 파악",
        "SQL을 작성해 Oracle DB에서 조회",
    ], "온톨로지 검색 전에는 SQL 실행 차단"),
    ("방법 2 · RDF", "Oracle RDF 그래프", [
        "온톨로지와 DB 스키마로 R2RML 매핑 생성",
        "Oracle RDF 그래프에 온톨로지 저장, R2RML은 RDF View로 등록",
        "에이전트가 SPARQL로 데이터를 직접 조회",
    ], "R2RML: RDB to RDF Mapping Language (W3C 표준)"),
]
cw, gap, cy, ch = (W - 2 * M - 0.32) / 2, 0.32, 1.95, 3.75
for i, (h, tag, items, foot) in enumerate(methods):
    x = M + i * (cw + gap)
    box(s, x, cy, cw, ch, name=f"Method {i + 1}")
    text(s, x + 0.35, cy + 0.3, cw - 0.7, 0.5, h, size=20, bold=True)
    text(s, x + 0.35, cy + 0.8, cw - 0.7, 0.4, tag, size=13, color=MUTED)
    for j, it in enumerate(items):
        yy = cy + 1.3 + j * 0.72
        c = box(s, x + 0.35, yy, 0.38, 0.38, fill=DARK, shape=MSO_SHAPE.OVAL, name=f"Method {i + 1} step {j + 1}")
        text(s, x + 0.35, yy, 0.38, 0.38, str(j + 1), size=12, bold=True, color=WHITE, align=PP_ALIGN.CENTER,
             anchor=MSO_ANCHOR.MIDDLE, space_after=0)
        text(s, x + 0.9, yy - 0.06, cw - 1.25, 0.52, it, size=14, anchor=MSO_ANCHOR.MIDDLE, space_after=0)
    text(s, x + 0.35, cy + ch - 0.45, cw - 0.7, 0.35, foot, size=12, color=MUTED)
box(s, M, 5.8, W - 2 * M, 0.85, fill=WHITE, line=LINE, name="Baseline")
text(s, M + 0.35, 5.8, W - 2 * M - 0.7, 0.85,
     [[("비교 기준선 · SQL", {"bold": True, "color": INK}),
       ("     온톨로지 없이 DB 데이터 사전으로 스키마를 탐색한 뒤 SQL로 조회", {})]],
     size=14, color=MUTED, anchor=MSO_ANCHOR.MIDDLE, space_after=0)
text(s, M, 6.85, W - 2 * M - 1.0, 0.35,
     "SQL · SPARQL 쿼리 생성 모델: Claude Haiku 5.5 (세 방식 동일)",
     size=11, color=MUTED)
page_no(s, n)
notes(s, "생성한 온톨로지를 평가하기 위해 온톨로지와 DB를 두 가지 방법으로 연결했습니다. "
         "방법 1은 에이전트가 SPARQL로 온톨로지를 검색해 필요한 클래스와 관계, 원본 테이블과 컬럼을 찾은 뒤 SQL을 작성해 Oracle DB에서 조회합니다. 온톨로지 검색 전에는 SQL 실행을 막았습니다. "
         "방법 2는 온톨로지와 DB 스키마로 R2RML, 즉 RDB to RDF Mapping Language 매핑을 만듭니다. 관계형 DB의 테이블과 컬럼을 RDF로 연결하는 W3C 표준입니다. "
         "그다음 Oracle Database의 RDF 그래프 기능으로 온톨로지는 그래프로 저장하고, R2RML 매핑은 RDF View로 등록합니다. RDF View는 데이터를 복제하지 않고 원본 테이블을 그대로 RDF로 보여 주므로, 에이전트는 SQL 없이 SPARQL만으로 데이터를 조회합니다. "
         "비교 기준선으로 온톨로지 없이 데이터 사전을 탐색해 SQL을 쓰는 방식을 함께 돌렸습니다. "
         "크레딧 비용 때문에 이번 테스트에서는 세 방식 모두 SQL과 SPARQL 쿼리 생성에 Claude Haiku를 사용했습니다.")

# ================================================================ 6. 섹션: 데이터셋
s = section("02", "데이터셋과 DB 스펙", "생성된 온톨로지를 평가하기 위한 BIRD 벤치마크와 5개 DB")
notes(s, "이렇게 생성한 온톨로지를 평가하기 위해 사용한 데이터셋과 DB입니다.")

# ================================================================ 7. BIRD
s = prs.slides.add_slide(BLANK); n += 1
title(s, "BIRD 벤치마크", "NeurIPS 2023 게재")
bullets(s, M, 2.0, 5.6, 4.2, [
    "자연어 질문을 SQL로 바꾸는 능력을 평가하는 벤치마크",
    "논문이 제시한 과제: 노이즈가 있는 DB 값, 외부 지식(evidence), SQL 효율",
    "DB당 평균 행 수 약 549K (Spider 약 2K)",
    "공개 DB 수집처: Kaggle, CTU Prague 관계형 데이터 저장소, 직접 구축",
    "이번 평가는 공개된 train 데이터(69개 DB)에서 5개 DB를 선정",
], size=16)
stats = [("12,751", "질문-SQL 쌍"), ("95", "데이터베이스"), ("33.4 GB", "전체 DB 크기"), ("37", "전문 도메인")]
sx, sw, sh = 7.0, 2.75, 1.95
for i, (v, l) in enumerate(stats):
    x = sx + (i % 2) * (sw + 0.25)
    y = 1.95 + (i // 2) * (sh + 0.25)
    box(s, x, y, sw, sh, name=f"Stat {l}")
    text(s, x + 0.3, y + 0.4, sw - 0.6, 0.8, v, size=34, bold=True)
    text(s, x + 0.3, y + 1.2, sw - 0.6, 0.4, l, size=14, color=MUTED)
text(s, M, 6.7, W - 2 * M, 0.4, "출처: Li et al., \"Can LLM Already Serve as A Database Interface? A BIg Bench for Large-Scale Database Grounded Text-to-SQLs\", NeurIPS 2023",
     size=10, color=MUTED)
page_no(s, n)
notes(s, "BIRD는 NeurIPS 2023에 게재된 Text-to-SQL 벤치마크로, 95개 DB와 12,751개의 질문-SQL 쌍으로 구성됩니다. "
         "논문은 노이즈가 있는 DB 값, 질문과 DB 값을 잇는 외부 지식, 대용량 DB에서의 SQL 효율을 핵심 과제로 제시합니다. "
         "Spider와 비교하면 DB당 행 수가 약 2천 행 대 55만 행입니다. 이번 평가는 공개된 train 데이터의 69개 DB 중 5개를 골랐습니다.")

# ================================================================ 8. DB 선정과 도메인
s = prs.slides.add_slide(BLANK); n += 1
title(s, "선정 DB", "DB 선정 기준과 도메인")
rows = [
    ("DB", "도메인", "담긴 데이터", "선정 기준"),
    ("works_cycles", "기업 업무", "자전거 회사의 영업 · 구매 · 생산 · 인사", "테이블 · 외래키 수 상위"),
    ("mondial_geo", "지리 · 정치", "국가 · 도시 · 강 · 산 · 국경 · 인구 구성", "테이블 · 외래키 수 상위\n복합 외래키 수 상위"),
    ("hockey", "스포츠 통계", "아이스하키 선수 · 팀 · 시즌 기록", "복합 외래키 수 상위"),
    ("synthea", "의료", "환자의 진료 · 진단 · 투약 · 검사 기록", "기존 활용 데이터"),
    ("movie_3", "유통 · 대여", "DVD 대여점의 영화 · 고객 · 대여 · 결제", "기존 활용 데이터"),
]
tbl = s.shapes.add_table(len(rows), 4, Inches(M), Inches(1.95), Inches(W - 2 * M), Inches(4.6)).table
widths = [2.3, 1.9, 5.0, 2.93]
for i, wd in enumerate(widths):
    tbl.columns[i].width = Inches(wd)
for r, row in enumerate(rows):
    tbl.rows[r].height = Inches(0.6 if r == 0 else 0.8)
    for c, val in enumerate(row):
        cell = tbl.cell(r, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = DARK if r == 0 else (CARD if r % 2 == 0 else WHITE)
        cell.margin_left = cell.margin_right = Inches(0.15)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        tf.word_wrap = True
        lines = val.split("\n")
        for li, ln in enumerate(lines):
            para = tf.paragraphs[0] if li == 0 else tf.add_paragraph()
            run = para.add_run()
            run.text = ln
            set_font(run, 14 if r == 0 else 14, bold=(r == 0 or c == 0), color=WHITE if r == 0 else INK)
tbl_el = tbl._tbl
tblPr = tbl_el.tblPr
tblPr.set("firstRow", "1")
tblPr.set("bandRow", "0")
page_no(s, n)
notes(s, "BIRD train 데이터의 DB를 테이블 수, 외래키 수, 여러 컬럼으로 이뤄진 복합 외래키 수로 분석해 골랐습니다. "
         "works_cycles와 mondial_geo는 테이블과 외래키가 가장 많고, hockey와 mondial_geo는 복합 외래키가 가장 많습니다. "
         "여기에 기존에 활용하던 synthea와 movie_3를 더했습니다.")

# ================================================================ 9. DB 스펙 표
s = prs.slides.add_slide(BLANK); n += 1
title(s, "DB 스펙", "DB 규모와 생성된 온톨로지 규모")
hdr = ["DB", "테이블", "컬럼", "외래키", "복합 외래키", "전체 행 수", "크기(MB)", "온톨로지\n클래스", "온톨로지\n속성"]
spec = [
    ("works_cycles", 65, 455, 86, 1, 719435, 109.4, 65, 461),
    ("mondial_geo", 34, 139, 63, 15, 21056, 2.0, 34, 156),
    ("hockey", 22, 300, 27, 15, 96061, 6.6, 22, 315),
    ("synthea", 11, 85, 18, 0, 170810, 36.8, 11, 85),
    ("movie_3", 16, 89, 22, 0, 47273, 6.1, 16, 91),
]
tbl = s.shapes.add_table(len(spec) + 1, len(hdr), Inches(M), Inches(1.95), Inches(W - 2 * M), Inches(4.3)).table
widths = [2.2, 1.0, 1.0, 1.0, 1.35, 1.65, 1.3, 1.3, 1.33]
for i, wd in enumerate(widths):
    tbl.columns[i].width = Inches(wd)
for r in range(len(spec) + 1):
    tbl.rows[r].height = Inches(0.85 if r == 0 else 0.69)
    for c in range(len(hdr)):
        cell = tbl.cell(r, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = DARK if r == 0 else (CARD if r % 2 == 0 else WHITE)
        cell.margin_left = cell.margin_right = Inches(0.12)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        if r == 0:
            val = hdr[c]
        else:
            v = spec[r - 1][c]
            val = f"{v:,}" if isinstance(v, int) else (f"{v:.1f}" if isinstance(v, float) else v)
        tf = cell.text_frame
        tf.word_wrap = True
        for li, ln in enumerate(val.split("\n")):
            para = tf.paragraphs[0] if li == 0 else tf.add_paragraph()
            para.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.RIGHT
            run = para.add_run()
            run.text = ln
            set_font(run, 13 if r == 0 else 15, bold=(r == 0 or c == 0), color=WHITE if r == 0 else INK)
tbl._tbl.tblPr.set("bandRow", "0")
text(s, M, 6.45, W - 2 * M, 0.6, "온톨로지 속성 = 관계(객체) 속성 + 값(데이터) 속성.  크기는 원본 SQLite 파일 기준.", size=12, color=MUTED)
page_no(s, n)
notes(s, "다섯 DB의 규모입니다. works_cycles는 테이블 65개, 외래키 86개, 약 72만 행입니다. "
         "mondial_geo와 hockey는 복합 외래키가 각각 15개입니다. "
         "온톨로지는 테이블마다 클래스 하나, 그리고 컬럼과 외래키에 해당하는 속성으로 만들어졌습니다.")

# ================================================================ 10. 평가 설계
s = prs.slides.add_slide(BLANK); n += 1
title(s, "평가 설계", "질문 선정과 채점 방식")
# 왼쪽: 질문 선정
lx, lw = M, 5.9
box(s, lx, 1.95, lw, 4.75, name="Question selection")
text(s, lx + 0.35, 2.2, lw - 0.7, 0.5, "질문 선정", size=20, bold=True)
bullets(s, lx + 0.35, 2.8, lw - 0.7, 1.6, [
    "Spider(EMNLP 2018)의 SQL 난이도 기준으로 분류",
    "가장 어려운 extra부터 DB당 60문항 무작위 추출",
    "extra가 모자라면 hard로 채움 (synthea 10문항)",
], size=14)
# 미니 표
mini = [("난이도", "평가 문항", "전체 풀"), ("extra", "290", "383"), ("hard", "10", "327"), ("medium", "0", "651"), ("easy", "0", "123")]
mt = s.shapes.add_table(5, 3, Inches(lx + 0.35), Inches(4.45), Inches(lw - 0.7), Inches(2.0)).table
for r, row in enumerate(mini):
    mt.rows[r].height = Inches(0.4)
    for c, val in enumerate(row):
        cell = mt.cell(r, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = DARK if r == 0 else WHITE
        cell.margin_top = cell.margin_bottom = Inches(0.03)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        para = cell.text_frame.paragraphs[0]
        para.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.RIGHT
        run = para.add_run()
        run.text = val
        set_font(run, 13, bold=(r == 0), color=WHITE if r == 0 else INK)
mt._tbl.tblPr.set("bandRow", "0")
# 오른쪽: 채점
rx, rw = M + lw + 0.32, W - 2 * M - lw - 0.32
box(s, rx, 1.95, rw, 4.75, name="Grading")
text(s, rx + 0.35, 2.2, rw - 0.7, 0.5, "채점 방식", size=20, bold=True)
bullets(s, rx + 0.35, 2.8, rw - 0.7, 3.8, [
    "BIRD 정답 SQL을 원본 DB에서 실행해 정답 값을 얻음",
    "에이전트의 최종 답변에 정답 값이 모두 들어 있으면 정답",
    "숫자 표기(쉼표 · %)와 대소문자 차이는 허용",
    "정답 SQL이 실행되지 않거나 결과가 불안정한 문항은 제외",
    "세 방식의 쿼리 언어가 달라 공통 산출물인 답변으로 비교",
], size=14)
page_no(s, n)
notes(s, "질문은 Spider의 SQL 난이도 기준을 적용해 분류했고, DB마다 가장 어려운 extra 등급에서 60문항씩 뽑았습니다. 공식 평가 스크립트의 규칙을 따라 구현한 것이라 공식 분류와 몇 건 다를 수 있습니다. "
         "300문항 중 290문항이 extra입니다. 채점은 BIRD의 정답 SQL 결과값이 에이전트의 최종 답변에 모두 들어 있는지로 판정했습니다. "
         "SQL과 SPARQL은 쿼리 형태가 달라서 세 방식에 공통인 최종 답변으로 비교했습니다. BIRD 공식 지표(EX)와는 기준이 달라 리더보드 수치와 직접 비교하지 않습니다.")

# ================================================================ 11. 섹션: 결과
s = section("03", "벤치마크 결과", "정답률 · 응답 시간 · 도구 호출")
notes(s, "이제 결과입니다.")

# ================================================================ 12. 정답률
s = prs.slides.add_slide(BLANK); n += 1
title(s, "정답률", "DB별 정답률 (DB당 60문항, 전체 300문항)")
cd = CategoryChartData()
cd.categories = CATS
for i, k in enumerate(KINDS):
    cd.add_series(k, [ACC[d][i] / 60 for d in DBS] + [ACC_ALL[i] / 300])
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(M), Inches(1.85), Inches(8.9), Inches(5.0), cd)
gf.name = "Accuracy chart"
ch_ = gf.chart
style_chart(ch_, val_fmt="0%", val_max=1.0)
label_last_point(ch_, "0%")
# 오른쪽 해설
rx = M + 9.2
box(s, rx, 2.1, W - M - rx, 4.6, name="Accuracy notes")
text(s, rx + 0.3, 2.35, W - M - rx - 0.6, 4.2, [
    [("2%p", {"size": 32, "bold": True})],
    [("전체 정답률 차이 (SQL 56% · RDF 55% · SPARQL 54%)", {"size": 13, "color": MUTED})],
    "",
    [("SQL이 가장 높은 DB", {"size": 14, "bold": True})],
    [("works_cycles · synthea · movie_3", {"size": 13, "color": MUTED})],
    [("SPARQL · RDF가 SQL보다 높은 DB", {"size": 14, "bold": True})],
    [("mondial_geo · hockey", {"size": 13, "color": MUTED})],
    "",
    [("DB당 60문항 기준 95% 신뢰구간 약 ±12%p", {"size": 13, "color": MUTED})],
], size=13, space_after=4)
page_no(s, n)
notes(s, "전체 정답률은 SQL 56%, RDF 55%, SPARQL 54%입니다. 300문항 기준 95% 신뢰구간은 약 ±5.6%p입니다. "
         "works_cycles, synthea, movie_3에서는 SQL이 가장 높고, mondial_geo와 hockey에서는 SPARQL과 RDF가 SQL보다 높습니다. "
         "DB당 60문항 기준 95% 신뢰구간은 약 ±12%p입니다.")

# ================================================================ 13. 응답 시간
s = prs.slides.add_slide(BLANK); n += 1
title(s, "응답 시간", "DB별 응답 시간 중앙값 (초)")
cd = CategoryChartData()
cd.categories = CATS
for i, k in enumerate(KINDS):
    cd.add_series(k, [MED[d][i] for d in DBS] + [MED_ALL[i]])
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(M), Inches(1.85), Inches(8.9), Inches(5.0), cd)
gf.name = "Response time chart"
ch_ = gf.chart
style_chart(ch_, val_fmt="0", val_max=10)
label_last_point(ch_, "0.0")
rx = M + 9.2
box(s, rx, 2.1, W - M - rx, 4.6, name="Time notes")
text(s, rx + 0.3, 2.35, W - M - rx - 0.6, 0.4, "평균 · 최대 (초)", size=14, bold=True)
tt = s.shapes.add_table(4, 3, Inches(rx + 0.3), Inches(2.85), Inches(W - M - rx - 0.6), Inches(1.6)).table
trow = [("방식", "평균", "최대"), ("SQL", "8.5", "133.3"), ("SPARQL", "6.9", "25.5"), ("RDF", "10.6", "145.0")]
for r, row in enumerate(trow):
    tt.rows[r].height = Inches(0.4)
    for c, val in enumerate(row):
        cell = tt.cell(r, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = DARK if r == 0 else WHITE
        cell.margin_top = cell.margin_bottom = Inches(0.03)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        para = cell.text_frame.paragraphs[0]
        para.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.RIGHT
        run = para.add_run()
        run.text = val
        set_font(run, 13, bold=(r == 0 or (r == 2)), color=WHITE if r == 0 else INK)
tt._tbl.tblPr.set("bandRow", "0")
text(s, rx + 0.3, 4.75, W - M - rx - 0.6, 1.9, [
    [("100초 이상 걸린 문항", {"size": 14, "bold": True})],
    [("SQL 2문항 · SPARQL 0문항 · RDF 7문항", {"size": 13, "color": MUTED})],
], size=13, space_after=8)
page_no(s, n)
notes(s, "응답 시간은 에이전트가 질문 하나를 푸는 데 걸린 시간이며 LLM 응답과 도구 호출 시간을 모두 포함합니다. "
         "중앙값은 SQL 6.6초, SPARQL 6.0초, RDF 6.2초입니다. 평균은 SQL 8.5초, SPARQL 6.9초, RDF 10.6초이고, 최대는 SQL 133.3초, SPARQL 25.5초, RDF 145.0초입니다. "
         "100초 이상 걸린 문항은 SQL 2개(movie_3), SPARQL 0개, RDF 7개(mondial_geo 6개, synthea 1개)입니다.")

# ================================================================ 14. 도구 호출
s = prs.slides.add_slide(BLANK); n += 1
title(s, "도구 호출 수", "DB별 질문당 평균 도구 호출 수")
cd = CategoryChartData()
cd.categories = CATS
for i, k in enumerate(KINDS):
    cd.add_series(k, [CALLS[d][i] for d in DBS] + [CALLS_ALL[i]])
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(M), Inches(1.85), Inches(8.9), Inches(5.0), cd)
gf.name = "Tool calls chart"
ch_ = gf.chart
style_chart(ch_, val_fmt="0", val_max=6)
label_last_point(ch_, "0.0")
rx = M + 9.2
box(s, rx, 2.1, W - M - rx, 4.6, name="Calls notes")
text(s, rx + 0.3, 2.35, W - M - rx - 0.6, 4.2, [
    [("4.4 → 2.5회", {"size": 30, "bold": True})],
    [("질문당 도구 호출 (SQL → RDF)", {"size": 13, "color": MUTED})],
    "",
    [("SPARQL 3.8회", {"size": 13, "color": MUTED})],
    "",
    [("synthea RDF 오류 호출 23%", {"size": 14, "bold": True})],
    [("207회 중 48회 오류, 그중 46회는 변수 이름(date, desc, start)이 Oracle SQL 예약어와 같아 오류", {"size": 13, "color": MUTED})],
], size=13, space_after=4)
page_no(s, n)
notes(s, "질문 하나를 풀 때 에이전트가 도구를 호출한 횟수입니다. 평균은 SQL 4.4회, SPARQL 3.8회, RDF 2.5회입니다. "
         "synthea의 RDF 방식에서는 도구 호출 207회 중 48회(23%)가 오류였고, 그중 46회는 SPARQL 변수 이름(date, desc, start)이 Oracle SQL 예약어와 같아 난 오류였습니다.")

# ================================================================ 15. 결론
s = prs.slides.add_slide(BLANK); n += 1
bg(s, DARK)
text(s, M, 0.45, W - 2 * M, 0.8, "마무리", size=26, bold=True, color=WHITE)
concl = [
    ("정답률", ["SQL 56%", "SPARQL 54%", "RDF 55%"]),
    ("응답 시간 · 도구 호출", ["중앙값 SQL 6.6초 · SPARQL 6.0초 · RDF 6.2초", "최대 SQL 133.3초 · SPARQL 25.5초 · RDF 145.0초", "도구 호출 SQL 4.4회 · SPARQL 3.8회 · RDF 2.5회"]),
    ("평가 조건", ["BIRD 5개 DB, DB당 60문항 (총 300문항)", "Spider 기준 extra 290문항, hard 10문항", "최종 답변에 정답 값 포함 여부로 채점 (BIRD EX와 다른 기준)"]),
]
cw, gap, cy, ch = 3.85, 0.32, 1.75, 4.6
for i, (h, items) in enumerate(concl):
    x = M + i * (cw + gap)
    box(s, x, cy, cw, ch, fill=RGBColor(0x36, 0x36, 0x36), name=f"Conclusion {h}")
    text(s, x + 0.35, cy + 0.3, cw - 0.7, 0.5, h, size=20, bold=True, color=WHITE)
    tb = bullets(s, x + 0.35, cy + 1.0, cw - 0.7, 3.4, items, size=15, color=RGBColor(0xE6, 0xE6, 0xE6))
page_no(s, n, dark=True)
notes(s, "결과를 정리했습니다. 정답률은 SQL 56%, SPARQL 54%, RDF 55%입니다. 응답 시간 중앙값은 6.0~6.6초이고, 질문당 도구 호출은 SQL 4.4회, SPARQL 3.8회, RDF 2.5회입니다. "
         "평가는 BIRD 5개 DB의 300문항으로 했고, 290문항이 Spider 기준 extra 난이도입니다. 채점은 최종 답변에 정답 값이 모두 들어 있는지로 판정했으며 BIRD 공식 지표(EX)와는 기준이 다릅니다.")

def register_notes_master(prs):
    """python-pptx 는 노트 마스터를 presentation.xml 의 notesMasterIdLst 에 등록하지 않는다.
    PowerPoint 는 괜찮지만 macOS 미리보기(Quick Look)가 이 파일에서 멈추므로 직접 등록한다."""
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    pres = prs.part._element
    if pres.find(qn("p:notesMasterIdLst")) is not None:
        return
    rid = prs.part.relate_to(prs.notes_master.part, RT.NOTES_MASTER)
    lst = etree.Element(qn("p:notesMasterIdLst"))
    etree.SubElement(lst, qn("p:notesMasterId")).set(qn("r:id"), rid)
    pres.find(qn("p:sldMasterIdLst")).addnext(lst)


register_notes_master(prs)
prs.save(OUT)
print("saved", OUT, "slides", n)
