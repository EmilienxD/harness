-- Portable provider-independent interviews and immutable durable per-round submissions.
-- Preserves legacy provider:session aliases, confirmed historical deliveries, drafts, scenes,
-- assets, and archive/restore behavior without treating previews, copies or expired deliveries as consent.

alter table public.grill_sessions drop constraint grill_sessions_provider_check;
alter table public.grill_sessions
  alter column provider drop not null,
  alter column provider_session_id drop not null,
  add column display_provider text;

update public.grill_sessions
set display_provider = provider
where display_provider is null and provider is not null;

alter table public.grill_sessions
  add constraint grill_sessions_legacy_pair_check
    check ((provider is null) = (provider_session_id is null)),
  add constraint grill_sessions_provider_length_check
    check (provider is null or (char_length(btrim(provider)) > 0 and char_length(provider) <= 100)),
  add constraint grill_sessions_display_provider_check
    check (display_provider is null or (char_length(btrim(display_provider)) > 0 and char_length(display_provider) <= 100));

alter table public.grill_publications drop constraint grill_publications_provider_check;
alter table public.grill_publications
  alter column provider drop not null,
  alter column provider_session_id drop not null,
  add column interview_id uuid references public.grill_sessions(id),
  add column expected_round_id uuid,
  add column expected_submission_version integer;

alter table public.grill_publications
  add constraint grill_publications_identity_check
    check (interview_id is not null or (provider is not null and provider_session_id is not null)),
  add constraint grill_publications_precondition_check
    check (
      (expected_round_id is null and expected_submission_version is null)
      or (expected_round_id is not null and expected_submission_version is not null and expected_submission_version > 0)
    );

create unique index grill_publications_interview_idempotency_unique
  on public.grill_publications(interview_id, idempotency_key)
  where interview_id is not null;
create index grill_publications_interview_idx
  on public.grill_publications(interview_id)
  where interview_id is not null;

create table public.grill_round_submissions (
  id uuid primary key default gen_random_uuid(),
  round_id uuid not null references public.grill_rounds(id) on delete cascade,
  version integer not null check (version > 0),
  idempotency_key text not null check (char_length(btrim(idempotency_key)) > 0 and char_length(idempotency_key) <= 200),
  prompt text not null check (char_length(btrim(prompt)) > 0),
  answers jsonb not null default '[]'::jsonb,
  notes text,
  diagram_revisions jsonb not null default '{}'::jsonb,
  images jsonb not null default '[]'::jsonb,
  source text not null default 'board' check (source in ('board', 'legacy-delivery')),
  legacy_delivery_id uuid unique references public.grill_deliveries(id) on delete set null,
  created_at timestamptz not null default now(),
  unique (round_id, version),
  unique (round_id, idempotency_key)
);

create index grill_submissions_round_version_idx
  on public.grill_round_submissions(round_id, version desc);

alter table public.grill_round_submissions enable row level security;
revoke all on table public.grill_round_submissions from public, anon, authenticated;
grant select, insert, update, delete on table public.grill_round_submissions to service_role;

create function public.grill_preserve_submission() returns trigger
language plpgsql set search_path = public as $$
begin
  -- Allow only clearing legacy_delivery_id when a legacy delivery row is deleted during cleanup.
  if new.id is distinct from old.id
    or new.round_id is distinct from old.round_id
    or new.version is distinct from old.version
    or new.idempotency_key is distinct from old.idempotency_key
    or new.prompt is distinct from old.prompt
    or new.answers is distinct from old.answers
    or new.notes is distinct from old.notes
    or new.diagram_revisions is distinct from old.diagram_revisions
    or new.images is distinct from old.images
    or new.source is distinct from old.source
    or new.created_at is distinct from old.created_at
    or (new.legacy_delivery_id is distinct from old.legacy_delivery_id and new.legacy_delivery_id is not null)
  then
    raise exception 'immutable_submission';
  end if;
  return new;
end;
$$;
create trigger grill_submission_immutable
  before update on public.grill_round_submissions
  for each row execute function public.grill_preserve_submission();
revoke all on function public.grill_preserve_submission() from public, anon, authenticated;

create trigger grill_board_changed
  after insert or update or delete on public.grill_round_submissions
  for each row execute function public.grill_advance_board_clock();

create function public.grill_preserve_round_asset() returns trigger
language plpgsql set search_path = public as $$
begin
  raise exception 'immutable_round_asset';
end;
$$;
create trigger grill_round_asset_immutable
  before update on public.grill_round_assets
  for each row execute function public.grill_preserve_round_asset();
revoke all on function public.grill_preserve_round_asset() from public, anon, authenticated;

