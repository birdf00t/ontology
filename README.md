uv sync

data 폴더 : Db 변환, 데이터 정제

src/ontlogy_ver2/connector : DB 커넥터, LLM 객체 생성 
src/ontlogy_ver2/gen ontology : 온톨로지 생성 저장 파이프라인

오라클 12 이상 사용
https://docs.oracle.com/en/database/oracle/oracle-database/26/rdfrm/book-index.html

bird 훈련 데이터셋에서 벤치마킹용 DB 선택 기준
테이블 수, 외래키 수, 복합 FK수

테이블, 외래키 수 기준 top2 : works_cycles, mondial_geo
복합 외래키 수 기준 top2: hockey, mondial_geo
기존 데이터 top2: synthea, movie_3

