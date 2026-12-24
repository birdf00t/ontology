# ontology-ver2
Generates OWL ontologies and R2RML mappings from Oracle database schemas with an LLM, and benchmarks SQL, ontology-guided SQL, and SPARQL agents on question answering.

> Oracle DB 스키마에서 LLM으로 OWL 온톨로지와 R2RML 매핑을 생성하고, SQL / 온톨로지 기반 SQL / SPARQL 에이전트의 질의응답 성능을 비교하는 프로젝트입니다.

## Quickstart
Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), Oracle Database 12 or later, and an Anthropic API key. Place the BIRD train data at `input/data/train.json` and `input/data/train_databases/<db>/<db>.sqlite` (not included in this repository).

```bash
# 1. Install dependencies
uv sync

# 2. Create .env, then fill in ANTHROPIC_API_KEY and the ORACLE_* values
cp .env.example .env

# 3. Copy a SQLite database into Oracle and extract its questions
uv run input/sqlite_to_oracle.py convert hockey
uv run input/filter_by_db.py hockey

# 4. Load the included ontology and R2RML mapping into Oracle RDF
uv run python "src/ontology_ver2/gen ontology/save RDF oracle.py" --db hockey

# 5. Run the three agents on 3 questions and score the answers
uv run -m ontology_ver2.evaluate.main --db hockey --limit 3
```

To generate the ontology yourself, move or delete `output/hockey/hockey.owl` and `output/hockey/hockey.r2rml` (existing results are never overwritten), then run this instead of step 4:

```bash
uv run python "src/ontology_ver2/gen ontology/app.py" --config "src/ontology_ver2/gen ontology/config/hockey.yaml"
```

> **한글 설명**
>
> Python 3.12 이상, uv, Oracle Database 12 이상, Anthropic API 키가 필요합니다. BIRD train 데이터는 저장소에 포함되어 있지 않으므로 `input/data/train.json`과 `input/data/train_databases/<db>/<db>.sqlite` 위치에 직접 넣어야 합니다.
>
> 1. 의존성을 설치합니다.
> 2. `.env`를 만들고 `ANTHROPIC_API_KEY`와 `ORACLE_*` 값을 채웁니다.
> 3. SQLite DB를 Oracle로 옮기고, 해당 DB의 질문만 추출합니다.
> 4. 저장소에 포함된 온톨로지와 R2RML 매핑을 Oracle RDF에 적재합니다.
> 5. 세 가지 에이전트로 질문 3개를 풀고 채점합니다.
>
> 온톨로지를 직접 생성하려면 기존 `output/hockey/hockey.owl`과 `hockey.r2rml`을 옮기거나 삭제한 뒤(기존 결과는 덮어쓰지 않음), 4번 대신 `app.py`를 실행합니다. 생성이 끝나면 Oracle RDF 적재까지 자동으로 진행됩니다.

## Project Structure
```
.
├── input/                       # Data preparation
│   ├── data/                    # Database analysis script and its Excel result
│   ├── filter_by_db.py          # Extracts one database's questions from train.json
│   ├── sample_questions.py      # Samples questions by Spider difficulty
│   ├── sqlite_to_oracle.py      # Migrates SQLite to Oracle and verifies the data
│   └── sqlite_to_pg.py          # Migrates SQLite to PostgreSQL
├── output/                      # Generated ontologies (.owl) and mappings (.r2rml) per database
├── presentation/                # Benchmark results deck and the script that builds it
├── src/ontology_ver2/
│   ├── connector/               # Oracle connection, LLM client, query tools and agents
│   ├── evaluate/                # Runs agents, scores answers, merges results and draws charts
│   │   └── output/              # Evaluation spreadsheets and charts
│   └── gen ontology/            # Ontology generation pipeline
│       ├── config/              # Per-database YAML settings
│       ├── app.py               # Pipeline entry point (RIGOR)
│       ├── r2rml.py             # Generates and validates R2RML mappings
│       ├── check_ontology.py    # Checks schema coverage of the OWL and R2RML files
│       └── save RDF oracle.py   # Loads the OWL and R2RML files into Oracle RDF
├── .env.example                 # Environment variable template
├── pyproject.toml               # Project metadata and dependencies
└── uv.lock                      # Locked dependency versions
```

## References
- [RIGOR: Retrieval-Augmented Generation of Ontologies from Relational Databases](https://arxiv.org/abs/2506.01232): the algorithm implemented by the ontology generation pipeline (`gen ontology/app.py`)
- [BIRD](https://bird-bench.github.io): source of the benchmark databases, questions and gold SQL
- [Spider](https://github.com/taoyds/spider): question difficulty rules approximated in `input/sample_questions.py`
- [Oracle RDF Graph documentation](https://docs.oracle.com/en/database/oracle/oracle-database/26/rdfrm/book-index.html): RDF networks, RDF views and SPARQL queries in Oracle

## License
`src/ontology_ver2/gen ontology/` includes an [MIT License](src/ontology_ver2/gen%20ontology/LICENSE.txt), Copyright (c) 2026 Nadeen Fathallah.
