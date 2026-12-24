import { html, useEffect, useRef, useState } from './vendor/preact-htm.module.js';
const CSS = `.vr-settings{padding:18px 20px;min-width:0}.vr-settings h2{margin:0 0 8px;font-size:20px}.vr-settings p{font-size:13px;line-height:1.65;color:var(--text-2);margin:8px 0}.vr-settings .vr-fields{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:14px 0}.vr-settings label{display:flex;flex-direction:column;gap:5px;font-size:13px;min-width:0}.vr-settings input,.vr-settings select,.vr-settings textarea{width:100%;min-width:0;box-sizing:border-box;border:1px solid var(--line,#d2d2d7);border-radius:9px;background:var(--surface,#fff);color:inherit;padding:9px;font:inherit}.vr-settings .vr-wide{grid-column:1/-1}.vr-settings .vr-check{flex-direction:row;align-items:center}.vr-settings .vr-check input{width:auto}.vr-settings .btn{border:0;border-radius:999px;padding:9px 15px;min-height:38px;font:inherit;font-size:14px;background:#e9e9ee;color:#242428;cursor:pointer}.vr-settings .btn.primary{background:#007aff;color:#fff}.vr-settings .btn:disabled{opacity:.4;cursor:default}.vr-actions{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.vr-settings [role=alert]{color:var(--red,#b42318)}.vr-settings .vr-note{font-size:13px;color:var(--text-2)}@media(max-width:480px){.vr-settings{padding:16px 12px}.vr-settings .vr-fields{grid-template-columns:1fr}}`;
if (!document.getElementById('vr-settings-css')) {
  const style = document.createElement('style'); style.id = 'vr-settings-css'; style.textContent = CSS; document.head.appendChild(style);
}
// provider 选协议方言：千问预填 / 通用 Realtime 兼容（地址Key模型自由）/ 豆包 RTC。
const PROVIDERS = [['qwen_omni_realtime', '千问 Qwen-Omni-Realtime'], ['openai_realtime_compatible', '通用 Realtime 兼容（任意服务）'], ['doubao_seeduplex', '豆包 Seeduplex（备选）']];
const QWEN_WSS = 'wss://dashscope.aliyuncs.com/api-ws/v1/realtime';
const blank = () => ({ id: null, name: '', provider: 'qwen_omni_realtime', base_url: QWEN_WSS, model: '', auth_mode: 'bearer',
  api_key: '', system_prompt: '', voice: 'Tina', mode: 'vad', wake_enabled: true, wake_word: '鸭鸭',
  wake_sensitivity: 0.6, idle_close_s: 30, pad_active_window_s: 1.0, fixed_phrase: true, denoise: 'high', gate: 'vad' });
// 只取合法配置字段；_public 附带的 key_configured/missing/ready 不能进表单（后端校验会拒）。
const FIELD_KEYS = ['name','provider','base_url','model','auth_mode','system_prompt','voice','mode',
  'wake_enabled','wake_word','wake_sensitivity','idle_close_s','pad_active_window_s','fixed_phrase','denoise','gate'];
// id 必须跟着草稿一起回传：后端凭它更新原条目，不带就是新建（以前每次保存都变成新建）。
const draftFrom = c => { const b = blank(); if (c) { b.id = c.id; for (const k of FIELD_KEYS) if (c[k] !== undefined) b[k] = c[k]; } b.api_key = ''; return b; };

