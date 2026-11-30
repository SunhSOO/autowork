import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {install, removeServer} from '../connectors/codex/setup-codex.mjs';

test('replacing the weeknote server keeps every other Codex setting',()=>{
 const before='model = "gpt-5"\n\n[mcp_servers.weeknote]\ncommand = "old"\n\n[mcp_servers.weeknote.env]\nWEEKNOTE_TOKEN = "old"\n\n[mcp_servers.other]\ncommand = "keep"\n';
 assert.equal(removeServer(before),'model = "gpt-5"\n\n[mcp_servers.other]\ncommand = "keep"');
 assert.equal(removeServer('[mcp_servers.weeknotes]\ncommand = "keep"'),'[mcp_servers.weeknotes]\ncommand = "keep"');
});

test('install copies the bridge, backs up config and registers the personal key',()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'codex-setup-'));
 const source=path.join(root,'download'),home=path.join(root,'.codex');
 fs.mkdirSync(source);fs.mkdirSync(home);
 fs.writeFileSync(path.join(source,'bridge.mjs'),'// bridge');
 fs.writeFileSync(path.join(source,'weeknote-settings.json'),JSON.stringify({url:'http://192.168.0.115:18765/',token:'secret"key'}));
 fs.writeFileSync(path.join(home,'config.toml'),'model = "gpt-5"\n[mcp_servers.weeknote]\ncommand = "old"\n');
 const result=install({home,source,command:'C:\\Program Files\\nodejs\\node.exe'});
 const config=fs.readFileSync(result.config,'utf8');
 assert.ok(fs.existsSync(result.backup)&&fs.readFileSync(result.backup,'utf8').includes('command = "old"'));
 assert.equal(fs.readFileSync(path.join(home,'weeknote','bridge.mjs'),'utf8'),'// bridge');
 assert.ok(config.startsWith('model = "gpt-5"'));
 assert.doesNotMatch(config,/command = "old"/);
 assert.match(config,/command = "C:\\\\Program Files\\\\nodejs\\\\node.exe"/);
 assert.match(config,/WEEKNOTE_URL = "http:\/\/192.168.0.115:18765"/);
 assert.match(config,/WEEKNOTE_TOKEN = "secret\\"key"/);
 assert.equal(config.match(/\[mcp_servers\.weeknote\]/g).length,1);
 fs.rmSync(root,{recursive:true,force:true});
});
