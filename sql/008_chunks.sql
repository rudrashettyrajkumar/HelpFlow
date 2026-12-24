-- Chunk vectors for VECTOR_STORE=pgvector (backend/utils/vector_store.py). Unused, and
-- empty, when the vectors are in Qdrant.
--
-- There is no index on `embedding` on purpose: every search filters by tenant first, and
-- comparing a few hundred rows exactly is fast and misses nothing. For tenants with many
-- thousands of chunks, add an HNSW index (`vector` allows up to 2000 dimensions there).

begin;

create extension if not exists vector;

create table if not exists chunks (
  id          uuid primary key,
  tenant_id   uuid not null references tenants(id) on delete cascade,
  source_id   uuid not null references sources(id) on delete cascade,
  source_url  text not null,
  page_title  text not null,
  chunk_index int not null,
  text        text not null,
  created_at  double precision not null,   -- unix seconds, as in Qdrant
  embedding   vector(768) not null
);

create index if not exists idx_chunks_tenant on chunks(tenant_id);
create index if not exists idx_chunks_source on chunks(source_id);

-- Same rule as every other table (002, 007): no browser role reads it.
alter table chunks enable row level security;
revoke all on chunks from anon;

commit;
