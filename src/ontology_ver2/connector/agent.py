from langchain.tools import tool
from langgraph.prebuilt import create_react_agent

from ontology_ver2.connector.db import rdf_summary, run_ontology_sparql, run_rdf_sparql, run_sql
from ontology_ver2.connector.llm import get_llm

# 비교하는 세 조건 (kind)
#   "sql"    : SQL 로 Oracle DB 를 직접 검색
#   "sparql" : SPARQL 로 온톨로지(OWL 파일)를 검색해 스키마를 파악한 뒤, SQL 을 써서 Oracle DB 에서 가져온다
#   "rdf"    : SPARQL 을 써서 Oracle RDF 그래프(R2RML 뷰)에서 바로 데이터를 가져온다

SQL_BASE = (
    "You answer questions about an Oracle database by writing SQL in the Oracle dialect "
    "(not PostgreSQL or SQLite). Use the sql_query tool. Only SELECT statements, no trailing semicolon. "
    "Table and column names are case-sensitive: wrap every name in double quotes exactly as it is "
    "written (for example SELECT \"firstName\" FROM \"Master\"). The tables belong to the current "
    "schema, so do not add a schema prefix. Oracle has no LIMIT: use FETCH FIRST n ROWS ONLY. "
    "Use || to concatenate strings and TO_CHAR / TO_DATE for dates. "
    "If a query fails, read the error and fix it. Give a concise final answer that states every "
    "value the question asks for."
)

DISCOVER_PROMPT = (
    "\n\nYou do not know the tables yet. Discover the schema with queries on the data dictionary, "
    "for example SELECT table_name FROM user_tables, "
    "SELECT table_name, column_name, data_type FROM user_tab_columns WHERE table_name = '...', "
    "and user_constraints / user_cons_columns for primary and foreign keys."
)

ONTOLOGY_PROMPT = (
    "\n\nYou have an ontology of the database, searchable with the ontology_query tool "
    "(SPARQL SELECT). Work in exactly this order:\n"
    "STEP 1 - Search the ontology. Use ONLY ontology_query. Do NOT write or run any SQL yet. "
    "Find the classes, properties and relationships relevant to the question.\n"
    "STEP 2 - Only after the ontology search has returned the schema you need, write the SQL "
    "and run it with sql_query. The sql_query tool refuses to run until the ontology has been "
    "searched at least once, so never start with SQL.\n"
    "STEP 3 - Read the SQL result (fix the SQL if it failed) and give a concise final answer.\n\n"
    "About the ontology: every class and property has a prov:wasDerivedFrom value, 'table' for a "
    "class and 'table/column' for a property (an object property points to the foreign-key column). "
    "That value is the source table/column to use in SQL. Prefixes ont:, prov:, owl:, rdfs:, rdf:, "
    "xsd: are predefined. Useful queries:\n"
    "- all elements derived from a table: "
    "SELECT ?e ?src WHERE { ?e prov:wasDerivedFrom ?src . FILTER(CONTAINS(STR(?src), \"/<table name>\")) }\n"
    "- relationships between classes (foreign keys): "
    "SELECT ?p ?domain ?range WHERE { ?p a owl:ObjectProperty ; rdfs:domain ?domain ; rdfs:range ?range }\n"
    "- descriptions: SELECT ?e ?comment WHERE { ?e rdfs:comment ?comment } (add a FILTER on ?e).\n"
    "The ontology is only a guide to the schema; the data itself is in the database."
)

RDF_PROMPT = (
    "You answer questions about a database by writing SPARQL SELECT queries over a knowledge graph. "
    "The graph is a live view of an Oracle database defined by an R2RML mapping, so a SPARQL query "
    "returns the real data. Use the sparql_query tool and only the classes and properties in the "
    "vocabulary below. Prefixes ont:, rdf:, rdfs:, xsd:, owl: are predefined. "
    "Every row is an individual of a class (?s a ont:ClassName); read a value with its data property "
    "and follow a relationship with an object property. Only SELECT queries, and return only the "
    "variables the question asks for. If a query fails or returns nothing, read the error, check the "
    "vocabulary and fix the query. Give a concise final answer that states every value the question "
    "asks for."
)

PROMPTS = {
    "sql": SQL_BASE + DISCOVER_PROMPT,
    "sparql": SQL_BASE + ONTOLOGY_PROMPT,
    "rdf": RDF_PROMPT,
}
KINDS = tuple(PROMPTS)

# sparql 조건에서 "온톨로지 검색 후에만 SQL" 순서를 코드로도 지키게 하는 장치.
# 프롬프트만으로는 모델이 바로 SQL부터 쓸 수 있어서, 검색 전의 sql_query 호출은 거절한다.
# (필요 없으면 아래 _gate 관련 줄을 지우면 프롬프트만으로 동작한다.)
_gate = {"enabled": False, "searched": False}


def reset_gate():
    """질문 하나를 시작할 때마다 호출한다 (이전 질문의 검색 기록이 넘어가지 않게)."""
    _gate["searched"] = False


@tool
def sql_query(query: str) -> str:
    """Run a read-only Oracle SQL SELECT query and return the result rows."""
    if _gate["enabled"] and not _gate["searched"]:
        return ("ERROR: Search the ontology first. Call ontology_query (SPARQL) to find the "
                "relevant classes, properties and source tables/columns, then write the SQL.")
    return run_sql(query)


@tool
def ontology_query(query: str) -> str:
    """Search the database ontology with a SPARQL SELECT query. Use it to find classes,
    properties, relationships and their source table/column (prov:wasDerivedFrom)."""
    result = run_ontology_sparql(query)
    if not result.startswith("ERROR") and result != "(no results)":
        _gate["searched"] = True  # 스키마가 실제로 검색됐을 때만 SQL 을 허용
    return result


@tool
def sparql_query(query: str) -> str:
    """Run a SPARQL SELECT query over the knowledge graph (a live view of the database)
    and return the result rows."""
    return run_rdf_sparql(query)


def build_agent(kind: str, context: str = ""):
    if kind == "rdf":
        tools = [sparql_query]
        context = (context + "\n\n" if context else "") + rdf_summary()  # R2RML 에 있는 클래스·속성 목록
    elif kind == "sql":
        tools = [sql_query]
    elif kind == "sparql":
        # SPARQL 로 온톨로지를 검색해 스키마(테이블/컬럼)를 파악한 뒤, 그걸로 SQL 을 써서 DB 를 검색한다
        tools = [ontology_query, sql_query]
    else:
        raise ValueError(f"kind must be one of {KINDS}")
    _gate["enabled"] = kind == "sparql"
    reset_gate()
    prompt = PROMPTS[kind] + ("\n\n" + context if context else "")
    return create_react_agent(get_llm(), tools, prompt=prompt)