alter table public.grill_rounds
  add column latest_submission_id uuid references public.grill_round_submissions(id) on delete set null,
  add column latest_submission_version integer not null default 0 check (latest_submission_version >= 0),
  add column latest_submitted_at timestamptz;

-- Backfill confirmed historical submissions ONLY from terminal-acknowledged deliveries.
-- Unsent previews, copies, pending, claimed, failed and expired deliveries are never treated as consent.
with confirmed as (
  select
    d.id as delivery_id,
    s.round_id,
    s.prompt,
    s.diagram_revisions,
    s.images,
    coalesce(d.completed_at, d.created_at) as submitted_at,
    row_number() over (partition by s.round_id order by coalesce(d.completed_at, d.created_at), d.id) as version
  from public.grill_deliveries d
  join public.grill_prompt_snapshots s on s.id = d.prompt_snapshot_id
  where d.status = 'submitted-to-terminal'
    and char_length(btrim(s.prompt)) > 0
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
from confirmed;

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
where r.id = latest.round_id;

create or replace view public.grill_session_summaries with (security_invoker = true) as
select s.id, s.provider, s.provider_session_id, s.display_title, s.project_name, s.project_path,
       s.last_activity_at, s.finished_at, s.expires_at,
       r.id as active_round_id, r.number as active_round_number,
       coalesce(jsonb_array_length(r.payload->'questions'), 0) as question_count,
       (select count(*)::integer from public.grill_answer_drafts a
        where a.round_id = r.id and a.state = 'queued'
          and exists (select 1 from jsonb_array_elements(r.payload->'questions') q
                      where q->>'id' = a.question_id)) as answered_count,
       coalesce(s.display_provider, s.provider) as display_provider,
       r.latest_submission_id as active_submission_id,
       coalesce(r.latest_submission_version, 0) as active_submission_version,
       r.latest_submitted_at as active_submitted_at
from public.grill_sessions s
left join public.grill_rounds r on r.session_id = s.id and r.status = 'active';
revoke all on public.grill_session_summaries from public, anon, authenticated;
grant select on public.grill_session_summaries to service_role;

-- Keep legacy publication commit updating display_provider on first creation without breaking aliases.
create or replace function public.grill_commit_publication(
  target_publication uuid,
  target_title text,
  rewritten_payload jsonb,
  assets jsonb
) returns table(round_id uuid, round_number integer, session_id uuid)
language plpgsql security invoker set search_path = public as $$
declare
  publication public.grill_publications%rowtype;
  grill_session public.grill_sessions%rowtype;
  next_number integer;
  new_round uuid;
  asset jsonb;
begin
  select * into publication from public.grill_publications where id = target_publication for update;
  if not found then raise exception 'publication_not_found'; end if;
  if publication.status = 'committed' then
    return query select round.id, round.number, round.session_id from public.grill_rounds round where round.id = publication.committed_round_id;
    return;
  end if;
  if publication.status not in ('prepared', 'uploading') then raise exception 'publication_not_committable'; end if;

  insert into public.grill_sessions(provider, provider_session_id, display_provider, display_title, project_name, project_path)
  values (
    publication.provider,
    publication.provider_session_id,
    publication.provider,
    nullif(target_title, ''),
    nullif(publication.original_payload->'project'->>'name', ''),
    nullif(publication.original_payload->'project'->>'path', '')
  )
  on conflict (provider, provider_session_id) do update set
    display_provider = coalesce(public.grill_sessions.display_provider, excluded.display_provider),
    display_title = coalesce(nullif(excluded.display_title, ''), public.grill_sessions.display_title),
    project_name = coalesce(public.grill_sessions.project_name, nullif(excluded.project_name, '')),
    project_path = coalesce(public.grill_sessions.project_path, nullif(excluded.project_path, ''))
  returning * into grill_session;
  select session_row.* into grill_session
  from public.grill_sessions session_row
  where session_row.id = grill_session.id
  for update;

  select coalesce(max(round.number), 0) + 1 into next_number
  from public.grill_rounds round where round.session_id = grill_session.id;
  update public.grill_rounds set status = 'superseded'
  where public.grill_rounds.session_id = grill_session.id and status = 'active';
  insert into public.grill_rounds(session_id, number, schema_version, payload, status, committed_publication_id)
  values (grill_session.id, next_number, publication.schema_version, rewritten_payload, 'active', publication.id)
  returning id into new_round;

  for asset in select * from jsonb_array_elements(assets) loop
    insert into public.grill_round_assets(id, round_id, original_reference, object_path, media_type, byte_size, sha256)
    values ((asset->>'id')::uuid, new_round, asset->>'original_reference', asset->>'object_path', asset->>'media_type', (asset->>'byte_size')::bigint, asset->>'sha256');
  end loop;

  update public.grill_publications set status = 'committed', committed_round_id = new_round, updated_at = now() where id = publication.id;
  perform public.grill_touch_session(grill_session.id);
  return query select new_round, next_number, grill_session.id;
end;
$$;
revoke all on function public.grill_commit_publication(uuid, text, jsonb, jsonb) from public, anon, authenticated;
grant execute on function public.grill_commit_publication(uuid, text, jsonb, jsonb) to service_role;

-- Atomic explicit submission for an active round.
-- Lock order: grill_sessions -> grill_rounds (matches grill_commit_portable_publication to prevent deadlocks).
create function public.grill_submit_round(
  target_round uuid,
  target_idempotency_key text,
  target_prompt text,
  expected_drafts jsonb,
  expected_diagram_revisions jsonb,
  target_answers jsonb,
  target_notes text,
  target_images jsonb
) returns table(
  id uuid,
  round_id uuid,
  version integer,
  prompt text,
  answers jsonb,
  notes text,
  diagram_revisions jsonb,
  images jsonb,
  source text,
  created_at timestamptz,
  created boolean
)
language plpgsql security invoker set search_path = public as $$
declare
  v_session_id uuid;
  v_round public.grill_rounds%rowtype;
  v_existing public.grill_round_submissions%rowtype;
  v_created public.grill_round_submissions%rowtype;
  current_revisions jsonb;
  current_drafts jsonb;
  image_item jsonb;
  next_version integer;
begin
  select r.session_id into v_session_id from public.grill_rounds r where r.id = target_round;
  if not found then raise exception 'round_not_found'; end if;

  perform 1 from public.grill_sessions s where s.id = v_session_id for update;
  select * into v_round from public.grill_rounds r where r.id = target_round for update;
  if not found then raise exception 'round_not_found'; end if;

  select * into v_existing
  from public.grill_round_submissions sub
  where sub.round_id = target_round and sub.idempotency_key = target_idempotency_key;
  if found then
    if v_existing.prompt = target_prompt and v_existing.diagram_revisions = expected_diagram_revisions then
      return query select
        v_existing.id, v_existing.round_id, v_existing.version, v_existing.prompt, v_existing.answers,
        v_existing.notes, v_existing.diagram_revisions, v_existing.images, v_existing.source, v_existing.created_at, false;
      return;
    end if;
    raise exception 'idempotency_conflict';
  end if;

  if v_round.status <> 'active' then
    raise exception 'stale_round';
  end if;

  select coalesce(jsonb_object_agg(ds.question_id || '/' || ds.diagram_id, ds.revision), '{}'::jsonb)
  into current_revisions
  from public.grill_diagram_scenes ds
  where ds.round_id = target_round;
  if current_revisions <> expected_diagram_revisions then
    raise exception 'stale_diagrams';
  end if;

  select coalesce(
    jsonb_agg(
      jsonb_build_object(
        'question_id', a.question_id,
        'selected_option', a.selected_option,
        'note', a.note
      ) order by a.question_id
    ),
    '[]'::jsonb
  )
  into current_drafts
  from public.grill_answer_drafts a
  where a.round_id = target_round and a.state = 'queued';
  if current_drafts <> expected_drafts then
    raise exception 'stale_prompt';
  end if;

  for image_item in select * from jsonb_array_elements(target_images) loop
    if not exists (
      select 1 from public.grill_round_assets asset
      where asset.id = (image_item->>'asset_id')::uuid
        and asset.round_id = target_round
        and asset.question_id = image_item->>'question_id'
        and asset.diagram_id = image_item->>'diagram_id'
        and asset.scene_revision = image_item->>'scene_revision'
    ) then
      raise exception 'missing_diagram_asset';
    end if;
  end loop;

  next_version := v_round.latest_submission_version + 1;
  insert into public.grill_round_submissions (
    round_id, version, idempotency_key, prompt, answers, notes, diagram_revisions, images, source
  )
  values (
    target_round, next_version, target_idempotency_key, target_prompt, target_answers, target_notes,
    current_revisions, target_images, 'board'
  )
  returning * into v_created;

  update public.grill_rounds
  set latest_submission_id = v_created.id,
      latest_submission_version = next_version,
      latest_submitted_at = v_created.created_at
  where public.grill_rounds.id = target_round;

  perform public.grill_touch_session(v_round.session_id);

  return query select
    v_created.id, v_created.round_id, v_created.version, v_created.prompt, v_created.answers,
    v_created.notes, v_created.diagram_revisions, v_created.images, v_created.source, v_created.created_at, true;
end;
$$;
revoke all on function public.grill_submit_round(uuid, text, text, jsonb, jsonb, jsonb, text, jsonb) from public, anon, authenticated;
grant execute on function public.grill_submit_round(uuid, text, text, jsonb, jsonb, jsonb, text, jsonb) to service_role;

-- Atomic portable publication commit with predecessor round & submission version enforcement.
-- Lock order: grill_publications -> grill_sessions -> grill_rounds.
create function public.grill_commit_portable_publication(
  target_publication uuid,
  target_title text,
  target_provider text,
  rewritten_payload jsonb,
  assets jsonb
) returns table(round_id uuid, round_number integer, interview_id uuid)
language plpgsql security invoker set search_path = public as $$
declare
  publication public.grill_publications%rowtype;
  grill_session public.grill_sessions%rowtype;
  active_round public.grill_rounds%rowtype;
  has_any_round boolean;
  next_number integer;
  new_round uuid;
  asset jsonb;
begin
  select * into publication from public.grill_publications where id = target_publication for update;
  if not found then raise exception 'publication_not_found'; end if;
  if publication.interview_id is null then raise exception 'not_portable_publication'; end if;
  if publication.status = 'committed' then
    return query select round.id, round.number, round.session_id from public.grill_rounds round where round.id = publication.committed_round_id;
    return;
  end if;
  if publication.status not in ('prepared', 'uploading') then raise exception 'publication_not_committable'; end if;

  select * into grill_session from public.grill_sessions where id = publication.interview_id for update;
  if not found then raise exception 'interview_not_found'; end if;

  select * into active_round
  from public.grill_rounds
  where session_id = grill_session.id and status = 'active'
  for update;

  if publication.expected_round_id is null then
    select exists (select 1 from public.grill_rounds where session_id = grill_session.id) into has_any_round;
    if has_any_round then
      raise exception 'stale_predecessor'
        using detail = jsonb_build_object(
          'active_round_id', active_round.id,
          'active_round_number', active_round.number,
          'latest_submission_id', active_round.latest_submission_id,
          'latest_submission_version', coalesce(active_round.latest_submission_version, 0)
        )::text;
    end if;
  else
    if active_round.id is null or active_round.id <> publication.expected_round_id then
      raise exception 'stale_predecessor'
        using detail = jsonb_build_object(
          'active_round_id', active_round.id,
          'active_round_number', active_round.number,
          'latest_submission_id', active_round.latest_submission_id,
          'latest_submission_version', coalesce(active_round.latest_submission_version, 0)
        )::text;
    end if;
    if active_round.latest_submission_version <> publication.expected_submission_version then
      raise exception 'stale_submission_version'
        using detail = jsonb_build_object(
          'active_round_id', active_round.id,
          'active_round_number', active_round.number,
          'latest_submission_id', active_round.latest_submission_id,
          'latest_submission_version', active_round.latest_submission_version
        )::text;
    end if;
  end if;

  update public.grill_sessions
  set
    display_title = coalesce(nullif(btrim(target_title), ''), display_title),
    display_provider = coalesce(nullif(btrim(target_provider), ''), display_provider),
    project_name = coalesce(nullif(btrim(publication.original_payload->'project'->>'name'), ''), project_name),
    project_path = coalesce(nullif(btrim(publication.original_payload->'project'->>'path'), ''), project_path)
  where id = grill_session.id;

  select coalesce(max(round.number), 0) + 1 into next_number
  from public.grill_rounds round where round.session_id = grill_session.id;

  update public.grill_rounds set status = 'superseded'
  where public.grill_rounds.session_id = grill_session.id and status = 'active';

  insert into public.grill_rounds(session_id, number, schema_version, payload, status, committed_publication_id)
  values (grill_session.id, next_number, publication.schema_version, rewritten_payload, 'active', publication.id)
  returning id into new_round;

  for asset in select * from jsonb_array_elements(assets) loop
    insert into public.grill_round_assets(id, round_id, original_reference, object_path, media_type, byte_size, sha256)
    values ((asset->>'id')::uuid, new_round, asset->>'original_reference', asset->>'object_path', asset->>'media_type', (asset->>'byte_size')::bigint, asset->>'sha256');
  end loop;

  update public.grill_publications
  set status = 'committed', committed_round_id = new_round, updated_at = now()
  where id = publication.id;

  perform public.grill_touch_session(grill_session.id);
  return query select new_round, next_number, grill_session.id;
end;
$$;
revoke all on function public.grill_commit_portable_publication(uuid, text, text, jsonb, jsonb) from public, anon, authenticated;
grant execute on function public.grill_commit_portable_publication(uuid, text, text, jsonb, jsonb) to service_role;
