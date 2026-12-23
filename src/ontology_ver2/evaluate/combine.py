"""DB 별 채점 결과(output/<DB>/evaluation.jsonl)를 한 엑셀(output/all_dbs.xlsx)로 합친다.

실행: uv run -m ontology_ver2.evaluate.combine   (채점은 DB 마다 --eval-only 로 먼저 해 둔다)
시트: 요약(DB × 조건) / 합계(조건별, 모든 DB) / 도구 호출 분류(DB × 조건 × 용도) / 결과(질문 한 줄씩, 전부)"""
import json
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

OUT = Path(__file__).resolve().parent / "output"
LOG = Path(__file__).resolve().parents[3] / "log" / "evaluate"
DB_ORDER = ["works_cycles", "mondial_geo", "synthea", "movie_3", "hockey"]
ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
KIND_ORDER = {"sql": 0, "sparql": 1, "rdf": 2}


def load():
    rows = []
    for db in DB_ORDER:
        f = OUT / db / "evaluation.jsonl"
        if not f.exists():
            print(f"건너뜀 (채점 결과 없음): {db}")
            continue
        last = {}
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                last[(r["condition"], str(r["id"]))] = r      # 같은 질문은 마지막 채점만
        rows += list(last.values())
    return rows


ERROR_NOTE_MIN = 0.10      # 오류가 전체 호출의 이 비율 이상인 줄에만 비고를 단다


def error_note(recs, err, tot):
    """오류가 많은 줄만: 가장 흔한 오류 원인과 횟수. 그 밖에는 빈 칸."""
    if not tot or err / tot < ERROR_NOTE_MIN:
        return ""
    causes = {}
    for r in recs:
        for st in r.get("steps") or []:
            res = str(st.get("result", ""))
            if res.startswith("ERROR"):
                msg = re.sub(r"\d+", "N", res.splitlines()[0])
                m = re.search(r"reserved word used as variable name: '(\w+)'", msg)
                key = "SQL 예약어를 SPARQL 변수 이름으로 써서 Oracle 오류 (SEM_MATCH 제약)" if m else msg[:70]
                causes.setdefault(key, [0, set()])
                causes[key][0] += 1
                if m:
                    causes[key][1].add("?" + m.group(1).lower())
    key, (n, names) = max(causes.items(), key=lambda x: x[1][0])
    extra = f" - 변수 {', '.join(sorted(names))}" if names else ""
    return f"오류 {err}회 중 {n}회: {key}{extra}"


def call_rows(dbs, conds):
    """DB × 조건마다 한 줄: 총 호출(질문당), 오류 호출(비율), 오류 난 질문 수. 오류가 많은 줄에만 비고(가장 흔한 원인)."""
    out = []
    for db in dbs:
        for k in conds:
            f = LOG / db / f"{k}_claude-haiku-5-5_evidence.jsonl"
            if not f.exists():
                continue
            recs = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
            steps = [(r["id"], st) for r in recs for st in r.get("steps") or []]
            tot = len(steps)
            bad = [i for i, st in steps if str(st.get("result", "")).startswith("ERROR")]
            out.append([db, k, f"{tot}회 ({tot / len(recs):.1f})", f"{len(bad)}회 ({len(bad) / tot:.0%})",
                        f"{len(set(bad))}/{len(recs)}개", error_note(recs, len(bad), tot)])
    return out


def stats(v):
    gr = [r for r in v if not str(r["ex"]).startswith("gold_")]
    ok = sum(r.get("ans") == "correct" for r in gr)   # 최종 기준: 답변 글 (정답이 빈 결과면 evaluate 가 받은 데이터 판정을 ans 에 넣어 둔다)
    secs = sum(float(r.get("seconds") or 0) for r in v)
    return {"질문 수": len(v), "채점 대상": len(gr), "정답": ok, "정답률": round(ok / len(gr), 4) if gr else None,
            "평균 실행 시간(초)": round(secs / len(v), 1), "평균 도구 호출": round(sum(r["steps"] for r in v) / len(v), 1)}


def sheet(wb, title, header, data):
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
    for row in data:
        ws.append([ILLEGAL.sub("", v) if isinstance(v, str) else v for v in row])
    ws.freeze_panes = "A2"
    for i, h in enumerate(header, 1):
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, len(str(h)) * 2 + 2))
    return ws


def main():
    rows = load()
    if not rows:
        print("합칠 채점 결과가 없습니다.")
        return
    dbs = [d for d in DB_ORDER if any(r["db"] == d for r in rows)]
    conds = sorted({r["kind"] for r in rows}, key=lambda k: KIND_ORDER.get(k, 9))
    cols = list(stats(rows[:1]).keys())
    wb = Workbook()
    wb.remove(wb.active)
    per = [[d, k, *stats(v).values()] for d in dbs for k in conds
           if (v := [r for r in rows if r["db"] == d and r["kind"] == k])]
    sheet(wb, "요약", ["DB", "조건", *cols], per)
    tot = [[k, len({r["db"] for r in v}), *stats(v).values()] for k in conds
           if (v := [r for r in rows if r["kind"] == k])]
    sheet(wb, "합계", ["조건", "DB 수", *cols], tot)
    sheet(wb, "도구 호출·오류", ["DB", "조건", "총 호출 (질문당)", "오류 호출", "오류가 난 질문", "비고 (오류 10% 이상만)"], call_rows(dbs, conds))
    keys = ["db", "condition", "kind", "id", "difficulty", "question", "gold_sql", "final_sql", "final_sparql", "gold_result",
            "agent_result", "sparql_result", "answer", "ans", "ans_note", "ex", "ex_note", "gold_rows", "pred_rows", "steps", "seconds", "error"]
    rows.sort(key=lambda r: (DB_ORDER.index(r["db"]) if r["db"] in DB_ORDER else 9, KIND_ORDER.get(r["kind"], 9)))
    sheet(wb, "결과", keys, [[r.get(k) for k in keys] for r in rows])
    path = OUT / "all_dbs.xlsx"
    wb.save(path)
    print(f"저장: {path}  (DB {len(dbs)}개: {', '.join(dbs)})")
    for r in per:
        print(f"  {r[0]:13}{r[1]:8}{r[4]:>3}/{r[3]:<3} {r[5]:.0%}")


if __name__ == "__main__":
    main()
