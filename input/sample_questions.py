"""질문을 Spider 난이도(easy/medium/hard/extra)로 분류해서 DB당 N개를 무작위로 뽑는다.

뽑는 규칙: extra 에서 N개를 무작위로 뽑고, extra 가 N개보다 적으면 모자란 만큼을 hard 에서 무작위로 채운다
(hard 도 모자라면 medium, easy 순서로 채운다). seed 가 고정이라 다시 돌려도 같은 질문이 뽑힌다.

난이도 분류는 Spider(taoyds/spider evaluation.py)의 규칙을 sqlglot 으로 근사한 것이다 (공식 파서와 몇 건 다를 수 있음).
  component1 : WHERE/GROUP BY/ORDER BY/LIMIT 각각 +1, JOIN 수, OR 수, LIKE 수
  component2 : WHERE/HAVING/ON 안의 서브쿼리 수 + UNION/INTERSECT/EXCEPT 수
  others     : 집계 2개 이상 / SELECT 컬럼 2개 이상 / WHERE 조건 2개 이상 / GROUP BY 컬럼 2개 이상 (각각 +1)

입력  : input/data/<DB>/questions.json   (filter_by_db.py 가 만든 것)
출력  : input/data/<DB>/questions_sample.json   (원래 질문 형식 + "qid"(questions.json 안에서의 순번) + "hardness")

실행 (프로젝트 루트에서, sqlglot 은 임시 환경으로 붙인다 - 프로젝트에 설치하지 않아도 된다):
    uv run --no-project --with sqlglot input/sample_questions.py
    uv run --no-project --with sqlglot input/sample_questions.py --n 60 --seed 42 --dbs hockey synthea
"""
import argparse
import collections
import json
import random
from pathlib import Path

import sqlglot
from sqlglot import exp

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DBS = ["works_cycles", "mondial_geo", "synthea", "movie_3", "hockey"]
LEVELS = ["easy", "medium", "hard", "extra"]

AGG = (exp.Count, exp.Sum, exp.Avg, exp.Max, exp.Min)
SETOPS = (exp.Union, exp.Intersect, exp.Except)


def _stop(n):
    return isinstance(n, (exp.Subquery, exp.Select))     # 서브쿼리 안쪽은 따로 세지 않는다


def inner(e):
    """e 아래의 노드들 (서브쿼리 안으로는 내려가지 않고, 서브쿼리 노드 자체는 포함)."""
    return [] if e is None else list(e.walk(prune=_stop))


def conds(sel):
    out = []
    for key in ("where", "having"):
        out += inner(sel.args.get(key))
    for j in sel.args.get("joins") or []:
        out += inner(j.args.get("on"))
    return out


def hardness(sql):
    tree = sqlglot.parse_one(sql, read="sqlite")
    comp2 = 0
    main = tree
    if isinstance(main, SETOPS):
        comp2 += len(list(main.find_all(*SETOPS)))
        while isinstance(main, SETOPS):
            main = main.this
    if isinstance(main, exp.Subquery):
        main = main.this
    cs = conds(main)
    comp2 += sum(isinstance(n, (exp.Subquery, exp.Select)) for n in cs)   # 조건 안의 서브쿼리

    c1 = 0
    c1 += bool(main.args.get("where"))
    c1 += bool(main.args.get("group"))
    c1 += bool(main.args.get("order"))
    c1 += bool(main.args.get("limit"))
    c1 += len(main.args.get("joins") or [])
    c1 += sum(isinstance(n, exp.Or) for n in cs)
    c1 += sum(isinstance(n, exp.Like) for n in cs)

    o = 0
    n_agg = 0
    for part in list(main.expressions) + [main.args.get(k) for k in ("where", "group", "having", "order")]:
        n_agg += sum(isinstance(n, AGG) for n in inner(part))
    o += n_agg > 1
    o += len(main.expressions) > 1
    o += any(isinstance(n, (exp.And, exp.Or)) for n in inner(main.args.get("where")))
    g = main.args.get("group")
    o += bool(g) and len(g.expressions) > 1

    if c1 <= 1 and o == 0 and comp2 == 0:
        return "easy"
    if (o <= 2 and c1 <= 1 and comp2 == 0) or (c1 <= 2 and o < 2 and comp2 == 0):
        return "medium"
    if (o > 2 and c1 <= 2 and comp2 == 0) or (2 < c1 <= 3 and o <= 2 and comp2 == 0) \
            or (c1 <= 1 and o == 0 and comp2 <= 1):
        return "hard"
    return "extra"


def pick(items, n, rng):
    """extra 에서 n개, 모자라면 hard → medium → easy 순서로 채운다."""
    by = collections.defaultdict(list)
    for it in items:
        by[it["hardness"]].append(it)
    chosen = []
    for lv in ("extra", "hard", "medium", "easy"):
        need = n - len(chosen)
        if need <= 0:
            break
        pool = by[lv]
        chosen += rng.sample(pool, min(need, len(pool)))
    return sorted(chosen, key=lambda x: x["qid"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=60, help="DB당 뽑을 질문 수 (기본 60)")
    ap.add_argument("--seed", type=int, default=42, help="무작위 seed (기본 42)")
    ap.add_argument("--dbs", nargs="+", default=DBS, help="대상 DB (기본: 5개 전부)")
    a = ap.parse_args()

    print(f"{'DB':14}{'전체':>6}" + "".join(f"{lv:>8}" for lv in LEVELS) + f"{'→ 뽑음':>9}  구성")
    for db in a.dbs:
        src = DATA / db / "questions.json"
        if not src.exists():
            print(f"{db}: {src} 없음 (uv run input/filter_by_db.py {db})")
            continue
        items = []
        for i, q in enumerate(json.loads(src.read_text(encoding="utf-8"))):
            items.append({**q, "qid": i, "hardness": hardness(q["SQL"])})
        total = collections.Counter(it["hardness"] for it in items)
        chosen = pick(items, a.n, random.Random(f"{a.seed}-{db}"))
        got = collections.Counter(it["hardness"] for it in chosen)
        dst = DATA / db / "questions_sample.json"
        dst.write_text(json.dumps(chosen, ensure_ascii=False, indent=2), encoding="utf-8")
        mix = " ".join(f"{lv}={got[lv]}" for lv in LEVELS if got[lv])
        print(f"{db:14}{len(items):>6}" + "".join(f"{total[lv]:>8}" for lv in LEVELS) + f"{len(chosen):>9}  {mix}")
    print("저장: input/data/<DB>/questions_sample.json")


if __name__ == "__main__":
    main()