// 端到端语音配置节：CRUD 走 /api/voice-realtime；密钥留空＝保持原值；保存不联系提供商。
export function VoiceRealtimeSettings({ api }) {
  const [data, setData] = useState(null), [form, setForm] = useState(blank());
  const [selected, setSelected] = useState(''), [busy, setBusy] = useState(false);
  const [error, setError] = useState(''), [notice, setNotice] = useState('');
  const alive = useRef(false), pending = useRef(false);
  const apply = (response, id) => { setData(response); setSelected(id || ''); setForm(draftFrom(response.connections.find(i => i.id === id))); };
  const run = async (body, done) => {
    if (pending.current) return; pending.current = true; setBusy(true); setError('');
    try {
      const response = await api('/api/voice-realtime', body);
      if (!alive.current) return;
      if (!response.ok) { setError(response.error || '语音设置请求未完成'); return; }
      done(response);
    } catch { if (alive.current) setError('网页连接中断，请重试'); }
    finally { pending.current = false; if (alive.current) setBusy(false); }
  };
  useEffect(() => { alive.current = true; run(undefined, r => apply(r, r.current_id)); return () => { alive.current = false; }; }, []);
  const saved = data?.connections.find(i => i.id === selected);
  const edit = (k, v) => { setForm({ ...form, [k]: v }); setError(''); };
  const choose = id => { setSelected(id); setForm(draftFrom(data.connections.find(i => i.id === id))); setError(''); setNotice(''); };
  const save = () => run({ op: 'save', connection: form }, r => { apply(r, r.saved_id); setNotice('已保存；保存不会联系提供商'); });
  const select = () => run({ op: 'select', id: selected }, r => { apply(r, selected); setNotice('已设为当前语音连接'); });
  const remove = () => run({ op: 'delete', id: selected }, r => { apply(r, ''); setNotice('连接已删除'); });
  const num = (k, v) => edit(k, v === '' ? '' : Number(v));
  return html`<div class="board vr-settings">
    <h2>端到端语音</h2>
    <p>原生语音对话（音频进音频出）＋语音控制＋图像识别。模型命中运动工具时执行动作并用固定短语反馈，对话才自由回复。密钥只存本机、不进镜像。</p>
    <div class="vr-actions">
      <select value=${selected} onChange=${e => choose(e.target.value)} disabled=${busy}>
        <option value="">＋ 新建连接</option>
        ${(data?.connections || []).map(c => html`<option value=${c.id}>${c.name || c.id}${c.id === data.current_id ? '（当前）' : ''}</option>`)}
      </select>
    </div>
    <div class="vr-fields">
      <label>连接名称<input value=${form.name} onInput=${e => edit('name', e.target.value)} placeholder="我的千问语音" /></label>
      <label>提供商<select value=${form.provider} onChange=${e => edit('provider', e.target.value)}>${PROVIDERS.map(([v, t]) => html`<option value=${v}>${t}</option>`)}</select></label>
      <label class="vr-wide">WSS 地址<input value=${form.base_url} onInput=${e => edit('base_url', e.target.value)} placeholder=${QWEN_WSS} /></label>
      <label>模型 ID<input value=${form.model} onInput=${e => edit('model', e.target.value)} placeholder="qwen3.8-omni-flash-realtime" /></label>
      <label>音色<input value=${form.voice} onInput=${e => edit('voice', e.target.value)} placeholder="Tina" /></label>
      <label class="vr-wide">API Key<input type="password" value=${form.api_key} onInput=${e => edit('api_key', e.target.value)} placeholder=${saved?.key_configured ? '已配置（留空保持不变）' : '必填'} /></label>
      <label class="vr-wide">系统 Prompt<textarea rows="3" value=${form.system_prompt} onInput=${e => edit('system_prompt', e.target.value)} placeholder="你是无限光河的鸭子，简洁友好。卸力/关机前必须先口头确认。"></textarea></label>
      <label>对话模式<select value=${form.mode} onChange=${e => edit('mode', e.target.value)}><option value="vad">VAD 连续（默认）</option><option value="manual">Manual 按键</option></select></label>
      <label>麦克风降噪<select value=${form.denoise} onChange=${e => edit('denoise', e.target.value)}><option value="off">关</option><option value="low">低</option><option value="moderate">中</option><option value="high">高（默认）</option><option value="very-high">极高</option></select></label>
      <label>会话门控<select value=${form.gate} onChange=${e => edit('gate', e.target.value)}><option value="vad">人声检测（默认，省额度）</option><option value="wake">本地唤醒词</option><option value="none">常听（费额度）</option></select></label>
      <label>唤醒词<input value=${form.wake_word} onInput=${e => edit('wake_word', e.target.value)} placeholder="鸭鸭" /></label>
      <label>唤醒灵敏度（0~1）<input type="number" step="0.05" min="0" max="1" value=${form.wake_sensitivity} onInput=${e => num('wake_sensitivity', e.target.value)} /></label>
      <label>空闲关闭（秒）<input type="number" min="5" max="600" value=${form.idle_close_s} onInput=${e => num('idle_close_s', e.target.value)} /></label>
      <label>手柄活跃窗口（秒）<input type="number" step="0.1" min="0.2" max="5" value=${form.pad_active_window_s} onInput=${e => num('pad_active_window_s', e.target.value)} /></label>
      <label class="vr-check"><input type="checkbox" checked=${form.wake_enabled} onChange=${e => edit('wake_enabled', e.target.checked)} />启用本地唤醒词</label>
      <label class="vr-check"><input type="checkbox" checked=${form.fixed_phrase} onChange=${e => edit('fixed_phrase', e.target.checked)} />运动指令用固定短语反馈</label>
    </div>
    <div class="vr-actions">
      <button class="btn primary" disabled=${busy} onClick=${save}>保存</button>
      <button class="btn" disabled=${busy || !saved?.ready} onClick=${select}>设为当前</button>
      <button class="btn" disabled=${busy || !selected} onClick=${remove}>删除</button>
    </div>
    ${error && html`<p role="alert">${error}</p>`}
    ${notice && html`<p class="vr-note">${notice}</p>`}
    ${saved && !saved.ready && html`<p class="vr-note">还需补齐：${(saved.missing || []).join('、')}</p>`}
  </div>`;
}
