-- Retire legacy Grill presence, terminal delivery queues, and provider-coupled publication RPCs.
-- Preserves all historical interviews, rounds, legacy provider:session aliases, immutable submissions,
-- copy snapshots, diagram scenes, and private image/video assets.

-- 1. Backfill any confirmed legacy deliveries created during the cutover window before retiring grill_deliveries.
with pending_backfill as (
  select
    d.id as delivery_id,
    s.round_id,
    s.prompt,
    s.diagram_revisions,
    s.images,
    coalesce(d.completed_at, d.created_at) as submitted_at,
    coalesce((select max(existing.version) from public.grill_round_submissions existing where existing.round_id = s.round_id), 0)
      + row_number() over (partition by s.round_id order by coalesce(d.completed_at, d.created_at), d.id) as version
  from public.grill_deliveries d
  join public.grill_prompt_snapshots s on s.id = d.prompt_snapshot_id
  where d.status = 'submitted-to-terminal'
    and char_length(btrim(s.prompt)) > 0
    and not exists (
      select 1 from public.grill_round_submissions existing
      where existing.legacy_delivery_id = d.id
         or (existing.round_id = s.round_id and existing.idempotency_key = 'legacy-delivery:' || d.id::text)
    )
)
insert into public.grill_round_submissions (
  round_id, version, idempotency_key, prompt, answers, notes, diagram_revisions, images, source, legacy_delivery_id, created_at
)
select
  round_id,
  version,
  'legacy-delivery:' || delivery_id::text,
  prompt,
  '[]'::jsonb,
  null,
  diagram_revisions,
  images,
  'legacy-delivery',
  delivery_id,
  submitted_at
from pending_backfill;

update public.grill_rounds r
set
  latest_submission_id = latest.id,
  latest_submission_version = latest.version,
  latest_submitted_at = latest.created_at
from (
  select distinct on (round_id) id, round_id, version, created_at
  from public.grill_round_submissions
  order by round_id, version desc
) latest
where r.id = latest.round_id
  and (r.latest_submission_version < latest.version or r.latest_submission_id is distinct from latest.id);

-- 2. Detach legacy_delivery_id FK while preserving the UUID value as historical evidence on immutable submissions.
alter table public.grill_round_submissions
  drop constraint if exists grill_round_submissions_legacy_delivery_id_fkey;

create or replace function public.grill_preserve_submission() returns trigger
language plpgsql set search_path = public as $$
begin
  raise exception 'immutable_submission';
end;
$$;
revoke all on function public.grill_preserve_submission() from public, anon, authenticated;

-- 3. Remove ephemeral presence, terminal delivery queues, and legacy relay/publication RPCs.
drop function if exists public.grill_sync(jsonb, boolean);
drop function if exists public.grill_claim_deliveries(text, jsonb, boolean);
drop function if exists public.grill_claim_deliveries(text, jsonb);
drop function if exists public.grill_commit_publication(uuid, text, jsonb, jsonb);
drop table if exists public.grill_deliveries;
drop table if exists public.grill_aboard_presence;

-- 4. Poll only the board content clock; no presence tracking remains.
create or replace function public.grill_board_changes()
returns jsonb language sql stable security invoker set search_path = public as $$
  select jsonb_build_object(
    'content', (select revision::text from public.grill_board_clock where singleton)
  );
$$;
revoke all on function public.grill_board_changes() from public, anon, authenticated;
grant execute on function public.grill_board_changes() to service_role;
