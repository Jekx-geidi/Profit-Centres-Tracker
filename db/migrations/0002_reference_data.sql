-- 0002 Reference data: legal entities, cost centres, Business Unit mappings,
-- source account → entity. All start empty; nothing real is seeded.

begin;
select profit_centres.begin_migration('0002', 'reference data');

create table profit_centres.legal_entities (
  id           uuid primary key default gen_random_uuid(),
  name         text not null unique check (length(trim(name)) > 0),
  status       text not null default 'proposed' check (status in ('proposed', 'confirmed', 'retired')),
  confirmed_by text,
  evidence     text,
  created_by   text not null default profit_centres.current_actor(),
  created_at   timestamptz not null default now(),
  check (status = 'proposed' or (confirmed_by is not null and evidence is not null))
);

-- A pointer to a centre defined elsewhere. GEIDIMCP-48: no list of cost centres may
-- exist outside Xero/Omega/the model, so every row names its authority and reference.
create table profit_centres.cost_centres (
  id                uuid primary key default gen_random_uuid(),
  code              text not null unique check (code ~ '^[A-Z0-9][A-Z0-9_-]{1,39}$'),
  name              text not null,
  centre_type       text not null check (centre_type in ('profit', 'cost', 'shared')),
  legal_entity_id   uuid references profit_centres.legal_entities (id),  -- null = shared across entities
  authority         text not null check (authority in ('omega', 'xero_tracking')),
  authority_ref     text not null check (length(trim(authority_ref)) > 0),
  status            text not null default 'proposed' check (status in ('proposed', 'approved', 'retired')),
  effective_from    date not null,
  effective_to      date,
  approved_by       text,
  approval_evidence text,
  created_by        text not null default profit_centres.current_actor(),
  created_at        timestamptz not null default now(),
  unique (authority, authority_ref),
  check (effective_to is null or effective_to >= effective_from),
  check (status <> 'approved' or (approved_by is not null and approval_evidence is not null))
);
comment on table profit_centres.cost_centres is
  'Pointers to centres defined in Omega or Xero tracking (GEIDIMCP-48). Not an authority. No real centre is seeded.';

-- Mirrors registers/business_unit_mappings.csv. The source (Fiscus) keeps its own
-- Business Unit list; only approved rows are applied; "Unknown" is never mapped.
create table profit_centres.business_unit_mappings (
  id                   uuid primary key default gen_random_uuid(),
  source_system        text not null,
  source_business_unit text not null check (length(trim(source_business_unit)) > 0),
  cost_centre_id       uuid references profit_centres.cost_centres (id),
  effective_from       date not null,
  effective_to         date,
  status               text not null check (status in ('proposed', 'approved', 'rejected')),
  evidence             text,
  approved_by          text,
  created_by           text not null default profit_centres.current_actor(),
  created_at           timestamptz not null default now(),
  check (effective_to is null or effective_to >= effective_from),
  check (lower(trim(source_business_unit)) <> 'unknown' or status = 'rejected'),
  check (status = 'rejected' or cost_centre_id is not null),
  check (status <> 'approved' or (evidence is not null and approved_by is not null))
);

-- Two approved (or two proposed) mappings for one Business Unit may not overlap.
create function profit_centres.check_mapping_overlap() returns trigger
language plpgsql as $$
begin
  if new.status in ('approved', 'proposed') then
    perform profit_centres.assert_no_overlap('business_unit_mappings',
      new.status || '|' || new.source_system || '|' || lower(new.source_business_unit),
      'status || ''|'' || source_system || ''|'' || lower(source_business_unit)',
      new.id, new.effective_from, new.effective_to);
  end if;
  return new;
end $$;
create trigger business_unit_mappings_no_overlap before insert or update on profit_centres.business_unit_mappings
  for each row execute function profit_centres.check_mapping_overlap();

-- Which legal entity owns a source account (e.g. a Fiscus/Wise balance). Finance confirms;
-- never inferred from the label. The label can contain a person's name: see RLS in 0007.
create table profit_centres.source_account_entities (
  id              uuid primary key default gen_random_uuid(),
  source_system   text not null,
  account_ref     text not null,
  legal_entity_id uuid not null references profit_centres.legal_entities (id),
  effective_from  date not null,
  effective_to    date,
  evidence        text not null,
  approved_by     text not null,
  created_by      text not null default profit_centres.current_actor(),
  created_at      timestamptz not null default now(),
  check (effective_to is null or effective_to >= effective_from)
);

create function profit_centres.check_account_entity_overlap() returns trigger
language plpgsql as $$
begin
  perform profit_centres.assert_no_overlap('source_account_entities', new.source_system || '|' || new.account_ref,
    'source_system || ''|'' || account_ref', new.id, new.effective_from, new.effective_to);
  return new;
end $$;
create trigger source_account_entities_no_overlap before insert or update on profit_centres.source_account_entities
  for each row execute function profit_centres.check_account_entity_overlap();

commit;
