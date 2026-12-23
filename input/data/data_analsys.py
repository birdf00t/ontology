"""
train_databases 안의 sqlite DB 전부를 분석해서 결과를 엑셀 한 파일로 저장한다 (선정은 하지 않는다).

실행 (프로젝트 루트에서, 옵션 없음):
    uv run input/data/data_analsys.py
결과: input/data/db_analysis.xlsx   (같은 이름이 있으면 덮어씀)

시트:
  DB요약      DB 마다 한 줄 (크기, 테이블/컬럼/FK/복합FK 수, 질문 통계, 정답 SQL 실행 결과, Oracle 위험 등)
  테이블      테이블 마다 한 줄 (행 수, 컬럼 수, PK, FK 나가는/들어오는 수, 질문에서 쓰인 횟수)
  FK          FK 마다 한 줄 (복합 여부, 깨진 선언 포함)
  Oracle위험  혼합 타입 / CLOB / NUL / 빈 문자열 / BLOB / 이상한 식별자 / FK 위반 목록
  실패        분석에 실패한 DB (없으면 시트 없음)

분석 항목:
  1. 스키마   : 테이블/컬럼/PK/FK 수, 행 수, 파일 크기, 고립 테이블, 깨진 FK 선언, FK 위반 행
  2. 설명     : database_description/*.csv 커버리지
  3. 질문     : train.json 질문 수, JOIN/다중 테이블/중첩/집계/집합연산 비율
  4. Oracle 변환 위험 (sqlite_to_oracle.py 기준): 혼합 타입, CLOB, NUL, 빈 문자열, BLOB, 이상한 식별자
  5. 정답 SQL 을 SQLite 에서 실행: ok / empty / error / timeout
"""
import csv
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

# ── 설정 ────────────────────────────────────────────────────────────────────
SAMPLE_ROWS = 20000         # Oracle 위험 검사에 쓸 테이블당 샘플 행 수
GOLD_TIMEOUT = 30           # 정답 SQL 하나당 제한 시간(초)
WORKERS = max(1, min(8, (os.cpu_count() or 2) - 1))

HERE = Path(__file__).resolve().parent
DB_DIR = HERE / "train_databases"
TRAIN_JSON = HERE / "train.json"
OUT_XLSX = HERE / "db_analysis.xlsx"

ORACLE_RESERVED = {
    "access", "add", "all", "alter", "and", "any", "as", "asc", "audit", "between", "by", "char", "check",
    "cluster", "column", "comment", "compress", "connect", "create", "current", "date", "decimal", "default",
    "delete", "desc", "distinct", "drop", "else", "exclusive", "exists", "file", "float", "for", "from",
    "grant", "group", "having", "identified", "immediate", "in", "increment", "index", "initial", "insert",
    "integer", "intersect", "into", "is", "level", "like", "lock", "long", "maxextents", "minus", "mlslabel",
    "mode", "modify", "noaudit", "nocompress", "not", "nowait", "null", "number", "of", "offline", "on",
    "online", "option", "or", "order", "pctfree", "prior", "public", "raw", "rename", "resource", "revoke",
    "row", "rowid", "rownum", "rows", "select", "session", "set", "share", "size", "smallint", "start",
    "successful", "synonym", "sysdate", "table", "then", "to", "trigger", "uid", "union", "unique", "update",
    "user", "validate", "values", "varchar", "varchar2", "view", "whenever", "where", "with",
}
PLAIN_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]*$")
VARCHAR2_MAX = 4000
ORACLE_NAME_MAX = 128


