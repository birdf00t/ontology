"""
비교 조건 (kind):
  sql    : SQL 로 Oracle DB 를 직접 검색
  sparql : SPARQL 로 온톨로지(OWL)를 검색해 스키마를 파악한 뒤, SQL 로 Oracle DB 에서 가져온다
  rdf    : SPARQL 로 Oracle RDF 그래프(R2RML 뷰)에서 바로 가져온다

질문은 input/data/<DB>/questions.json, 결과는 log/evaluate/<DB>/<조건>.jsonl 에 쌓고(채점 입력),
채점 결과는 evaluate/output/<DB>/evaluation.xlsx 에 저장한다 (채점 규칙은 evaluate.py 참고).

중간에 끊겨도 같은 명령을 다시 실행하면 이미 푼 질문은 건너뛰고 이어서 한다.
실행 : 
    uv run -m ontology_ver2.evaluate.main --db hockey --user HOCKEY --password "hockey"                    질문 실행 → 채점 (세 조건 전부)

옵션 : 
--kinds sql rdf    일부 조건만
--sample           난이도별 표본 60개만 (먼저 input/sample_questions.py 실행)
--limit 3          처음 3개 질문만 (시험용)
--eval-only        채점만 (질문은 다시 묻지 않는다)
--run-only         질문만 (채점은 하지 않는다)
"""
import sys

from ontology_ver2.connector.utils import apply_cli_env

sys.argv[1:] = apply_cli_env()   # --db / --user / --password 를 환경변수로 (connector.db 가 import 할 때 DB_NAME 을 읽으므로 그보다 먼저)

import argparse  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402
from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

from ontology_ver2.connector.db import DB_NAME, R2RML, ontology_file  # noqa: E402
from ontology_ver2.connector.llm import DEFAULT_MODEL, MAX_TOKENS  # noqa: E402

# ---- 설정 ----
ROOT = Path(__file__).resolve().parents[3]                      # 프로젝트 루트
QUESTIONS_FILE = ROOT / "input" / "data" / DB_NAME / "questions.json"   # BIRD train.json 에서 걸러 낸 질문 (filter_by_db.py)
SAMPLE_FILE = ROOT / "input" / "data" / DB_NAME / "questions_sample.json"   # 난이도별로 뽑은 표본 (input/sample_questions.py)
CONTEXT_FILE = ROOT / "context.txt"                             # 있으면 모든 조건의 시스템 프롬프트 뒤에 붙인다 (선택)
RECURSION_LIMIT = 50                  # 에이전트 한 질문당 최대 단계 수 (LangGraph 기본은 25)
RUN_ID = datetime.now().strftime("%Y%m%d-%H%M%S")   # 결과 한 줄 한 줄이 어느 실행에서 나왔는지 잇는 번호
LOG_DIR = ROOT / "log" / "evaluate" / DB_NAME      # 로그는 전부 log/evaluate/<DB>/ 안에 만든다 (evaluate.py 가 여기서 읽는다)

_run_log = None                       # 지금 실행 중인 조건의 진행 로그 파일


def out_file(kind, use_evidence):
    """조건(kind, 모델, evidence)별로 파일을 나눈다. 파일 이름이 곧 평가의 '조건' 이름이 된다."""
    return LOG_DIR / f"{kind}_{DEFAULT_MODEL}_{'evidence' if use_evidence else 'no_evidence'}.jsonl"


def log(msg):
    """화면에 출력하고 같은 내용을 log/evaluate/<DB>/<run_id>_<kind>_<모델>.log 에도 남긴다."""
    print(msg)
    if _run_log is not None:
        _run_log.parent.mkdir(parents=True, exist_ok=True)
        with _run_log.open("a", encoding="utf-8") as f:
            f.write(msg + "\n")


