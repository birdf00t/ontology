"""all_dbs.xlsx 의 요약 시트로 정답률 그래프를 그린다 (DB 별 + 전체, 조건 3개).

입력 : output/all_dbs.xlsx   (uv run -m ontology_ver2.evaluate.combine 으로 만든 것)
출력 : output/accuracy_by_db.png

실행 (프로젝트 루트에서, matplotlib 은 임시 환경으로 붙인다 - 프로젝트에 설치하지 않아도 된다):
    uv run --no-project --with matplotlib --with openpyxl src/ontology_ver2/evaluate/visualize.py

그래프 읽는 법
  - 막대 높이 = 정답률 (정답 수 / 채점 대상). 세로 막대의 가는 선은 95% 신뢰구간 (Wilson).
    질문이 DB당 60개뿐이라 구간이 ±12%p 정도로 넓다 - 막대 차이가 구간 안이면 차이가 있다고 말하기 어렵다.
  - '전체' 묶음은 5개 DB 를 합친 값이고, 이 묶음에만 숫자를 적었다. 나머지 숫자는 엑셀의 요약 시트에 있다.
  - 색은 조건마다 고정: sql=파랑, sparql=주황, rdf=청록 (나중에 다른 그림을 추가해도 같은 색을 쓰도록 COLORS 에 모아 두었다).
"""
import argparse
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from openpyxl import load_workbook

OUT = Path(__file__).resolve().parent / "output"

# 범주 색 1~3번 (밝은 배경에서 세 개 모두 서로 구분되도록 검증된 순서). 조건마다 고정이라 필터로 바뀌지 않는다.
COLORS = {"sql": "#257de0", "sparql": "#f47230", "rdf": "#00b894"}
LABELS = {"sql": "SQL", "sparql": "SPARQL", "rdf": "RDF"}
KINDS = ["sql", "sparql", "rdf"]
MONO = {"sql": "#4a4a4a", "sparql": "#9b9b9b", "rdf": "#d9d9d9"}   # --mono: 무채색 (발표·인쇄용)
HATCH = {"sql": "", "sparql": "//", "rdf": ""}
SURFACE, INK, INK2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
DB_ORDER = ["works_cycles", "mondial_geo", "synthea", "movie_3", "hockey"]


def korean_font():
    """설치된 한글 글꼴 하나를 고른다 (없으면 기본 글꼴 - 한글이 네모로 나올 수 있다)."""
    have = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("AppleGothic", "Apple SD Gothic Neo", "Malgun Gothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans KR"):
        if name in have:
            return name
    print("한글 글꼴을 찾지 못했습니다. 글자가 깨지면 AppleGothic / NanumGothic 등을 설치하세요.")
    return "DejaVu Sans"


def wilson(k, n, z=1.96):
    """정답 k개 / n개의 95% 신뢰구간 (낮은 값, 높은 값). 표본이 작을 때 일반 근사보다 정확하다."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def load(path):
    """요약 시트 → {(DB, 조건): (정답, 채점 대상)}"""
    ws = load_workbook(path, data_only=True)["요약"]
    head = [c.value for c in ws[1]]
    i_db, i_k, i_n, i_ok = head.index("DB"), head.index("조건"), head.index("채점 대상"), head.index("정답")
    return {(r[i_db], r[i_k]): (int(r[i_ok]), int(r[i_n])) for r in ws.iter_rows(min_row=2, values_only=True) if r[i_db]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xlsx", default=str(OUT / "all_dbs.xlsx"), help="입력 엑셀 (기본: output/all_dbs.xlsx)")
    ap.add_argument("--out", default=str(OUT / "accuracy_by_db"), help="출력 파일 이름 (확장자 없이)")
    ap.add_argument("--mono", action="store_true", help="무채색으로 그린다 (출력 이름 뒤에 _gray)")
    a = ap.parse_args()
    if a.mono:
        COLORS.update(MONO)
        if a.out.endswith(("accuracy_by_db", "response_time_by_db")):
            a.out += "_gray"

    data = load(a.xlsx)
    dbs = [d for d in DB_ORDER if any((d, k) in data for k in KINDS)]
    groups = dbs + ["전체"]
    totals = {k: tuple(map(sum, zip(*[data[(d, k)] for d in dbs if (d, k) in data]))) for k in KINDS}
    n_each = {d: max(data[(d, k)][1] for k in KINDS if (d, k) in data) for d in dbs}

    plt.rcParams.update({"font.family": korean_font(), "axes.unicode_minus": False})
    fig, ax = plt.subplots(figsize=(11.5, 5.6), dpi=160, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)

    width, step = 0.24, 0.27                 # 막대 폭 < 간격 → 이웃 막대 사이에 배경색 틈이 생긴다
    for gi, g in enumerate(groups):
        for ki, k in enumerate(KINDS):
            ok, n = totals[k] if g == "전체" else data.get((g, k), (0, 0))
            if not n:
                continue
            x = gi + (ki - 1) * step
            p = ok / n
            lo, hi = wilson(ok, n)
            ax.bar(x, p * 100, width=width, color=COLORS[k], edgecolor=INK if a.mono else COLORS[k], linewidth=0.8, hatch=HATCH[k] if a.mono else "", zorder=3)
            ax.vlines(x, lo * 100, hi * 100, color=INK2, linewidth=1.2, zorder=4)
            if g == "전체":                   # 숫자는 전체 묶음에만 (모든 막대에 적으면 읽기 어렵다)
                ax.text(x, hi * 100 + 1.5, f"{p:.0%}", ha="center", va="bottom", fontsize=11, color=INK, fontweight="bold")

    ax.axvline(len(dbs) - 0.5, color=GRID, linewidth=1, zorder=1)      # '전체' 묶음을 구분하는 얇은 선
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels([f"{d}\n(n={n_each[d]})" for d in dbs] + [f"전체\n(n={max(t[1] for t in totals.values())})"], fontsize=10.5, color=INK)
    ax.set_ylim(0, 100)
    ax.set_yticks(range(0, 101, 20))
    ax.set_yticklabels([f"{v}%" for v in range(0, 101, 20)], color=INK2, fontsize=10)
    ax.set_ylabel("정답률", color=INK2, fontsize=10.5)
    ax.grid(axis="y", color=GRID, linewidth=1, zorder=0)
    ax.tick_params(axis="both", length=0)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)

    handles = [plt.Rectangle((0, 0), 1, 1, facecolor=COLORS[k], edgecolor=INK if a.mono else COLORS[k], hatch=HATCH[k] if a.mono else "", linewidth=0.8) for k in KINDS]
    ax.legend(handles, [LABELS[k] for k in KINDS], loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3,
              frameon=False, fontsize=10.5, labelcolor=INK, handlelength=1.2)
    fig.tight_layout()

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out.with_suffix(".png"), facecolor=SURFACE)
    print(f"저장: {out.with_suffix('.png')}")
    print(f"{'':14}" + "".join(f"{k:>16}" for k in KINDS))
    for g in groups:
        cells = []
        for k in KINDS:
            ok, n = totals[k] if g == "전체" else data.get((g, k), (0, 0))
            cells.append(f"{ok}/{n} {ok / n:.0%}" if n else "-")
        print(f"{g:14}" + "".join(f"{c:>16}" for c in cells))


if __name__ == "__main__":
    main()
