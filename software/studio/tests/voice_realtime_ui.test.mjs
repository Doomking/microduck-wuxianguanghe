import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

// 保存必须带上原条目的 id，否则后端每次都新建一条连接（「保存」变「新建」）。
const source = (await readFile(new URL('../web/settings-voice-realtime.js', import.meta.url), 'utf8'))
  .replace(/^import .*;\r?\n/gm, '').replace('export function VoiceRealtimeSettings', 'function VoiceRealtimeSettings');

const connection = id => ({ id, revision: 1, name: '千问实时语音', provider: 'qwen_omni_realtime',
  base_url: 'wss://dashscope.aliyuncs.com/api-ws/v1/realtime', model: 'qwen3.8-omni-flash-realtime',
  auth_mode: 'bearer', system_prompt: '', voice: 'Tina', mode: 'vad', wake_enabled: true, wake_word: '鸭鸭',
  wake_sensitivity: 0.6, idle_close_s: 30, pad_active_window_s: 1.0, fixed_phrase: true,
  denoise: 'high', gate: 'vad', key_configured: true, missing: [], ready: true });

function harness(api) {
  const slots = [], effects = [], mounted = new Set();
  let cursor = 0, buttons = {}, output;
  const html = (strings, ...values) => {
    for (let index = 0; index < values.length; index++) {
      if (typeof values[index] !== 'function' || !/onClick=$/.test(strings[index])) continue;
      const label = strings[index + 1].replace(/^>/, '').split('<')[0].trim();
      buttons[label] = values[index];
    }
    return { strings, values };
  };
  const context = vm.createContext({
    html, document: { getElementById: () => true },
    useState(initial) { const index = cursor++; if (!(index in slots)) slots[index] = typeof initial === 'function' ? initial() : initial;
      return [slots[index], value => { slots[index] = typeof value === 'function' ? value(slots[index]) : value; }]; },
    useRef(initial) { const index = cursor++; return slots[index] ||= { current: initial }; },
    useEffect(effect) { const index = cursor++; if (!mounted.has(index)) { mounted.add(index); effects.push(effect); } },
  });
  vm.runInContext(source + '\nthis.Component=VoiceRealtimeSettings;', context);
  const render = () => { cursor = 0; buttons = {}; output = context.Component({ api }); while (effects.length) effects.shift()(); };
  const settle = async () => { await new Promise(setImmediate); render(); };
  return { render, settle, buttons: () => buttons };
}

test('选中的旧连接保存时带回原 id，不再新建', async () => {
  const calls = [];
  const api = async (_path, body) => {
    calls.push(body);
    if (!body) return { ok: true, connections: [connection('a'.repeat(24))], current_id: 'a'.repeat(24) };
    return { ok: true, connections: [connection('a'.repeat(24))], current_id: 'a'.repeat(24), saved_id: 'a'.repeat(24) };
  };
  const ui = harness(api);
  ui.render(); await ui.settle();
  ui.buttons()['保存'](); await ui.settle();
  const save = calls.find(body => body?.op === 'save');
  assert.equal(save.connection.id, 'a'.repeat(24));
});

test('新建保存用 id:null；保存后同一草稿再保存走更新', async () => {
  const calls = [], created = connection('b'.repeat(24));
  const api = async (_path, body) => {
    calls.push(body);
    if (!body) return { ok: true, connections: [], current_id: null };
    return { ok: true, connections: [created], current_id: created.id, saved_id: created.id };
  };
  const ui = harness(api);
  ui.render(); await ui.settle();
  ui.buttons()['保存'](); await ui.settle();
  ui.buttons()['保存'](); await ui.settle();
  const saves = calls.filter(body => body?.op === 'save');
  assert.equal(saves.length, 2);
  assert.equal(saves[0].connection.id, null);
  assert.equal(saves[1].connection.id, created.id);
});
