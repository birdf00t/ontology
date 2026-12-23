"""

만 보면 오래 걸린 질문 몇 개에 끌려가므로, 그 영향을 알 수 있게 중앙값과 최대를 같이 넣었습니다.

결과 시트(질문별)에는 seconds 열의 제목을 실행 시간(초)로 바꿨습니다. steps는 도구 호출 수, sparql_calls는 SPARQL 호출 수입니다. 열 위치는 그대로입니다.

이 시간은 채점 시간이 아니라 에이전트가 질문 하나를 푸는

정답(final) 판정은 에이전트의 답변 글로 한다.
  답변 글에 정답 SQL 결과의 값이 모두 들어 있으면 정답, 일부만 있거나 없으면 오답 (ans)
    - 정답의 각 행에 대해, 그 행의 값이 전부 답변 글에 들어 있어야 한다 (숫자는 쉼표·% 표기 허용, 글자는 대소문자 구분 없음)
    - 정답이 빈 결과인 질문은 글로 확인할 수 없어서, 에이전트가 받은 데이터도 비어 있으면 정답 (ex 판정을 그대로 사용)
    - 참고로 에이전트가 쿼리로 실제로 받은 데이터 기준 판정(ex)도 함께 기록한다 (최종 점수에는 쓰지 않음)
  정답 SQL 이 불안정·실행 불가(gold_unstable / gold_error)이면 점수에서 뺀다. 정답이 빈 결과인 질문은 에이전트 결과도 비어 있으면 정답이다.

정답 결과는 train.json 의 정답 SQL(SQLite 문법)을 **SQLite 원본**에서 그대로 실행해 얻는다.
  input/data/train_databases/<DB>/<DB>.sqlite  (Oracle 로 옮긴 데이터와 같은 원본이라 문법 변환이 필요 없다)
  input/data/gold_<DB>.json 이 있으면 질문별로 정답을 고치거나 뺄 수 있다:
      {"<id>": {"status": "ok" | "unstable" | "unresolved", "sql": "<고친 SQLite SQL>", "note": "이유"}}

에이전트 기록 (log/evaluate/<DB>/<조건>.jsonl, 한 줄 = 한 질문):
  필수: id, question, gold_sql
  선택: final_sql (Oracle SQL), final_sparql (SPARQL), answer, evidence, db_id, kind, run_id, model, steps, seconds, error
  SQL 에이전트(B)와 SPARQL 에이전트(C)를 각각 다른 파일(= 다른 조건)로 두면 요약에서 나란히 비교된다.

- 사람이 직접 판단할 수 있게 질문, 정답 결과, 에이전트의 자연어 답변, 에이전트 쿼리의 실행 결과를 나란히 보여 준다.
- 채점 결과는 evaluate/output/<DB>/evaluation.jsonl 에 한 줄씩 **이어 붙인다**. 이미 채점한 (조건, id, run_id) 는 다시 채점하지 않는다.
- evaluate/output/<DB>/evaluation.xlsx 는 jsonl 에서 매번 새로 만든다. 시트: 요약(조건별 정답률), 난이도별(난이도 파일이 있을 때), 결과(질문별 전체).

실행 (프로젝트 루트에서). DB 는 --db 로 주거나 .env 의 DB_NAME, Oracle 계정은 --user/--password 로 주거나 .env:
    uv run python -m ontology_ver2.evaluate.evaluate --db hockey --user HOCKEY --password hockey          새로 생긴 결과 줄만 채점하고, 방금 채점한 것을 나란히 출력
    uv run python -m ontology_ver2.evaluate.evaluate --db hockey --user HOCKEY --password hockey show     지금까지 채점한 전체를 나란히 출력하고 엑셀도 다시 만든다 (채점은 안 함)

"""
import json
import re
import sqlite3
import sys
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote


from ontology_ver2.connector.utils import apply_cli_env  # noqa: E402

sys.argv[1:] = apply_cli_env()   # --db / --user / --password 를 환경변수로 (connector.db 가 import 할 때 DB_NAME 을 읽으므로 그보다 먼저)

