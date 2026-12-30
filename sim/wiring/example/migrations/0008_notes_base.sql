create schema notes;
create table notes.notes (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams,
  product_id bigint not null references catalog.products,
  words text not null check (words <> '')
);
create index notes_product on notes.notes (team_id, product_id);
call core.team_table('notes.notes', 'insert');
grant usage on schema notes to eqe_g_team, eqe_g_all;