# ─────────────────────────────────────────────────────────────────────────────
# 공통
# ─────────────────────────────────────────────────────────────────────────────
def connect_ro(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    con.text_factory = lambda b: b.decode("utf-8", errors="replace")
    return con


def q_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def find_sqlite(db_id: str) -> Path | None:
    d = DB_DIR / db_id
    p = d / f"{db_id}.sqlite"
    if p.exists():
        return p
    found = sorted(d.glob("*.sqlite"))
    return found[0] if found else None


def list_db_ids() -> list[str]:
    return sorted(p.name for p in DB_DIR.iterdir() if p.is_dir() and find_sqlite(p.name))


def ratio(a, b) -> float:
    return round(a / b, 4) if b else 0.0


# ─────────────────────────────────────────────────────────────────────────────
# 1. 스키마
# ─────────────────────────────────────────────────────────────────────────────
def analyze_schema(con: sqlite3.Connection, count_rows: bool) -> dict:
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    views = con.execute("SELECT count(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
    triggers = con.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]

    lower_tables = {t.lower(): t for t in tables}
    table_info, fks, broken_fks = {}, [], []
    for t in tables:
        cols = con.execute(f"PRAGMA table_info({q_ident(t)})").fetchall()
        # cid, name, type, notnull, dflt, pk
        col_names = [c[1] for c in cols]
        pk = [c[1] for c in sorted(cols, key=lambda c: c[5]) if c[5] > 0]
        rows = None
        if count_rows:
            rows = con.execute(f"SELECT count(*) FROM {q_ident(t)}").fetchone()[0]
        table_info[t] = {"columns": col_names, "declared_types": [c[2] for c in cols],
                         "pk": pk, "rows": rows, "fk_out": 0, "fk_in": 0}

    for t in tables:
        groups = defaultdict(list)
        for r in con.execute(f"PRAGMA foreign_key_list({q_ident(t)})").fetchall():
            # id, seq, table, from, to, on_update, on_delete, match
            groups[r[0]].append(r)
        for rs in groups.values():
            ref_t = rs[0][2]
            fk = {"table": t, "columns": [r[3] for r in rs], "ref_table": ref_t,
                  "ref_columns": [r[4] for r in rs]}
            real_ref = lower_tables.get(ref_t.lower())
            problem = None
            if real_ref is None:
                problem = "참조 테이블 없음"
            else:
                ref_cols = {c.lower() for c in table_info[real_ref]["columns"]}
                if any(c is not None and c.lower() not in ref_cols for c in fk["ref_columns"]):
                    problem = "참조 컬럼 없음"
            if problem:
                broken_fks.append({**fk, "problem": problem})
                continue
            fk["ref_table"] = real_ref
            if any(c is None for c in fk["ref_columns"]):      # 참조 컬럼 생략 = 참조 테이블의 PK
                pk = table_info[real_ref]["pk"]
                if len(pk) == len(fk["columns"]):
                    fk["ref_columns"] = pk
            fks.append(fk)
            table_info[t]["fk_out"] += 1
            table_info[real_ref]["fk_in"] += 1

    # 고립 테이블: 무향 그래프에서 이웃이 없는 테이블 (자기참조만 있는 것도 고립으로 본다)
    neighbors = defaultdict(set)
    for fk in fks:
        if fk["table"] != fk["ref_table"]:
            neighbors[fk["table"]].add(fk["ref_table"])
            neighbors[fk["ref_table"]].add(fk["table"])
    isolated = [t for t in tables if not neighbors[t]]
    components = count_components(tables, neighbors)

    n_cols = sum(len(v["columns"]) for v in table_info.values())
    rows = [v["rows"] for v in table_info.values() if v["rows"] is not None]
    return {
        "n_tables": len(tables), "n_columns": n_cols, "n_views": views, "n_triggers": triggers,
        "avg_cols_per_table": round(n_cols / len(tables), 2) if tables else 0,
        "n_fks": len(fks), "n_composite_fks": sum(1 for f in fks if len(f["columns"]) > 1),
        "composite_fks": [f"{f['table']}({','.join(f['columns'])}) -> {f['ref_table']}({','.join(str(c) for c in f['ref_columns'])})"
                          for f in fks if len(f["columns"]) > 1],
        "n_broken_fk_decl": len(broken_fks),
        "fk_per_table": ratio(len(fks), len(tables)),
        "tables_without_pk": [t for t in tables if not table_info[t]["pk"]],
        "isolated_tables": isolated, "n_isolated": len(isolated), "n_components": components,
        "total_rows": sum(rows) if rows else None, "max_table_rows": max(rows) if rows else None,
        "tables": table_info, "fks": fks, "broken_fks": broken_fks,
    }


def count_components(nodes, neighbors) -> int:
    seen, n = set(), 0
    for s in nodes:
        if s in seen:
            continue
        n += 1
        stack = [s]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack.extend(neighbors[x] - seen)
    return n


# ─────────────────────────────────────────────────────────────────────────────
# 2. 설명 CSV
# ─────────────────────────────────────────────────────────────────────────────
def read_csv_any(path: Path) -> list[dict]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    rows = list(csv.DictReader(text.splitlines()))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]