from ontology_ver2.connector.db import DB_NAME  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]       # 프로젝트 루트 (pyproject.toml 이 있는 곳)
DATA = ROOT / "input" / "data"
LOG_DIR = ROOT / "log" / "evaluate" / DB_NAME      # 에이전트 기록: log/evaluate/<DB>/<조건>.jsonl
OUT_DIR = Path(__file__).resolve().parent / "output" / DB_NAME   # 채점 결과는 evaluate/output/<DB>/ 에 저장한다 (log/ 는 에이전트 원본만)
EVAL_JSONL = OUT_DIR / "evaluation.jsonl"
EVAL_XLSX = OUT_DIR / "evaluation.xlsx"
GOLD_DB = DATA / "train_databases" / DB_NAME / f"{DB_NAME}.sqlite"   # 정답 SQL 을 실행할 SQLite 원본
GOLD_FIX = DATA / f"gold_{DB_NAME}.json"           # 선택: 질문별 정답 수정·제외
DIFFICULTY = DATA / "difficulty.json"              # 선택: 질문 난이도 (Spider hardness)
SHOW_ROWS = 30                        # 저장·표시할 결과 행 수 (정답 결과, 에이전트 결과 각각)
TIMEOUT_SEC = 120                     # 쿼리 하나의 최대 실행 시간 (정답·SQL·SPARQL 모두)

FIELDS = ["evaluated_at", "db", "condition", "kind", "id", "run_id", "model",
          "difficulty", "sp_c1", "sp_c2", "sp_co", "question", "evidence", "gold_sql", "gold_sql_used", "gold_result",
          "final_sql", "agent_result", "final_sparql", "sparql_result", "answer",
          "final", "final_basis", "query_lang", "ex", "ex_note", "ans", "ans_note",
          "gold_rows", "pred_rows", "steps", "sparql_calls", "seconds", "error"]

DATETIME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(\.\d+)?")


def cell(v):
    """값을 비교하기 좋은 형태로: 숫자는 소수 6자리까지, 날짜·시각은 'YYYY-MM-DD HH:MM:SS', 빈 글자는 NULL, 나머지는 문자열.

    - Oracle 은 빈 문자열을 NULL 로 저장하므로 '' 와 NULL 을 같은 값으로 본다.
    - 날짜는 SQLite·Oracle 이 '2008-04-30 00:00:00.0', RDF 가 '2008-04-30T00:00:00.0' 이라 모양을 맞춘다."""
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        return round(float(v), 6)
    if isinstance(v, datetime):
        v = v.isoformat(sep=" ")
    elif isinstance(v, date):
        v = v.isoformat()
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    m = DATETIME_RE.fullmatch(s)
    if m:
        frac = (m.group(3) or "").rstrip("0").rstrip(".")
        return f"{m.group(1)} {m.group(2)}{frac}"
    return s


# ---------------------------------------------------------------- 실행 (각각 (행 목록, 컬럼 이름들, 오류) 를 돌려준다)

def run_gold(sql):
    """정답 SQL 을 SQLite 원본에서 실행한다 (읽기 전용, 행 수 제한 없음)."""
    if not sql:
        return None, [], "no_sql"
    if not GOLD_DB.exists():
        return None, [], f"SQLite 원본이 없습니다: {GOLD_DB}"
    try:
        con = sqlite3.connect(f"file:{GOLD_DB}?mode=ro", uri=True)
        try:
            deadline = time.monotonic() + TIMEOUT_SEC
            con.set_progress_handler(lambda: time.monotonic() > deadline, 10000)   # True 를 돌려주면 실행이 중단된다
            cur = con.execute(sql)
            if cur.description is None:
                return None, [], "no result set"
            return cur.fetchall(), [d[0] for d in cur.description], None
        finally:
            con.close()
    except Exception as e:
        return None, [], str(e).splitlines()[0]


NUM_TOKEN = re.compile(r"-?(0|[1-9]\d*)(\.\d+)?")


def parse_cell(t):
    """에이전트가 받은 결과 글의 값 하나를 값으로: 'None' → NULL, 숫자 모양 → 숫자, 나머지는 cell() 로 정리한 글자. ('0123' 처럼 앞자리가 0인 값은 글자로 둔다)"""
    t = t.strip()
    if t in ("None", ""):
        return None
    if NUM_TOKEN.fullmatch(t):
        return float(t)
    return cell(t)


