-- Every chunk names the model that made its vector (`embed_model`), and a search compares
-- only vectors of one model: scores between two models mean nothing. All vectors now have
-- 384 dimensions, the size of the local model (backend/utils/local_embeddings.py).
--
-- Vectors of the old size cannot be converted. Any that exist are removed, and their pages
-- are marked for a new crawl. Applying this file again changes nothing.

begin;

do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = current_schema() and table_name = 'chunks' and column_name = 'embed_model'
  ) then
    return;
  end if;
  update sources set status = 'error', chunk_count = 0, error = 'Please add this page again.'
    where id in (select source_id from chunks);
  delete from chunks;
  alter table chunks add column embed_model text not null;
  alter table chunks alter column embedding type vector(384);
end $$;

drop index if exists idx_chunks_tenant;
create index if not exists idx_chunks_tenant_model on chunks(tenant_id, embed_model);

commit;