def analyze_description(db_id: str, schema: dict) -> dict:
    desc_dir = DB_DIR / db_id / "database_description"
    files = {p.stem.strip().lower(): p for p in desc_dir.glob("*.csv")} if desc_dir.exists() else {}
    n_cols = schema["n_columns"]
    tables_with, col_desc, val_desc, read_errors = 0, 0, 0, []
    for t, info in schema["tables"].items():
        p = files.get(t.lower())
        if p is None:
            continue
        tables_with += 1
        try:
            rows = read_csv_any(p)
        except Exception as e:  # noqa: BLE001 - 설명 파일이 깨져도 분석은 계속
            read_errors.append(f"{p.name}: {e}")
            continue
        known = {c.lower() for c in info["columns"]}
        for r in rows:
            name = r.get("original_column_name", "").lower()
            if name not in known:
                continue
            if r.get("column_description"):
                col_desc += 1
            if r.get("value_description"):
                val_desc += 1
    return {
        "desc_table_coverage": ratio(tables_with, schema["n_tables"]),
        "desc_column_coverage": min(ratio(col_desc, n_cols), 1.0),
        "value_desc_coverage": min(ratio(val_desc, n_cols), 1.0),
        "desc_read_errors": read_errors,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 3. 질문 (train.json)
# ─────────────────────────────────────────────────────────────────────────────
STRING_LIT = re.compile(r"'(?:[^']|'')*'")
TOKEN = re.compile(r'`([^`]+)`|"([^"]+)"|\[([^\]]+)\]|([A-Za-z_][A-Za-z0-9_]*)')
AGG = re.compile(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(", re.I)
SQLITE_FUNCS = re.compile(r"\b(STRFTIME|IIF|SUBSTR|INSTR|JULIANDAY|DATE|DATETIME|GROUP_CONCAT|IFNULL)\s*\(", re.I)


def sql_features(sql: str, table_set: dict) -> dict:
    s = STRING_LIT.sub("''", sql)
    used = set()
    for m in TOKEN.finditer(s):
        name = next(g for g in m.groups() if g is not None).lower()
        if name in table_set:
            used.add(table_set[name])
    up = s.upper()
    return {
        "joins": len(re.findall(r"\bJOIN\b", up)),
        "tables": used,
        "nested": len(re.findall(r"\bSELECT\b", up)) > 1,
        "aggregate": bool(AGG.search(s)),
        "group_by": "GROUP BY" in up,
        "set_op": bool(re.search(r"\b(UNION|INTERSECT|EXCEPT)\b", up)),
        "case_cast": bool(re.search(r"\b(CASE|CAST)\b", up)),
        "order_limit": bool(re.search(r"\bORDER\s+BY\b", up)) and "LIMIT" in up,
        "sqlite_func": bool(SQLITE_FUNCS.search(s)),
    }


def analyze_questions(questions: list[dict], schema: dict) -> dict:
    n = len(questions)
    if not n:
        return {"n_questions": 0}
    table_set = {t.lower(): t for t in schema["tables"]}
    feats = [sql_features(q["SQL"], table_set) for q in questions]
    touched = Counter(t for f in feats for t in f["tables"])
    n_tables_used = [len(f["tables"]) for f in feats]

    def r(key):
        return ratio(sum(1 for f in feats if f[key]), n)

    return {
        "n_questions": n,
        "evidence_ratio": ratio(sum(1 for q in questions if q.get("evidence", "").strip()), n),
        "avg_joins": round(sum(f["joins"] for f in feats) / n, 2),
        "max_joins": max(f["joins"] for f in feats),
        "avg_tables_per_q": round(sum(n_tables_used) / n, 2),
        "multi_table_ratio": ratio(sum(1 for k in n_tables_used if k >= 2), n),
        "three_plus_table_ratio": ratio(sum(1 for k in n_tables_used if k >= 3), n),
        "nested_ratio": r("nested"), "aggregate_ratio": r("aggregate"), "group_by_ratio": r("group_by"),
        "set_op_ratio": r("set_op"), "case_cast_ratio": r("case_cast"), "order_limit_ratio": r("order_limit"),
        "sqlite_func_ratio": r("sqlite_func"),
        "table_coverage_by_q": ratio(len(touched), schema["n_tables"]),
        "table_usage": dict(touched.most_common()),
        "untouched_tables": sorted(set(schema["tables"]) - set(touched)),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 4. Oracle 변환 위험
# ─────────────────────────────────────────────────────────────────────────────
def ident_problems(name: str) -> list[str]:
    p = []
    if name.lower() in ORACLE_RESERVED:
        p.append("예약어")
    if not PLAIN_IDENT.match(name):
        p.append("공백/특수문자/숫자시작")
    if len(name.encode("utf-8")) > ORACLE_NAME_MAX:
        p.append("128바이트 초과")
    return p


def analyze_oracle_risk(con: sqlite3.Connection, schema: dict, sample_rows: int) -> dict:
    mixed, clob, nul, empty_str, blob, all_null = [], [], [], [], [], []
    for t, info in schema["tables"].items():
        cols = info["columns"]
        if not cols:
            continue
        sel = ", ".join(q_ident(c) for c in cols)
        kinds = [set() for _ in cols]
        maxlen = [0] * len(cols)
        has_nul = [False] * len(cols)
        has_empty = [False] * len(cols)
        cur = con.execute(f"SELECT {sel} FROM {q_ident(t)} LIMIT {int(sample_rows)}")
        while True:
            batch = cur.fetchmany(5000)
            if not batch:
                break
            for row in batch:
                for i, v in enumerate(row):
                    if v is None:
                        continue
                    if isinstance(v, (int, float)):
                        kinds[i].add("num")
                    elif isinstance(v, str):
                        kinds[i].add("text")
                        if len(v) > maxlen[i] // 4:          # 빠른 거름: 글자 수×4 가 바이트 상한
                            maxlen[i] = max(maxlen[i], len(v.encode("utf-8")))
                        if "\x00" in v:
                            has_nul[i] = True
                        if v == "" or v.isspace():
                            has_empty[i] = True
                    else:
                        kinds[i].add("blob")
        for i, c in enumerate(cols):
            ref = f"{t}.{c}"
            if len(kinds[i]) > 1:
                mixed.append(f"{ref} ({'+'.join(sorted(kinds[i]))})")
            if maxlen[i] > VARCHAR2_MAX:
                clob.append(f"{ref} ({maxlen[i]}B)")
            if has_nul[i]:
                nul.append(ref)
            if has_empty[i]:
                empty_str.append(ref)
            if "blob" in kinds[i]:
                blob.append(ref)
            if not kinds[i]:
                all_null.append(ref)

    idents = {}
    for t, info in schema["tables"].items():
        if p := ident_problems(t):
            idents[t] = p
        for c in info["columns"]:
            if p := ident_problems(c):
                idents[f"{t}.{c}"] = p

    risky = {x.split(" ")[0] for x in mixed + clob + nul}
    return {
        "risk_sample_rows": sample_rows,
        "mixed_type_columns": mixed, "clob_columns": clob, "nul_char_columns": nul,
        "empty_string_columns": empty_str, "blob_columns": blob, "all_null_columns_in_sample": all_null,
        "awkward_identifiers": idents,
        "n_mixed": len(mixed), "n_clob": len(clob), "n_nul": len(nul), "n_empty_str": len(empty_str),
        "n_awkward_ident": len(idents),
        "risk_column_ratio": ratio(len(risky), schema["n_columns"]),
        "blocking": bool(nul) or bool(mixed),   # 기본 옵션으로는 변환이 멈추는 문제 (mixed 는 --mixed-as-text 필요)
    }


def check_fk_integrity(con: sqlite3.Connection) -> dict:
    bad = Counter()
    try:
        for r in con.execute("PRAGMA foreign_key_check"):
            bad[f"{r[0]}->{r[2]}"] += 1
    except sqlite3.DatabaseError:   # FK 선언이 깨진 DB (예: computer_student) 는 검사만 건너뛴다
        return {"fk_violations": {}, "n_fk_violation_rows": 0, "fk_check_failed": True}
    return {"fk_violations": dict(bad), "n_fk_violation_rows": sum(bad.values())}


# ─────────────────────────────────────────────────────────────────────────────
# 5. 정답 SQL 실행 (선택)
# ─────────────────────────────────────────────────────────────────────────────
def exec_gold(con: sqlite3.Connection, questions: list[dict], timeout: float) -> dict:
    status = Counter()
    errors = Counter()
    slow = []
    for q in questions:
        deadline = time.monotonic() + timeout
        con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 20000)
        t0 = time.monotonic()
        try:
            row = con.execute(q["SQL"]).fetchone()
            st = "ok" if row is not None and any(v is not None for v in row) else "empty"
        except sqlite3.OperationalError as e:
            st = "timeout" if "interrupted" in str(e) else "error"
            if st == "error":
                errors[str(e)[:80]] += 1
        except Exception as e:  # noqa: BLE001
            st = "error"
            errors[str(e)[:80]] += 1
        finally:
            con.set_progress_handler(None, 0)
        dt = time.monotonic() - t0
        if dt > 5:
            slow.append(round(dt, 1))
        status[st] += 1
    return {
        "gold_ok": status["ok"], "gold_empty": status["empty"], "gold_error": status["error"],
        "gold_timeout": status["timeout"], "gold_valid_ratio": ratio(status["ok"], len(questions)),
        "gold_slow_queries": len(slow), "gold_error_samples": dict(errors.most_common(5)),
    }



# ─────────────────────────────────────────────────────────────────────────────
# DB 하나 분석 (워커 프로세스에서 실행)
# ─────────────────────────────────────────────────────────────────────────────
def profile_db(db_id: str, questions: list[dict]) -> dict:
    path = find_sqlite(db_id)
    t0 = time.monotonic()
    con = connect_ro(path)
    try:
        prof = {"db_id": db_id, "size_mb": round(path.stat().st_size / 2 ** 20, 1)}
        schema = analyze_schema(con, count_rows=True)
        prof.update(schema)
        prof.update(analyze_description(db_id, schema))
        prof.update(analyze_questions(questions, schema))
        prof.update(analyze_oracle_risk(con, schema, SAMPLE_ROWS))
        prof.update(check_fk_integrity(con))
        prof.update(exec_gold(con, questions, GOLD_TIMEOUT) if questions else
                    {"gold_ok": 0, "gold_empty": 0, "gold_error": 0, "gold_timeout": 0})
    finally:
        con.close()
    prof["analysis_seconds"] = round(time.monotonic() - t0, 1)
    return prof


def profile_all(db_ids, by_db) -> list[dict]:
    results = []
    # 큰 DB 부터 시작해야 마지막에 혼자 오래 도는 일이 줄어든다
    order = sorted(db_ids, key=lambda d: -find_sqlite(d).stat().st_size)
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(profile_db, db, by_db.get(db, [])): db for db in order}
        for i, fut in enumerate(as_completed(futs), 1):
            db = futs[fut]
            try:
                prof = fut.result()
                print(f"  [{i}/{len(order)}] {db}: {prof['analysis_seconds']}s", file=sys.stderr)
            except Exception as e:  # noqa: BLE001 - 한 DB 실패가 전체를 멈추지 않게
                print(f"  [{i}/{len(order)}] {db}: 실패 - {e}", file=sys.stderr)
                prof = {"db_id": db, "failed": str(e)}
            results.append(prof)
    return sorted(results, key=lambda p: p["db_id"])


# ─────────────────────────────────────────────────────────────────────────────
# 엑셀 저장
# ─────────────────────────────────────────────────────────────────────────────
def summary_row(p: dict) -> dict:
    """DB 하나의 프로필에서 스칼라 값만 뽑고, 목록·딕셔너리는 개수/문자열로 바꾼다."""
    row = {}
    for k, v in p.items():
        if k in ("tables", "fks", "broken_fks"):
            continue
        if isinstance(v, bool) or v is None or isinstance(v, (int, float, str)):
            row[k] = v
        elif isinstance(v, dict):
            row[k] = "; ".join(f"{a}: {b}" for a, b in v.items())
        elif isinstance(v, list):
            row[k] = ", ".join(str(x) for x in v)
    return row


def build_sheets(profiles: list[dict]) -> dict[str, list[dict]]:
    summary, tables, fks, risks, failed = [], [], [], [], []
    for p in profiles:
        db = p["db_id"]
        if p.get("failed"):
            failed.append({"db_id": db, "error": p["failed"]})
            continue
        summary.append(summary_row(p))
        usage = p.get("table_usage", {})
        for t, info in p["tables"].items():
            tables.append({"db_id": db, "table": t, "rows": info["rows"], "n_columns": len(info["columns"]),
                           "pk": ", ".join(info["pk"]), "composite_pk": len(info["pk"]) > 1,
                           "fk_out": info["fk_out"], "fk_in": info["fk_in"],
                           "used_in_questions": usage.get(t, 0), "columns": ", ".join(info["columns"])})
        for f in p["fks"]:
            fks.append({"db_id": db, "table": f["table"], "columns": ", ".join(f["columns"]),
                        "ref_table": f["ref_table"], "ref_columns": ", ".join(str(c) for c in f["ref_columns"]),
                        "n_columns": len(f["columns"]), "composite": len(f["columns"]) > 1, "problem": ""})
        for f in p["broken_fks"]:
            fks.append({"db_id": db, "table": f["table"], "columns": ", ".join(f["columns"]),
                        "ref_table": f["ref_table"], "ref_columns": ", ".join(str(c) for c in f["ref_columns"]),
                        "n_columns": len(f["columns"]), "composite": len(f["columns"]) > 1,
                        "problem": f["problem"]})
        for kind, key in (("혼합 타입", "mixed_type_columns"), ("CLOB(4000B 초과)", "clob_columns"),
                          ("NUL 문자", "nul_char_columns"), ("빈 문자열", "empty_string_columns"),
                          ("BLOB", "blob_columns"), ("전부 NULL(샘플)", "all_null_columns_in_sample")):
            for x in p[key]:
                risks.append({"db_id": db, "kind": kind, "target": x})
        for name, probs in p["awkward_identifiers"].items():
            risks.append({"db_id": db, "kind": "식별자: " + "/".join(probs), "target": name})
        for pair, n in p.get("fk_violations", {}).items():
            risks.append({"db_id": db, "kind": "FK 위반 행", "target": f"{pair} ({n}행)"})
        if p.get("fk_check_failed"):
            risks.append({"db_id": db, "kind": "FK 검사 불가", "target": "FK 선언이 깨져 foreign_key_check 실패"})
    sheets = {"DB요약": summary, "테이블": tables, "FK": fks, "Oracle위험": risks}
    if failed:
        sheets["실패"] = failed
    return sheets


def write_excel(sheets: dict[str, list[dict]], path: Path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        cols = list(dict.fromkeys(k for r in rows for k in r))   # 등장 순서 유지, 중복 제거
        ws.append(cols)
        for r in rows:
            ws.append([ILLEGAL.sub("", v) if isinstance(v, str) else v for v in (r.get(c) for c in cols)])
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDEBF7")
        for i, c in enumerate(cols, 1):
            width = max([len(str(c))] + [len(str(r.get(c, ""))) for r in rows[:200]])
            ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 60)
        ws.freeze_panes = "B2"
        if rows:
            ws.auto_filter.ref = ws.dimensions
    wb.save(path)


ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")   # 엑셀이 못 받는 제어 문자


def main():
    db_ids = list_db_ids()
    by_db = defaultdict(list)
    with open(TRAIN_JSON, encoding="utf-8") as f:
        for q in json.load(f):
            by_db[q["db_id"]].append(q)

    print(f"train_databases 의 sqlite {len(db_ids)}개 분석 (workers={WORKERS})", file=sys.stderr)
    profiles = profile_all(db_ids, by_db)
    sheets = build_sheets(profiles)
    write_excel(sheets, OUT_XLSX)
    print(f"저장: {OUT_XLSX}  (" + ", ".join(f"{k} {len(v)}행" for k, v in sheets.items()) + ")")


if __name__ == "__main__":
    main()
