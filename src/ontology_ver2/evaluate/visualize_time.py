"""질문 하나를 푸는 데 걸린 시간(응답 시간)을 DB 별 + 전체, 조건 3개로 그린다.

입력 : output/<DB>/evaluation.jsonl 의 seconds (같은 (조건, 질문)이 여러 줄이면 마지막 줄만)
출력 : output/response_time_by_db.png

실행 (프로젝트 루트에서):
    uv run --no-project --with matplotlib src/ontology_ver2/evaluate/visualize_time.py

그래프 읽는 법
  - 막대 높이 = 중앙값(초). 오래 걸린 질문 몇 개(최대 145초)에 끌려가지 않는 대표값이다.
  - 마름모(◆) = 평균(초). 막대보다 많이 위에 있으면 오래 걸린 질문이 평균을 끌어올렸다는 뜻이다.
  - '전체' 묶음은 5개 DB 의 모든 질문을 합쳐서 계산한 값이고, 이 묶음에만 숫자를 적었다.
  - 이 시간은 채점 시간이 아니라 에이전트가 질문 하나를 푸는 데 걸린 시간이다 (도구 호출·모델 응답 포함).
  - 색은 정답률 그래프(visualize.py)와 같다: sql=파랑, sparql=주황, rdf=청록.
"""
import argparse
import json
import statistics
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

OUT = Path(__file__).resolve().parent / "output"
COLORS = {"sql": "#257de0", "sparql": "#f47230", "rdf": "#00b894"}
LABELS = {"sql": "SQL", "sparql": "SPARQL", "rdf": "RDF"}
KINDS = ["sql", "sparql", "rdf"]
MONO = {"sql": "#4a4a4a", "sparql": "#9b9b9b", "rdf": "#d9d9d9"}   # --mono: 무채색 (발표·인쇄용)
HATCH = {"sql": "", "sparql": "//", "rdf": ""}
SURFACE, INK, INK2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
DB_ORDER = ["works_cycles", "mondial_geo", "synthea", "movie_3", "hockey"]


def korean_font():
    have = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("AppleGothic", "Apple SD Gothic Neo", "Malgun Gothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans KR"):
        if name in have:
            return name
    print("한글 글꼴을 찾지 못했습니다. 글자가 깨지면 AppleGothic / NanumGothic 등을 설치하세요.")
    return "DejaVu Sans"


def load():
    """{(DB, 조건): [질문별 seconds]}"""
    data = {}
    for db in DB_ORDER:
        f = OUT / db / "evaluation.jsonl"
        if not f.exists():
            continue
        last = {}
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                last[(r["kind"], str(r["id"]))] = r
        for (kind, _), r in last.items():
            data.setdefault((db, kind), []).append(float(r.get("seconds") or 0))
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(OUT / "response_time_by_db"), help="출력 파일 이름 (확장자 없이)")
    ap.add_argument("--mono", action="store_true", help="무채색으로 그린다 (출력 이름 뒤에 _gray)")
    a = ap.parse_args()
    if a.mono:
        COLORS.update(MONO)
        if a.out.endswith(("accuracy_by_db", "response_time_by_db")):
            a.out += "_gray"

    data = load()
    dbs = [d for d in DB_ORDER if any((d, k) in data for k in KINDS)]
    groups = dbs + ["전체"]
    vals = {(g, k): (sum((data.get((d, k), []) for d in dbs), []) if g == "전체" else data.get((g, k), []))
            for g in groups for k in KINDS}

    plt.rcParams.update({"font.family": korean_font(), "axes.unicode_minus": False})
    fig, ax = plt.subplots(figsize=(11.5, 5.6), dpi=160, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)

    width, step = 0.24, 0.27
    top = 0
    for gi, g in enumerate(groups):
        for ki, k in enumerate(KINDS):
            v = vals[(g, k)]
            if not v:
                continue
            x = gi + (ki - 1) * step
            med, mean = statistics.median(v), statistics.mean(v)
            ax.bar(x, med, width=width, color=COLORS[k], edgecolor=INK if a.mono else COLORS[k], linewidth=0.8, hatch=HATCH[k] if a.mono else "", zorder=3)
            ax.scatter([x], [mean], marker="D", s=34, color=SURFACE, edgecolor=INK, linewidth=1.3, zorder=5)
            top = max(top, med, mean)
            if g == "전체":
                ax.text(x, max(med, mean) + 0.4, f"{med:.1f}s", ha="center", va="bottom", fontsize=11, color=INK, fontweight="bold")

    ax.axvline(len(dbs) - 0.5, color=GRID, linewidth=1, zorder=1)
    ax.set_xticks(range(len(groups)))
    ns = {g: max(len(vals[(g, k)]) for k in KINDS) for g in groups}
    ax.set_xticklabels([f"{g}\n(n={ns[g]})" for g in groups], fontsize=10.5, color=INK)
    ax.set_ylim(0, top * 1.18)
    ax.set_ylabel("응답 시간 중앙값 (초)", color=INK2, fontsize=10.5)
    ax.tick_params(axis="y", colors=INK2, labelsize=10)
    ax.tick_params(axis="both", length=0)
    ax.grid(axis="y", color=GRID, linewidth=1, zorder=0)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)

    handles = [plt.Rectangle((0, 0), 1, 1, facecolor=COLORS[k], edgecolor=INK if a.mono else COLORS[k], hatch=HATCH[k] if a.mono else "", linewidth=0.8) for k in KINDS]
    handles.append(plt.Line2D([], [], marker="D", linestyle="", markerfacecolor=SURFACE, markeredgecolor=INK, markersize=6))
    ax.legend(handles, [LABELS[k] for k in KINDS] + ["평균"], loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=4,
              frameon=False, fontsize=10.5, labelcolor=INK, handlelength=1.2)
    fig.tight_layout()

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out.with_suffix(".png"), facecolor=SURFACE)
    print(f"저장: {out.with_suffix('.png')}")
    print(f"{'':14}" + "".join(f"{k + ' 중앙/평균/최대':>26}" for k in KINDS))
    for g in groups:
        cells = []
        for k in KINDS:
            v = vals[(g, k)]
            cells.append(f"{statistics.median(v):.1f} / {statistics.mean(v):.1f} / {max(v):.1f}" if v else "-")
        print(f"{g:14}" + "".join(f"{c:>26}" for c in cells))


if __name__ == "__main__":
    main()
