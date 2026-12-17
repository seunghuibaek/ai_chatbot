/* ============================================================
   ============================================================ */
const ChatWidget = (() => {
  let isOpen = false;
  let isLoading = false;

  const QUICK_QUESTIONS = [
    '지원사업 추천해줘',
    '창업 절차 알려줘',
  ];

  function init() {
    const root = document.createElement('div');
    root.id = 'chat-widget-root';
    root.innerHTML = buildHTML();
    document.body.appendChild(root);
    bindEvents();
  }

  function buildHTML() {
    return `
      <button id="chat-toggle" onclick="ChatWidget.toggle()" title="AI 도우미">
        <i class="fas fa-comments"></i>
        <span class="chat-unread" id="chat-unread" style="display:none">1</span>
      </button>

      <div id="chat-panel">
        <div class="chat-header">
          <div class="chat-header-left">
            <div class="chat-avatar"><i class="fas fa-robot"></i></div>
            <div>
              <div class="chat-title">AI 도우미</div>
              <div class="chat-status">온라인</div>
            </div>
          </div>
          <button class="chat-close" onclick="ChatWidget.toggle()">
            <i class="fas fa-times"></i>
          </button>
        </div>

        <div class="chat-messages" id="chat-messages"></div>

        <div class="chat-input-area">
          <div class="chat-quick-btns" id="chat-quick-btns">
            ${QUICK_QUESTIONS.map(q => `<button class="quick-btn" onclick="ChatWidget.quickAsk('${q}')">${q}</button>`).join('')}
          </div>
          <div class="chat-input-wrap">
            <textarea id="chat-textarea" placeholder="메시지를 입력하세요..." rows="1"
              onkeydown="ChatWidget.handleKey(event)" oninput="ChatWidget.autoResize(this)"></textarea>
            <button id="chat-send-btn" class="chat-send" onclick="ChatWidget.send()" title="전송">
              <i class="fas fa-paper-plane"></i>
            </button>
          </div>
        </div>
      </div>`;
  }

  function bindEvents() {
    // Show welcome message after short delay
    setTimeout(() => {
      if (!isOpen) {
        document.getElementById('chat-unread').style.display = 'flex';
      }
      addBotMessage(
        '안녕하세요! AI 도우미입니다 👋\n\n' +
        '창업·경영·지원사업·마케팅 등 궁금한 사항을 자유롭게 물어보세요!',
        null, false
      );
    }, 800);
  }

  function toggle() {
    isOpen = !isOpen;
    const panel = document.getElementById('chat-panel');
    const btn = document.getElementById('chat-toggle');
    const unread = document.getElementById('chat-unread');

    panel.style.display = isOpen ? 'flex' : 'none';
    btn.innerHTML = isOpen
      ? '<i class="fas fa-times"></i>'
      : '<i class="fas fa-comments"></i><span class="chat-unread" id="chat-unread" style="display:none">1</span>';

    if (isOpen) {
      unread && (unread.style.display = 'none');
      setTimeout(() => {
        const msgs = document.getElementById('chat-messages');
        if (msgs) msgs.scrollTop = msgs.scrollHeight;
        document.getElementById('chat-textarea')?.focus();
      }, 50);
    }
  }

  function quickAsk(text) {
    document.getElementById('chat-textarea').value = text;
    send();
  }

  function handleKey(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  function autoResize(el) {
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 100) + 'px';
  }

  async function send() {
    if (isLoading) return;
    const ta = document.getElementById('chat-textarea');
    const question = ta.value.trim();
    if (!question) return;

    ta.value = '';
    ta.style.height = 'auto';
    isLoading = true;

    document.getElementById('chat-send-btn').disabled = true;

    addUserMessage(question);
    const typingId = addTyping();

    try {
      const data = await API.chat(question, 'chat');
      removeTyping(typingId);
      addBotMessage(data.answer, data.conversation_id, data.used_faq);
    } catch (err) {
      removeTyping(typingId);
      addBotMessage('죄송합니다. 오류가 발생했습니다. 잠시 후 다시 시도해주세요.');
    } finally {
      isLoading = false;
      document.getElementById('chat-send-btn').disabled = false;
    }
  }

  function addUserMessage(text) {
    const msgs = document.getElementById('chat-messages');
    const div = document.createElement('div');
    div.className = 'chat-msg user';
    div.innerHTML = `
      <div class="msg-avatar"><i class="fas fa-user"></i></div>
      <div class="msg-bubble">${escHtml(text)}</div>`;
    msgs.appendChild(div);
    scrollToBottom(msgs);
  }

  function addBotMessage(text, convId = null, usedFaq = false) {
    const msgs = document.getElementById('chat-messages');
    const div = document.createElement('div');
    div.className = 'chat-msg bot';

    let faqTag = usedFaq
      ? '<div class="msg-faq-tag">📚 저장된 답변</div>'
      : '';

    let feedback = '';
    if (convId) {
      feedback = `
        <div class="msg-feedback">
          <span class="msg-fb-label">도움이 됐나요?</span>
          <button class="msg-fb-btn" onclick="ChatWidget.feedback(${convId},'like',this)">👍</button>
          <button class="msg-fb-btn" onclick="ChatWidget.feedback(${convId},'dislike',this)">👎</button>
        </div>`;
    }

    div.innerHTML = `
      <div class="msg-avatar"><i class="fas fa-robot"></i></div>
      <div>
        <div class="msg-bubble">${faqTag}${renderMarkdown(text)}</div>
        ${feedback}
      </div>`;
    msgs.appendChild(div);
    scrollToBottom(msgs);
  }

  function addTyping() {
    const msgs = document.getElementById('chat-messages');
    const id = 'typing_' + Date.now();
    const div = document.createElement('div');
    div.id = id;
    div.className = 'chat-msg bot';
    div.innerHTML = `
      <div class="msg-avatar"><i class="fas fa-robot"></i></div>
      <div class="msg-bubble"><div class="typing-dots"><span></span><span></span><span></span></div></div>`;
    msgs.appendChild(div);
    scrollToBottom(msgs);
    return id;
  }

  function removeTyping(id) {
    document.getElementById(id)?.remove();
  }

  function scrollToBottom(el) {
    el.scrollTop = el.scrollHeight;
  }

  function escHtml(str) {
    const d = document.createElement('div');
    d.textContent = str;
    return d.innerHTML;
  }

  async function feedback(convId, type, btn) {
    try {
      await API.feedback(convId, type);
      const wrap = btn.closest('.msg-feedback');
      wrap.innerHTML = `<span class="msg-fb-label">${type === 'like' ? '👍 감사해요!' : '개선할게요 🙏'}</span>`;
    } catch (e) { console.error(e); }
  }

  return { init, toggle, quickAsk, handleKey, autoResize, send, feedback };
})();

document.addEventListener('DOMContentLoaded', () => ChatWidget.init());