def parse_result(text):
    """에이전트가 도구(sql_query / sparql_query)에서 실제로 받은 결과 글 → (행 목록, 컬럼 이름들, 오류). 쿼리를 다시 실행하지 않는다.

    글 형식: 첫 줄은 컬럼 이름, 그 아래 줄마다 한 행, 값은 탭으로 구분 ('(no results)' 는 빈 결과, 'ERROR: ...' 는 쿼리 오류)."""
    if text is None:
        return None, [], "no_sql"
    if text.startswith("ERROR"):
        return None, [], text.splitlines()[0][:100]
    lines = [ln for ln in text.splitlines() if ln != ""]
    if not lines or lines[0].strip() == "(no results)":
        return [], [], None
    return [tuple(parse_cell(v) for v in ln.split("\t")) for ln in lines[1:]], lines[0].split("\t"), None


def parse_all(rec):
    """에이전트가 데이터 도구(sql_query / sparql_query)에서 받은 모든 결과를 하나로 합친다 (마지막 쿼리만이 아님).
    행은 합치되 행 짝은 각 결과 안에서만 맞춘다. 오류·빈 결과는 건너뛴다. 데이터를 받은 적이 없으면 마지막 결과(오류/없음)를 그대로 쓴다."""
    rows, cols = [], []
    for st in rec.get("steps") or []:
        if isinstance(st, dict) and st.get("tool") in ("sql_query", "sparql_query"):
            r, c, e = parse_result(st.get("result"))
            if not e and r:
                rows += r
                cols = cols or c
    return (rows, cols, None) if rows else parse_result(rec.get("final_result"))


# ---------------------------------------------------------------- 채점

def as_set(rows):
    return {tuple(cell(v) for v in r) for r in rows}


def result_text(res, limit=SHOW_ROWS):
    """(행, 컬럼, 오류) → 사람이 읽는 텍스트."""
    rows, cols, err = res
    if err in ("no_sql", "no_sparql"):
        return ""
    if err:
        return f"(오류: {err[:120]})"
    head = "\t".join(cols) + "\n" + "\n".join("\t".join(str(v) for v in r) for r in rows[:limit])
    more = f"\n... (총 {len(rows)}행 중 {limit}행만 표시)" if len(rows) > limit else f"\n(총 {len(rows)}행)"
    return head + more


def close(a, b):
    """숫자는 반올림 차이(0.01 또는 0.5%) 안이면 같은 값으로 본다."""
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    return abs(a - b) <= max(0.01, 0.005 * max(abs(a), abs(b)))


def as_number(v):
    """숫자(또는 숫자 모양 글자 '2006') → float, 아니면 None. ('0123' 처럼 앞자리가 0인 값은 글자로 본다)"""
    if isinstance(v, float):
        return v
    if isinstance(v, str) and NUM_TOKEN.fullmatch(v):
        return float(v)
    return None


def same(gv, pv):
    """값 하나가 같은가: 숫자끼리는 정수면 정확히, 소수면 반올림 차이 허용. 글자는 대소문자를 구분하지 않는다. NULL 은 NULL 끼리."""
    gn, pn = as_number(gv), as_number(pv)
    if gn is not None and pn is not None:
        return gn == pn if gn.is_integer() else close(gn, pn)
    if isinstance(gv, str) and isinstance(pv, str):
        return gv.lower() == pv.lower()
    return gv == pv


def row_has(pred_row, gold_row):
    """정답 행의 값이 하나도 빠짐없이 예측 행 안에 있는가 (컬럼 순서·추가 컬럼은 상관없음, 숫자는 반올림 차이 허용)."""
    rest = list(pred_row)
    for gv in gold_row:
        for i, pv in enumerate(rest):
            if same(gv, pv):
                del rest[i]
                break
        else:
            return False
    return True