def load_questions(path, db_id):
    """questions.json 에서 이 DB 의 질문만 [dict, ...] 로 돌려준다.

    id 는 "<db_id>-<파일 안에서의 순번(0부터)>". 정답 SQL(gold_sql)은 채점용으로만 쓰고 에이전트에는 주지 않는다.
    """
    if not path.exists():
        raise SystemExit(f"질문 파일이 없습니다: {path}  (전체: uv run input/filter_by_db.py {db_id} / "
                         f"표본: uv run --no-project --with sqlglot input/sample_questions.py --dbs {db_id})")
    items = [q for q in json.loads(path.read_text(encoding="utf-8")) if q["db_id"] == db_id]
    if not items:
        raise SystemExit(f"{path} 에 db_id={db_id} 질문이 없습니다.")
    return [
        {"id": f"{db_id}-{q.get('qid', i)}", "db_id": db_id, "question": q["question"].strip(),
         "evidence": q.get("evidence", "").strip(), "gold_sql": q["SQL"], "hardness": q.get("hardness")}
        for i, q in enumerate(items)
    ]


def make_prompt(q, use_evidence):
    if use_evidence and q["evidence"]:
        return f"{q['question']}\n\nHint: {q['evidence']}"
    return q["question"]


def done_ids(path, kind, use_evidence):
    """이미 처리한 질문 id 목록 (중간에 끊겨도 이어서 하려고)."""
    if not path.exists():
        return set()
    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
            if rec.get("kind") == kind and rec.get("use_evidence") == use_evidence:
                ids.add(rec["id"])
        except (json.JSONDecodeError, KeyError):
            continue
    return ids


def drop_failed(path):
    """결과 파일에서 error 가 있는 줄(에이전트가 중간에 실패한 질문)을 빼서 다시 돌릴 수 있게 한다.

    뺀 줄은 지우지 않고 <결과파일>.failed.jsonl 에 옮겨 둔다. 몇 줄을 뺐는지 돌려준다."""
    if not path.exists():
        return 0
    keep, failed = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            bad = json.loads(line).get("error") is not None
        except json.JSONDecodeError:
            bad = False
        (failed if bad else keep).append(line)
    if failed:
        with path.with_suffix(".failed.jsonl").open("a", encoding="utf-8") as f:
            f.write("\n".join(failed) + "\n")
        path.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
    return len(failed)


def collect_calls(messages):
    """에이전트가 부른 도구(sql_query / ontology_query / sparql_query)와 그 쿼리, 결과를 순서대로 모은다."""
    calls, results = [], []
    for m in messages:
        for tc in getattr(m, "tool_calls", None) or []:
            calls.append({"tool": tc["name"], "query": tc["args"].get("query", "")})
        if m.__class__.__name__ == "ToolMessage":
            results.append(m.content)
    return [{**c, "result": r} for c, r in zip(calls, results)]


class RunFailed(Exception):
    """에이전트가 도중에 실패했을 때, 그때까지 시도한 쿼리(steps)를 같이 들고 나간다."""

    def __init__(self, error, steps):
        super().__init__(str(error))
        self.steps = steps


def run_one(agent, reset_gate, question):
    reset_gate()  # 질문마다 "온톨로지 검색 여부"를 처음 상태로
    last = {"messages": []}
    try:
        # stream 으로 한 단계씩 받아 두면, 한도 초과 같은 오류가 나도 지금까지의 대화를 건질 수 있다
        for state in agent.stream({"messages": [{"role": "user", "content": question}]},
                                  config={"recursion_limit": RECURSION_LIMIT}, stream_mode="values"):
            last = state
    except Exception as e:
        raise RunFailed(e, collect_calls(last["messages"])) from e
    messages = last["messages"]
    answer = messages[-1].content
    if isinstance(answer, list):
        answer = "".join(b.get("text", "") for b in answer if isinstance(b, dict))
    return answer, collect_calls(messages)


