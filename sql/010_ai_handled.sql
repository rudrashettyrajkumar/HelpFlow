-- v_funnel.ai_resolved now counts the chats that the AI handled without a person: it
-- replied at least once and nobody was asked to take over. The old definition also wanted
-- status 'resolved', which only a chat that a person took over can reach, so the
-- rate was always 0. A chat without any AI reply counts in `total` only.
--
-- Same columns and types as in 002. `create or replace` keeps the grants (007 revoked them)
-- but resets the options, so security_invoker is set here again.

begin;

create or replace view v_funnel with (security_invoker = true) as
select
  c.tenant_id,
  count(*)                                                              as total,
  count(*) filter (where c.ai_only)                                     as ai_resolved,
  count(*) filter (where c.escalated)                                   as escalated,
  count(*) filter (where c.status = 'resolved' and c.escalated)         as human_resolved,
  round(count(*) filter (where c.ai_only)::numeric / nullif(count(*), 0), 4)
                                                                        as deflection_rate
from (
  select
    tenant_id,
    status,
    escalated,
    not escalated and exists (
      select 1 from messages m where m.conversation_id = f.id and m.role = 'assistant'
    ) as ai_only
  from (
    select
      id, tenant_id, status,
      exists (select 1 from escalations es where es.conversation_id = conversations.id)
        as escalated
    from conversations
  ) f
) c
group by c.tenant_id;

commit;