def ex_grade(gold, pred, what="SQL"):
    """(ex 판정, 메모). 에이전트가 이 종류의 쿼리를 내지 않았으면 '-'."""
    g_rows, g_cols, g_err = gold
    p_rows, p_cols, p_err = pred
    if g_err:
        return "gold_error", g_err[:80]
    if p_err in ("no_sql", "no_sparql"):
        return "-", f"{what} 없음"
    if p_err:
        return "wrong", f"에이전트 {what} 오류: {p_err[:60]}"
    g, p = as_set(g_rows), as_set(p_rows)
    if g == p:
        return "correct", ""
    # 정답 값이 결과 안에 모두 있으면 정답, 일부만 있거나 없으면 오답. 온톨로지/RDF 는 관련 컬럼·행을 더 가져오기 쉬우므로 추가 컬럼·행은 감점하지 않는다.
    if not g:                                   # 정답이 빈 결과면, 에이전트 결과도 비어 있어야 정답 (g == p 에서 이미 처리됨)
        return "wrong", "정답은 빈 결과인데 값을 가져옴"
    hit = sum(any(row_has(pr, gr) for pr in p) for gr in g)
    if hit == len(g):
        return "correct", "정답 값이 결과에 모두 있음"
    return "wrong", f"정답 행 {hit}/{len(g)}개만 결과에 있음" if hit else "정답 값이 결과에 없음"


NUM_RE = re.compile(r"(?<![\w.-])-?\d[\d,]*(?:\.\d+)?")


def answer_numbers(text):
    """답변 글에 나온 숫자들 (8,212 → 8212). 날짜(2015-08-19)의 조각은 숫자로 세지 않는다."""
    out = []
    for m in NUM_RE.finditer(text):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def norm_text(t):
    return " ".join(str(t).lower().replace("*", " ").split())