def final_queries(kind, steps):
    """(채점에 쓸 최종 SQL, 최종 SPARQL, 그 결과). evaluate.py 가 이 쿼리를 다시 실행해 정답과 비교한다.

    sql / sparql 조건: 마지막 sql_query 가 최종 SQL (sparql 조건의 SPARQL 은 온톨로지 검색용이라 채점하지 않는다)
    rdf 조건        : 마지막 sparql_query 가 최종 SPARQL (Oracle RDF 그래프에서 실행해 채점)"""
    if kind == "rdf":
        sp = [s for s in steps if s["tool"] == "sparql_query"]
        return None, (sp[-1]["query"] if sp else None), (sp[-1]["result"] if sp else None)
    sq = [s for s in steps if s["tool"] == "sql_query"]
    return (sq[-1]["query"] if sq else None), None, (sq[-1]["result"] if sq else None)


def run_config(kind, context, use_evidence, limit, retry_errors, path, n_questions, n_skipped, sample=False):
    """이번 실행의 설정. 나중에 결과를 볼 때 '어떤 조건으로 돌린 건지' 알 수 있게 남긴다."""
    from ontology_ver2.connector.agent import PROMPTS
    return {
        "run_id": RUN_ID,
        "time": datetime.now().isoformat(timespec="seconds"),
        "kind": kind,
        "db": DB_NAME,
        "model": DEFAULT_MODEL,
        "max_tokens": MAX_TOKENS,
        "use_evidence": use_evidence,
        "limit": limit,
        "recursion_limit": RECURSION_LIMIT,
        "retry_errors": retry_errors,
        "questions_file": str(SAMPLE_FILE if sample else QUESTIONS_FILE),
        "n_questions": n_questions,          # 이번에 대상으로 잡은 질문 수
        "n_skipped": n_skipped,              # 이미 처리돼 건너뛴 수
        "ontology_file": str(ontology_file()) if kind == "sparql" else None,
        "r2rml_file": str(R2RML) if kind == "rdf" else None,
        "context_file": str(CONTEXT_FILE) if context else None,
        "system_prompt": PROMPTS[kind] + ("\n\n" + context if context else ""),
        "out_file": str(path),
    }


def log_config(cfg):
    """실행 설정을 로그 파일 맨 위에 사람이 읽기 쉬운 텍스트로 적는다 (시스템 프롬프트는 블록으로)."""
    cfg = dict(cfg)
    prompt = cfg.pop("system_prompt")
    log("=" * 60)
    for k, v in cfg.items():
        log(f"{k}: {v}")
    log("--- system_prompt ---")
    log(prompt)
    log("=" * 60)


