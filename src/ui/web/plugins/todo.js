// To-dos plugin page: action items from every processed meeting, with done state,
// and a Suggested tab listing pending Proposals across meetings (js/outbox.js).
// Loaded by js/plugin-host.js after the core scripts; shares their global scope.

registerView('todo', {onShow: renderTodoView});

let todoTab = 'open';
const todoSelected = new Set();

function todoRecordingTitle(item){
  const rec = Array.isArray(data?.recordings) ? data.recordings.find(r => r.id === item.recording_id) : null;
  const label = rec?.title || item.recording_title || '';
  if(label && label !== item.recording_id) return label;
  return 'Untitled meeting';
}

function todoRow(item){
  const title = todoRecordingTitle(item);
  return `<div class="session-row todo-row${item.done ? ' todo-done' : ''}" style="grid-template-columns:auto auto 1fr auto">
    <input type="checkbox" data-todo-select="${esc(item.id)}"${todoSelected.has(item.id) ? ' checked' : ''} aria-label="Select" title="Select to send">
    <input type="checkbox" data-track="tick_todo" data-todo-id="${esc(item.id)}"${item.done ? ' checked' : ''} aria-label="Mark done">
    <div class="todo-body"><div class="todo-text">${esc(item.text)}</div>${item.owner || item.due ? `<p class="muted">${esc([item.owner && `Owner: ${item.owner}`, item.due && `Due: ${item.due}`].filter(Boolean).join(' · '))}</p>` : ''}</div>
    <button type="button" class="todo-source" data-open-id="${esc(item.recording_id)}" title="Open ${esc(title)}">
      <span class="todo-source-title">${esc(title)}</span>
      <span class="todo-source-date">${esc(fmtDate(item.recorded_at))}</span>
    </button>
  </div>`;
}

async function renderTodoView(root){
  root.innerHTML = '<p class="muted">Loading…</p>';
  const [{ items }, { count }] = await Promise.all([api('/api/plugins/todo/items'), api('/api/outbox/count')]);
  const tabs = `<div class="todo-tabs"><button type="button" class="button secondary small${todoTab === 'open' ? ' active' : ''}" data-todo-tab="open">To-dos</button>
    <button type="button" class="button secondary small${todoTab === 'suggested' ? ' active' : ''}" data-todo-tab="suggested">Suggested${count ? ` (${count})` : ''}</button>
    ${todoTab === 'open' ? `<button type="button" class="button secondary small" data-todo-slack${todoSelected.size ? '' : ' disabled'}>Send to Slack</button>` : ''}</div>`;
  if(todoTab === 'suggested'){
    root.innerHTML = tabs + '<div id="todoSuggested"><p class="muted">Loading…</p></div>';
    await renderSuggestedTab($('#todoSuggested'));
    return;
  }
  if(!items.length){ root.innerHTML = tabs + '<p class="muted">No action items yet. They show up here once a meeting\'s notes are ready.</p>'; return; }
  const open = items.filter(i => !i.done), done = items.filter(i => i.done);
  root.innerHTML = tabs + `<div class="session-table">${open.map(todoRow).join('') || '<p class="muted">Everything is done.</p>'}</div>`
    + (done.length ? `<h3>Done</h3><div class="session-table">${done.map(todoRow).join('')}</div>` : '');
}

addEventListener('click', async event => {
  if(event.target.closest('[data-todo-slack]') && todoSelected.size){ trackAction('send_to_slack'); return sendToSlack([...todoSelected]); }
  const tab = event.target.closest('[data-todo-tab]'); if(!tab) return;
  todoTab = tab.dataset.todoTab;
  await renderTodoView($('#view-todo')).catch(error => toast(error.message, true));
});

addEventListener('change', async event => {
  const pick = event.target.closest('[data-todo-select]');
  if(pick){
    if(pick.checked) todoSelected.add(pick.dataset.todoSelect); else todoSelected.delete(pick.dataset.todoSelect);
    const button = $('[data-todo-slack]'); if(button) button.disabled = !todoSelected.size;
    return;
  }
  const box = event.target.closest('[data-todo-id]'); if(!box) return;
  try{
    await api('/api/plugins/todo/done', {method:'POST', body:JSON.stringify({id: box.dataset.todoId, done: box.checked})});
    await renderTodoView($('#view-todo'));
    refreshSuggestedCount();
  }catch(error){ box.checked = !box.checked; toast(error.message, true); }
});