def cell_in_answer(v, text, nums):
    """정답 값 하나가 답변 글에 들어 있는가."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return True                                           # 빈 값은 따지지 않는다
    num = None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        num = float(v)
    elif re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", str(v).replace(",", "").strip()):   # 숫자 모양 글자 ('2006'); 앞자리가 0인 값('0123')은 글자로 본다
        num = float(str(v).replace(",", ""))
    if num is None:                                           # 글자: 단어 경계로 찾는다 (짧은 값 'D' 가 'and' 안에서 우연히 맞는 것을 막는다)
        return re.search(r"(?<!\w)" + re.escape(norm_text(v)) + r"(?!\w)", text) is not None
    if num.is_integer():
        return any(x == num for x in nums)
    return any(close(x, num) or (abs(num) <= 1 and close(x, num * 100)) for x in nums)   # 0.123 ↔ 12.3%


def answer_grade(gold, answer):
    """(ans 판정, 메모). 정답 결과의 행이 답변 글에 얼마나 들어 있는가.

    correct : 정답 행이 모두 들어 있다 (행마다 그 행의 값이 전부 답변에 있음)
    partial : 정답 행의 절반 이상
    wrong   : 그 밖 (답변 없음 포함)
    gold_empty : 정답이 빈 결과라 글로는 확인할 수 없어 점수에서 뺀다"""
    g_rows, g_cols, g_err = gold
    if g_err:
        return "gold_error", g_err[:80]
    G = sorted(as_set(g_rows), key=str)
    if not G:
        return "gold_empty", "정답이 빈 결과"
    if not (answer or "").strip():
        return "wrong", "답변 없음"
    text, nums = norm_text(answer), answer_numbers(answer)
    hit = sum(all(cell_in_answer(v, text, nums) for v in row) for row in G)
    note = f"정답 행 {hit}/{len(G)}개가 답변에 있음"
    if hit == len(G):
        weak = len(G) == 1 and len(G[0]) == 1 and isinstance(G[0][0], float) and abs(G[0][0]) <= 10 and float(G[0][0]).is_integer()
        return "correct", "정답이 작은 숫자라 우연히 일치했을 수 있음" if weak else note
    return ("partial" if 2 * hit >= len(G) else "wrong"), note


def excluded(r):
    return str(r["ex"]).startswith("gold_")


def final_grade(r):
    """(final 판정, 근거). 에이전트의 답변 글에 정답 값이 모두 들어 있으면 정답, 일부만 있거나 없으면 오답.
    정답이 빈 결과인 질문은 글로 확인할 수 없어서 받은 데이터 기준(ex) 판정을 그대로 쓴다 (grade 에서 ans 에 이미 반영)."""
    if excluded(r):
        return r["ex"], ""
    if r.get("ans") == "correct":
        return "correct", r.get("ans_note") or "답변 글에 정답 값이 모두 있음"
    return "wrong", r.get("ans_note") or "답변 글에 정답 값이 없음"


def load_gold_fix():
    return json.loads(GOLD_FIX.read_text(encoding="utf-8")) if GOLD_FIX.exists() else {}


def gold_for(rec, fix):
    """(채점에 쓸 정답 SQL, 채점에서 뺄 때의 판정, 이유). gold_<DB>.json 에 고친 정답이 있으면 그것을 쓴다."""
    g = fix.get(str(rec["id"]))
    if g is None:
        return rec.get("gold_sql"), None, None
    if g["status"] == "ok":
        return g.get("sql") or rec.get("gold_sql"), None, None
    return None, ("gold_unstable" if g["status"] == "unstable" else "gold_error"), g.get("note", "")


# ---------------------------------------------------------------- 파일·출력

def read_jsonl(path):
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def row_key(r):
    return (r["condition"], str(r["id"]), r.get("run_id"))


def attach_difficulty(rows):
    """질문 난이도를 각 행에 붙인다. 파일이 없으면 그대로 둔다.

    difficulty : Spider hardness (easy / medium / hard / extra),  sp_c1 / sp_c2 / sp_co : 그 계산에 쓴 세 개수"""
    if not DIFFICULTY.exists():
        return rows
    d = json.loads(DIFFICULTY.read_text(encoding="utf-8"))
    for r in rows:
        info = d.get(str(r["id"]), {})
        r["difficulty"] = info.get("difficulty", "-")
        r["sp_c1"], r["sp_c2"], r["sp_co"] = info.get("c1", ""), info.get("c2", ""), info.get("co", "")
    return rows


def latest(rows):
    """같은 (조건, 질문)이 여러 줄이면 가장 나중 줄만 남긴다 (실패해서 다시 돌린 질문의 이전 줄을 빼기 위해). 최종 판정(final)도 붙인다."""
    out = {}
    for r in rows:
        out[(r["condition"], str(r["id"]))] = r
    for r in out.values():
        if "ex" in r:
            r["final"], r["final_basis"] = final_grade(r)
    return list(out.values())


def id_order(qid):
    """'works_cycles-12' · '12' · 12 를 숫자 순서로 정렬한다 (숫자가 없으면 글자 순서)."""
    m = re.search(r"(\d+)$", str(qid))
    return (0, int(m.group(1)), str(qid)) if m else (1, 0, str(qid))


def indent(text, n=12):
    return "\n".join("   " + l for l in (text or "").splitlines()[:n])


def show(rows):
    """질문별로 정답과 각 조건의 결과를 나란히 출력한다 (사람이 직접 판단하는 용도)."""
    ids = sorted({str(r["id"]) for r in rows}, key=id_order)
    for qid in ids:
        rs = sorted((r for r in rows if str(r["id"]) == qid), key=lambda r: r["condition"])
        print("\n" + "=" * 78)
        print(f"{qid} | {rs[0]['question']}")
        print(f"힌트: {rs[0].get('evidence') or '-'}")
        print(f"\n[정답 SQL] {rs[0]['gold_sql']}")
        print("[정답 결과]\n" + indent(rs[0].get("gold_result"), SHOW_ROWS))
        for r in rs:
            tag = {"correct": "정답", "wrong": "오답", "gold_error": "채점 불가(정답 SQL 오류)",
                   "gold_unstable": "채점 불가(정답이 불안정)"}.get(r.get("final"), r.get("final", "-"))
            print(f"\n--- {r['condition']} | {r.get('model')} | 도구 {r['steps']}번(SPARQL {r.get('sparql_calls', 0)}번) | {r['seconds']}초 | 판정: {tag}"
                  + (f" ({r['final_basis']})" if r.get("final_basis") else "")
                  + f" | 쿼리({r.get('query_lang', '-')}) 결과: {r['ex']}")
            print("[에이전트 답변]\n" + indent(r.get("answer") or "(없음)"))
            if r.get("final_sql"):
                print("[에이전트 SQL] " + " ".join(r["final_sql"].split()))
                print("[SQL 실행 결과]\n" + indent(r.get("agent_result")))
            if r.get("final_sparql"):
                print("[에이전트 SPARQL] " + " ".join(r["final_sparql"].split()))
                print("[SPARQL 실행 결과]\n" + indent(r.get("sparql_result")))


def graded(rows):
    """점수에 쓰는 행: 정답 SQL 문제(gold_error / gold_unstable)는 뺀다."""
    return [r for r in rows if not excluded(r)]


def summary(rows):
    print("\n요약 (정답 SQL 이 불안정하거나 오류인 질문은 점수에서 제외)")
    print("  정답   : 에이전트의 답변 글에 정답 값이 모두 들어 있다 (일부만 있거나 없으면 오답. 정답이 빈 결과면 받은 데이터도 비어 있어야 정답)")
    print(f"{'조건':30}{'질문':>5}{'채점':>5}{'정답':>6}{'정답률':>7}{'평균초':>7}{'도구호출':>8}")
    for cond in sorted({r["condition"] for r in rows}):
        v = [r for r in rows if r["condition"] == cond]
        gr = graded(v)
        ok = [r for r in gr if r.get("final") == "correct"]
        pct = f"{100 * len(ok) / len(gr):.0f}%" if gr else "-"
        print(f"{cond:30}{len(v):>5}{len(gr):>5}{len(ok):>6}{pct:>7}"
              f"{sum(r['seconds'] or 0 for r in v) / len(v):>7.1f}{sum(r['steps'] for r in v) / len(v):>8.1f}")


def summary_by(rows, field, levels, title):
    if not any(r.get(field, "-") != "-" for r in rows):
        return
    levels = [lv for lv in levels if any(r.get(field) == lv for r in rows)]
    print(f"\n{title}  (정답률 기준, gold_ 는 제외)")
    print(f"{'조건':20}" + "".join(f"{lv:>16}" for lv in levels))
    for cond in sorted({r["condition"] for r in rows}):
        cells = []
        for lv in levels:
            gr = graded([r for r in rows if r["condition"] == cond and r.get(field) == lv])
            ok = sum(r.get("final") == "correct" for r in gr)
            cells.append(f"{ok:>3}/{len(gr):<3} {100 * ok / len(gr):>3.0f}%" if gr else "-")
        print(f"{cond:20}" + "".join(f"{c:>16}" for c in cells))


def summary_by_difficulty(rows):
    summary_by(rows, "difficulty", ("easy", "medium", "hard", "extra"), "SQL 난이도별 (Spider hardness)")


# ---------------------------------------------------------------- 엑셀 저장

SUMMARY_COLS = [("condition", "조건"), ("questions", "질문 수"), ("graded", "채점 대상"), ("correct", "정답"),
                ("accuracy", "정답률"),
                ("avg_seconds", "평균 실행 시간(초)"), ("median_seconds", "중앙값 실행 시간(초)"),
                ("max_seconds", "최대 실행 시간(초)"), ("total_seconds", "총 실행 시간(초)"), ("total_minutes", "총 실행 시간(분)"),
                ("avg_steps", "평균 도구 호출")]
RESULT_LABELS = {"seconds": "실행 시간(초)", "steps": "도구 호출 수", "sparql_calls": "SPARQL 호출 수"}   # 결과 시트 제목 (나머지는 필드 이름 그대로)
ILLEGAL_XL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")   # 엑셀이 못 받는 제어 문자


def summary_table(rows):
    """조건마다 한 줄: 화면 요약(summary)과 같은 숫자를 엑셀용으로."""
    out = []
    for cond in sorted({r["condition"] for r in rows}):
        v = [r for r in rows if r["condition"] == cond]
        gr = graded(v)
        ok = [r for r in gr if r.get("final") == "correct"]
        secs = sorted(float(r.get("seconds") or 0) for r in v)   # 질문 하나를 푸는 데 걸린 시간 (에이전트 기록의 seconds)
        mid = len(secs) // 2
        median = secs[mid] if len(secs) % 2 else (secs[mid - 1] + secs[mid]) / 2
        out.append({"condition": cond, "questions": len(v), "graded": len(gr), "correct": len(ok),
                    "accuracy": round(len(ok) / len(gr), 4) if gr else None,
                    
                    "avg_seconds": round(sum(secs) / len(v), 1), "median_seconds": round(median, 1),
                    "max_seconds": round(secs[-1], 1), "total_seconds": round(sum(secs), 1),
                    "total_minutes": round(sum(secs) / 60, 1),
                    "avg_steps": round(sum(r["steps"] for r in v) / len(v), 1)})
    return out


def difficulty_table(rows):
    """난이도 × 조건 정답률 (난이도 정보가 없으면 빈 목록)."""
    levels = [lv for lv in ("easy", "medium", "hard", "extra") if any(r.get("difficulty") == lv for r in rows)]
    out = []
    for cond in sorted({r["condition"] for r in rows}):
        line = {"condition": cond}
        for lv in levels:
            gr = graded([r for r in rows if r["condition"] == cond and r.get("difficulty") == lv])
            ok = sum(r.get("final") == "correct" for r in gr)
            line[lv] = f"{ok}/{len(gr)} ({100 * ok / len(gr):.0f}%)" if gr else "-"
        out.append(line)
    return out, levels


def xl(v):
    return ILLEGAL_XL.sub("", v)[:32000] if isinstance(v, str) else v   # 셀 하나는 32767 글자까지


def write_excel(rows, path):
    """채점 결과를 엑셀로 저장한다. 시트: 요약 / 난이도별(있을 때) / 결과(질문별 전체)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    diff, levels = difficulty_table(rows)
    ordered = sorted(rows, key=lambda r: (id_order(r["id"]), r["condition"]))
    sheets = [("요약", SUMMARY_COLS, summary_table(rows))]
    if diff:
        sheets.append(("난이도별", [("condition", "조건")] + [(lv, lv) for lv in levels], diff))
    sheets.append(("결과", [(f, RESULT_LABELS.get(f, f)) for f in FIELDS], ordered))

    wb = Workbook()
    wb.remove(wb.active)
    for name, cols, data in sheets:
        ws = wb.create_sheet(name)
        ws.append([label for _, label in cols])
        for r in data:
            ws.append([xl(r.get(key)) for key, _ in cols])
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDEBF7")
        for i, (key, label) in enumerate(cols, 1):
            width = max([len(str(label)) * 2] + [min(len(str(r.get(key) or "")), 60) for r in data[:200]])
            ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 60)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(vertical="top")
        ws.freeze_panes = "A2"
        if name == "요약":
            for c in ws["E"][1:]:
                c.number_format = "0.0%"
        if data:
            ws.auto_filter.ref = ws.dimensions
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


