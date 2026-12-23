"""공통 헬퍼: 접속 정보 검증, 쿼리 결과 포맷팅 (oracle.py가 씀), 온톨로지/R2RML 파일 읽기 (load_graph)."""
import os
import sys
from pathlib import Path

from rdflib import Graph


def require_env(name: str) -> str:
    """환경변수가 없거나 빈 문자열이면 바로 에러를 내고 멈춘다 (.env에 값을 채워야 통과)."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"환경변수 {name}가 비어 있습니다. .env에 값을 채워주세요.")
    return value


def format_result(cols, rows) -> str:
    """쿼리 결과(컬럼명, 행 목록)를 탭으로 구분된 문자열로 만든다."""
    return "\t".join(cols) + "\n" + "\n".join("\t".join(map(str, r)) for r in rows)


def load_graph(source: Graph | Path | str) -> Graph:
    """OWL(RDF/XML) 또는 R2RML(Turtle) 파일을 rdflib Graph 로 읽는다. 형식은 파일 앞부분과 확장자로 판단한다. Graph 를 주면 그대로 돌려준다."""
    if isinstance(source, Graph):
        return source
    path = Path(source)
    with path.open("rb") as stream:
        header = stream.read(512).lstrip(b"\xef\xbb\xbf \r\n\t")
    if header.startswith((b"<?xml", b"<rdf:RDF")) or path.suffix.lower() in {".xml", ".rdf"}:
        rdf_format = "xml"
    else:
        rdf_format = "turtle"
    return Graph().parse(path, format=rdf_format)


def apply_cli_env(argv=None):
    """명령줄의 --db / --user / --password 를 환경변수(DB_NAME / ORACLE_USER / ORACLE_PASSWORD)로 넣고, 나머지 인자를 돌려준다.

    connector.db 는 import 할 때 DB_NAME 을 읽으므로 그보다 먼저 불러야 한다. 옵션이 .env 보다 우선한다.
    --user 만 주면 비밀번호를 입력창으로 묻는다 (.env 의 다른 DB 비밀번호로 대신하지 않는다)."""
    import argparse
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--db")
    ap.add_argument("--user")
    ap.add_argument("--password")
    a, rest = ap.parse_known_args(sys.argv[1:] if argv is None else argv)
    if a.db:
        os.environ["DB_NAME"] = a.db
    if a.user:
        import getpass
        os.environ["ORACLE_USER"] = a.user
        os.environ["ORACLE_PASSWORD"] = a.password or getpass.getpass(f"Oracle 비밀번호 ({a.user}): ")
        os.environ.pop("ORACLE_RDF_USER", None)
        os.environ.pop("ORACLE_RDF_PASSWORD", None)
    elif a.password:
        os.environ["ORACLE_PASSWORD"] = a.password
    return rest
