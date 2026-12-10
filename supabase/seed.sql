-- VERIFY with --help on the worker machine. The final -- protects leading dashes.
insert into public.agents(slug,display_name,color,kind,argv_template,aliases,secret_names,output_parser,sort,auth_probe) values
('claude','Claude','#FF996F','cli','["claude","-p","--output-format","json","--permission-mode","acceptEdits","--allowedTools","Read,Edit,Write,Bash(python3 -m unittest:*)","--","{prompt}"]','{"claude","clawed","cloud code","claude code"}','{}','claude_json',10,'{auth,status}'),
('codex','Codex','#6BCEFF','cli','["codex","exec","--sandbox","workspace-write","--json","--","{prompt}"]','{"codex","code x","codecs"}','{}','jsonl_last',20,'{login,status}'),
('muse','Muse','#BC9BFF','http','[]','{"muse","muse code","mews","news"}','{MUSE_URL,MUSE_TOKEN}','raw',30,null),
('grok','Grok','#EAC966','http','[]','{"grok","grok build","grock","groc","grok cloud"}','{GROK_URL,GROK_TOKEN}','raw',40,null),
('webhook','Webhook','#58D7B6','webhook','[]','{"webhook","web hook"}','{WEBHOOK_URL}','raw',50,null),
('mock','Mock','#A8B5C8','mock','[]','{mock}','{}','raw',60,null)
on conflict(slug) do nothing;
-- Optional examples. Use Vault's UI for real values. Never commit them.
-- select vault.create_secret('https://example.invalid/tasks','MUSE_URL');
-- select vault.create_secret('replace-with-api-token','MUSE_TOKEN');
-- select vault.create_secret('https://example.invalid/hook','WEBHOOK_URL');
-- Copy the one-time result privately. Reapplying the seed preserves devices.
with key as materialized (select encode(extensions.gen_random_bytes(24),'hex') as value),
added as (insert into public.devices(name,key_hash)
 select 'pixel-watch',extensions.crypt(value,extensions.gen_salt('bf',10)) from key
 on conflict(name) do nothing returning name)
select name,value as one_time_device_key from added cross join key;