# ---------------------------------------------------------------- 실행

def grade(rec, gold_cache, fix):
    gold_sql, forced, why = gold_for(rec, fix)
    if forced:                                  # 정답이 불안정하거나 실행 불가 → 채점에서 뺀다
        gold = (None, [], f"정답 제외: {why}")
    else:
        key = str(rec["id"])
        if key not in gold_cache:               # 정답은 질문마다 한 번만 실행
            gold_cache[key] = run_gold(gold_sql)
        gold = gold_cache[key]
    lang = "SPARQL" if rec.get("kind") == "rdf" or rec.get("final_sparql") else "SQL"   # 이 조건이 DB 에서 데이터를 가져온 방식
    last = parse_result(rec.get("final_result"))
    fetched = parse_all(rec)     # 채점에 쓰는 것은 에이전트가 모든 쿼리에서 실제로 받은 데이터 (쿼리를 다시 실행하지 않는다). 한도(50행)만 보정하면 되므로 마지막 쿼리로 한정하지 않는다
    if forced:
        ex = forced
        note = (why or "")[:80]
    else:
        ex, note = ex_grade(gold, last if (not gold[2] and not gold[0]) else fetched, lang)   # 정답이 빈 결과면 최종 쿼리가 비었는지로 본다 (탐색 쿼리의 데이터가 섞이면 안 됨)
    if forced:
        ans, ans_note = "gold_error", why
    else:
        ans, ans_note = answer_grade(gold, rec.get("answer"))   # 답변 글 기준
        if ans == "gold_empty":                                 # 정답이 빈 결과면 글로 확인할 수 없으니 받은 데이터 기준 판정을 그대로 쓴다 (분모 통일)
            ans, ans_note = ("correct" if ex == "correct" else "wrong"), "정답이 빈 결과: 받은 데이터 기준과 같음"
    steps = rec.get("steps") or []
    return {
        "evaluated_at": datetime.now().isoformat(timespec="seconds"),
        "db": rec.get("db_id", DB_NAME), "condition": rec["condition"], "kind": rec.get("kind", "-"), "id": rec["id"],
        "run_id": rec.get("run_id"), "model": rec.get("model"),
        "question": rec.get("question", ""), "evidence": rec.get("evidence"),
        "gold_sql": rec.get("gold_sql"), "gold_sql_used": gold_sql, "gold_result": result_text(gold),
        "final_sql": rec.get("final_sql"), "agent_result": None if lang == "SPARQL" else result_text(fetched),
        "final_sparql": rec.get("final_sparql"), "sparql_result": result_text(fetched) if lang == "SPARQL" else None,
        "answer": rec.get("answer"),
        "query_lang": lang, "ex": ex, "ex_note": note, "ans": ans, "ans_note": ans_note,
        "gold_rows": None if gold[2] else len(gold[0]),
        "pred_rows": None if fetched[2] else len(fetched[0]),
        "steps": len(steps),
        "sparql_calls": sum(s.get("tool") in ("ontology_query", "sparql_query") for s in steps if isinstance(s, dict)),
        "seconds": rec.get("seconds", 0), "error": rec.get("error"),
    }


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "show":
        rows = attach_difficulty(latest(read_jsonl(EVAL_JSONL)))
        show(rows)
        summary(rows)
        summary_by_difficulty(rows)
        write_excel(rows, EVAL_XLSX)
        print(f"\n엑셀 → {EVAL_XLSX}")
        return
    files = sorted(LOG_DIR.glob("*.jsonl"))
    if not files:
        raise SystemExit(f"{LOG_DIR} 에 채점할 *.jsonl 이 없습니다.")
    done = {row_key(r) for r in read_jsonl(EVAL_JSONL) if "query_lang" in r and "ans" in r}   # 옛 형식(ex_sparql)의 줄은 다시 채점한다
    todo = [({**rec, "condition": f.stem}) for f in files for rec in read_jsonl(f)
            if (f.stem, str(rec["id"]), rec.get("run_id")) not in done]
    print(f"결과 줄 중 새로 채점할 것: {len(todo)}개 (이미 채점됨: {len(done)}개)")
    print(f"정답 SQL 실행: {GOLD_DB}" + (f"  (수정·제외 목록: {GOLD_FIX})" if GOLD_FIX.exists() else ""))

    gold_cache, new_rows, fix = {}, [], load_gold_fix()
    EVAL_JSONL.parent.mkdir(parents=True, exist_ok=True)
    with EVAL_JSONL.open("a", encoding="utf-8") as out:
        for rec in todo:
            row = grade(rec, gold_cache, fix)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            row["final"], row["final_basis"] = final_grade(row)   # 출력용 (jsonl 에는 latest() 가 매번 다시 붙인다)
            new_rows.append(row)

    rows = attach_difficulty(latest(read_jsonl(EVAL_JSONL)))
    write_excel(rows, EVAL_XLSX)

    show(new_rows)
    summary(rows)
    summary_by_difficulty(rows)
    print(f"\n채점 결과 → {EVAL_JSONL}\n엑셀      → {EVAL_XLSX}\n(전체를 다시 보려면: uv run python -m ontology_ver2.evaluate.evaluate --db {DB_NAME} show)")


if __name__ == "__main__":
    main()