def run_kind(kind, questions, context, use_evidence, limit, retry_errors, sample=False):
    """한 조건(kind)으로 질문 전체를 에이전트에게 묻고 log/evaluate/<DB>/<조건>.jsonl 에 쌓는다."""
    global _run_log
    from ontology_ver2.connector.agent import build_agent, reset_gate   # 채점만 할 때는 langgraph 를 불러오지 않는다

    path = out_file(kind, use_evidence)
    _run_log = LOG_DIR / f"{RUN_ID}_{kind}_{DEFAULT_MODEL}.log"
    agent = build_agent(kind, context)

    n_retry = drop_failed(path) if retry_errors else 0   # 실패한 질문은 결과에서 빼서 다시 돌린다
    finished = done_ids(path, kind, use_evidence)
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg = run_config(kind, context, use_evidence, limit, retry_errors, path, len(questions),
                     sum(q["id"] in finished for q in questions), sample)
    log_config(cfg)
    log(f"[run {RUN_ID}] kind={kind} db={DB_NAME} model={DEFAULT_MODEL} evidence={use_evidence} "
        f"limit={limit} 질문 {cfg['n_questions']}개 (건너뜀 {cfg['n_skipped']}, 실패해서 다시 돌림 {n_retry}) → {path}")

    n_ok = n_err = 0
    run_start = time.time()
    with path.open("a", encoding="utf-8") as f:
        for n, q in enumerate(questions, 1):
            qid = q["id"]
            if qid in finished:
                log(f"[{n}/{len(questions)}] {qid} 건너뜀 (이미 처리됨)")
                continue
            start = time.time()
            try:
                answer, steps = run_one(agent, reset_gate, make_prompt(q, use_evidence))
                error = None
            except RunFailed as e:           # 한 질문이 실패해도 다음 질문으로 (그때까지의 쿼리는 남긴다)
                answer, steps, error = None, e.steps, str(e)
            except Exception as e:
                answer, steps, error = None, [], str(e)
            final_sql, final_sparql, final_result = final_queries(kind, steps)
            record = {
                "time": datetime.now().isoformat(timespec="seconds"),
                "run_id": RUN_ID,
                "model": DEFAULT_MODEL,
                "kind": kind,
                "db_id": q["db_id"],
                "id": qid,
                "use_evidence": use_evidence,
                "question": q["question"],
                "evidence": q["evidence"],
                "gold_sql": q["gold_sql"],
                "hardness": q["hardness"],       # Spider 난이도 (표본 질문일 때만 값이 있다)
                "final_sql": final_sql,          # DB 에 마지막으로 실행한 SQL (sql / sparql 조건)
                "final_sparql": final_sparql,    # RDF 그래프에 마지막으로 실행한 SPARQL (rdf 조건)
                "final_result": final_result,    # 그 쿼리의 결과 (참고용: 채점 때는 evaluate.py 가 쿼리를 다시 실행한다)
                "steps": steps,                  # 시도한 모든 쿼리와 결과 (sparql 조건의 ontology_query 도 여기 있다)
                "answer": answer,                # LLM 의 최종 답변
                "error": error,
                "seconds": round(time.time() - start, 1),
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()                        # 바로 디스크에 기록 (끊겨도 남음)
            n_err += bool(error)
            n_ok += not error
            log(f"[{n}/{len(questions)}] {qid} {'ERROR: ' + error[:200] if error else 'ok'} ({record['seconds']}s)")
    log(f"[run {RUN_ID}] {kind} 끝: 성공 {n_ok}, 오류 {n_err}, 총 {round(time.time() - run_start, 1)}s")


def run_evaluation():
    """log/evaluate/<DB>/*.jsonl 을 채점해 evaluate/output/<DB>/evaluation.xlsx 로 저장한다 (evaluate.py 의 main)."""
    from ontology_ver2.evaluate import evaluate
    sys.argv = [sys.argv[0]]             # evaluate.main 은 'show' 같은 인자를 sys.argv 에서 읽는다
    evaluate.main()


def main():
    ap = argparse.ArgumentParser(description="질문 실행 → 채점. (DB 와 Oracle 계정은 --db / --user / --password)",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--kinds", nargs="+", choices=("sql", "sparql", "rdf"), default=["sql", "sparql", "rdf"],
                    help="실행할 조건 (기본: 세 개 전부)")
    ap.add_argument("--sample", action="store_true",
                    help="전체 질문 대신 input/data/<DB>/questions_sample.json (Spider extra 난이도 위주 60개)만 푼다")
    ap.add_argument("--limit", type=int, default=None, help="처음 N개 질문만 (시험용, 기본: 전체)")
    ap.add_argument("--no-evidence", action="store_true", help="질문에 BIRD evidence(힌트)를 붙이지 않는다")
    ap.add_argument("--no-retry", action="store_true", help="이전에 실패한 질문을 다시 돌리지 않는다")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--eval-only", action="store_true", help="채점만 한다 (질문은 다시 묻지 않는다)")
    mode.add_argument("--run-only", action="store_true", help="질문만 묻는다 (채점은 하지 않는다)")
    a = ap.parse_args()

    if not a.eval_only:
        context = CONTEXT_FILE.read_text(encoding="utf-8") if CONTEXT_FILE.exists() else ""
        questions = load_questions(SAMPLE_FILE if a.sample else QUESTIONS_FILE, DB_NAME)
        if a.limit:
            questions = questions[:a.limit]
        for kind in a.kinds:
            run_kind(kind, questions, context, not a.no_evidence, a.limit, not a.no_retry, a.sample)
    if not a.run_only:
        run_evaluation()


if __name__ == "__main__":
    main()
