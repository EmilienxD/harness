do $$
declare
  table_name text;
  changes jsonb;
begin
  foreach table_name in array array[
    'grill_sessions', 'grill_publications', 'grill_rounds', 'grill_round_assets',
    'grill_answer_drafts', 'grill_prompt_snapshots', 'grill_diagram_scenes', 'grill_round_submissions'
  ] loop
    if not (select relrowsecurity from pg_class where oid = format('public.%I', table_name)::regclass) then
      raise exception 'RLS is disabled for %', table_name;
    end if;
    if has_table_privilege('anon', format('public.%I', table_name), 'select')
      or has_table_privilege('authenticated', format('public.%I', table_name), 'select') then
      raise exception 'Direct client read access is enabled for %', table_name;
    end if;
  end loop;
  if to_regclass('public.grill_aboard_presence') is not null or to_regclass('public.grill_deliveries') is not null then
    raise exception 'Retired relay tables must not exist';
  end if;
  if exists (
    select 1 from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'public'
      and p.proname in ('grill_sync', 'grill_claim_deliveries', 'grill_commit_publication')
  ) then
    raise exception 'Retired relay RPCs must not exist';
  end if;
  if not exists (select 1 from storage.buckets where id = 'grill-assets' and public = false) then
    raise exception 'grill-assets must exist and remain private';
  end if;
  if not exists (
    select 1 from storage.buckets where id = 'grill-assets'
      and file_size_limit = 20971520
      and allowed_mime_types @> array['video/mp4', 'video/webm']::text[]
  ) then
    raise exception 'grill-assets needs the video asset migration';
  end if;
  if not exists (select 1 from information_schema.columns col where col.table_schema = 'public' and col.table_name = 'grill_prompt_snapshots' and column_name = 'diagram_revisions')
    or not exists (select 1 from information_schema.columns col where col.table_schema = 'public' and col.table_name = 'grill_round_assets' and column_name = 'scene_revision')
    or not exists (select 1 from pg_trigger where tgname = 'grill_diagram_baseline' and not tgisinternal) then
    raise exception 'Editable diagrams need the scene and snapshot migration';
  end if;
  if not exists (select 1 from information_schema.columns col where col.table_schema = 'public' and col.table_name = 'grill_sessions' and column_name = 'display_provider')
    or not exists (select 1 from information_schema.columns col where col.table_schema = 'public' and col.table_name = 'grill_rounds' and column_name = 'latest_submission_version')
    or not exists (select 1 from information_schema.columns col where col.table_schema = 'public' and col.table_name = 'grill_publications' and column_name = 'interview_id')
    or not exists (select 1 from pg_trigger where tgname = 'grill_submission_immutable' and not tgisinternal)
    or not exists (select 1 from pg_trigger where tgname = 'grill_round_asset_immutable' and not tgisinternal) then
    raise exception 'Portable interviews and durable submissions migration is missing';
  end if;
  changes := public.grill_board_changes();
  if not (changes ? 'content') or (changes ? 'presence') then
    raise exception 'grill_board_changes must report content only without presence';
  end if;
end $$;

select public.grill_touch_session(gen_random_uuid());
