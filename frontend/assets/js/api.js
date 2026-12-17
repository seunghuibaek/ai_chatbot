/* ============================================================
   ============================================================ */
const API_BASE = '';  // Same origin; FastAPI serves frontend

const API = {
  // ── 세션 ID ──────────────────────────────────────────────
  getSessionId() {
    let sid = sessionStorage.getItem('hub_session_id');
    if (!sid) {
      sid = 'sess_' + Date.now() + '_' + Math.random().toString(36).slice(2, 10);
      sessionStorage.setItem('hub_session_id', sid);
    }
    return sid;
  },

  // ── 공통 요청 ─────────────────────────────────────────────
  async request(method, path, body = null, authToken = null) {
    const headers = { 'Content-Type': 'application/json' };
    if (authToken) headers['Authorization'] = `Bearer ${authToken}`;

    const opts = { method, headers };
    if (body) opts.body = JSON.stringify(body);

    const res = await fetch(API_BASE + path, opts);
    const data = await res.json().catch(() => ({}));

    if (!res.ok) {
      const msg = data.detail || data.message || `HTTP ${res.status}`;
      if (res.status === 401 && localStorage.getItem('admin_token') && !path.endsWith('/login')) {
        localStorage.removeItem('admin_token');
        localStorage.removeItem('admin_username');
        localStorage.removeItem('admin_name');
        window.location.href = '/_manager/login.html';
      }
      throw new Error(msg);
    }
    return data;
  },

  get:    (path, token) => API.request('GET',    path, null, token),
  post:   (path, body, token) => API.request('POST',   path, body, token),
  put:    (path, body, token) => API.request('PUT',    path, body, token),
  delete: (path, token) => API.request('DELETE', path, null, token),

  // ── 채팅 ──────────────────────────────────────────────────
  chat: (question, serviceType = 'chat') =>
    API.post('/api/chat/', { question, session_id: API.getSessionId(), service_type: serviceType }),

  feedback: (conversationId, type) =>
    API.post('/api/chat/feedback', { conversation_id: conversationId, feedback_type: type }),

  // ── 자연어 검색 ───────────────────────────────────────────
  search: (query) =>
    API.post('/api/search/', { query, session_id: API.getSessionId() }),

  // ── 지원사업 추천 ──────────────────────────────────────────
  supportRecommend: (data) =>
    API.post('/api/support/recommend', { ...data, session_id: API.getSessionId() }),

  supportPrograms: () => API.get('/api/support/programs'),

  // ── 점포 분석 ─────────────────────────────────────────────
  analyzeStore: (data) =>
    API.post('/api/store/analyze', { ...data, session_id: API.getSessionId() }),

  // 점포 진단 시작 → job_id 반환
  startDiagnosis: (place_url) =>
    API.post('/api/store/diagnosis/start', { place_url }),

  // 진단 결과 폴링 (status: processing → completed/failed)
  getDiagnosisResult: (jobId) =>
    API.get(`/api/store/diagnosis/${jobId}`),

  // 진단 완료될 때까지 폴링 (최대 120초, 3초 간격)
  async runDiagnosis(place_url, onProgress) {
    const { job_id } = await API.startDiagnosis(place_url);
    const deadline = Date.now() + 120_000;
    while (Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 3000));
      const job = await API.getDiagnosisResult(job_id);
      if (onProgress) onProgress(job);
      if (job.status === 'completed') return job;
      if (job.status === 'failed') throw new Error(job.error || '진단에 실패했습니다.');
    }
    throw new Error('진단 시간 초과 (120초). 다시 시도해주세요.');
  },

  // ── 홍보 콘텐츠 생성 ──────────────────────────────────────
  generateMarketing: (data) =>
    API.post('/api/marketing/generate', { ...data, session_id: API.getSessionId() }),

  // ── 사업계획서 작성 ───────────────────────────────────────
  generateBusinessPlan: (data) =>
    API.post('/api/business-plan/generate', { ...data, session_id: API.getSessionId() }),

  // ── 교육 콘텐츠 ───────────────────────────────────────────
  educationContents: (category, type) => {
    let path = '/api/education/contents';
    const params = [];
    if (category) params.push(`category=${encodeURIComponent(category)}`);
    if (type) params.push(`content_type=${encodeURIComponent(type)}`);
    if (params.length) path += '?' + params.join('&');
    return API.get(path);
  },

  recordView: (id) => API.post(`/api/education/view/${id}`),

  // ── 관리자 ───────────────────────────────────────────────
  admin: {
    getToken: () => localStorage.getItem('admin_token'),

    login: (username, password) =>
      API.post('/api/admin/login', { username, password }),

    logout: () => API.post('/api/admin/logout', {}, API.admin.getToken()),

    dashboard: () => API.get('/api/admin/dashboard', API.admin.getToken()),

    stats: (period = 'week') => API.get(`/api/admin/statistics?period=${period}`, API.admin.getToken()),

    usageRange: (start, end, unit = 'day') =>
      API.get(`/api/admin/statistics/usage?start_date=${start}&end_date=${end}&unit=${unit}`, API.admin.getToken()),

    // FAQ
    faqs:(page = 1, search = '', category = '') => {
      let path = `/api/admin/faqs?page=${page}&page_size=20`;
      if (search) path += `&search=${encodeURIComponent(search)}`;
      if (category) path += `&category=${encodeURIComponent(category)}`;
      return API.get(path, API.admin.getToken());
    },
    createFaq: (data) => API.post('/api/admin/faqs', data, API.admin.getToken()),
    updateFaq: (id, data) => API.put(`/api/admin/faqs/${id}`, data, API.admin.getToken()),
    deleteFaq: (id) => API.delete(`/api/admin/faqs/${id}`, API.admin.getToken()),
    saveFaqFromConv: (convId, category) =>
      API.post(`/api/admin/conversations/${convId}/save-faq`, { category }, API.admin.getToken()),

    // Conversations
    conversations: (page = 1, serviceType = '', dateFrom = '', dateTo = '') => {
      let path = `/api/admin/conversations?page=${page}&page_size=20`;
      if (serviceType) path += `&service_type=${serviceType}`;
      if (dateFrom) path += `&date_from=${dateFrom}`;
      if (dateTo) path += `&date_to=${dateTo}`;
      return API.get(path, API.admin.getToken());
    },
    exportConversations: async (serviceType = '', dateFrom = '', dateTo = '') => {
      const params = new URLSearchParams();
      if (serviceType) params.set('service_type', serviceType);
      if (dateFrom) params.set('date_from', dateFrom);
      if (dateTo) params.set('date_to', dateTo);
      const res = await fetch(`${API_BASE}/api/admin/conversations/export?${params}`, {
        headers: { Authorization: `Bearer ${API.admin.getToken()}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `문의내역_${new Date().toISOString().slice(0, 10)}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(a.href);
    },

    exportUsage: async (tab, start = '', end = '', unit = 'day') => {
      const params = new URLSearchParams({ tab });
      if (tab === 'custom') { params.set('start_date', start); params.set('end_date', end); params.set('unit', unit); }
      const res = await fetch(`${API_BASE}/api/admin/statistics/usage/export?${params}`, {
        headers: { Authorization: `Bearer ${API.admin.getToken()}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `토큰_질문수_${tab === 'custom' ? `${start}_${end}` : tab}_${new Date().toISOString().slice(0, 10)}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(a.href);
    },

    // Users
    users:() => API.get('/api/admin/users', API.admin.getToken()),
    createUser: (data) => API.post('/api/admin/users', data, API.admin.getToken()),
    unlockUser: (id) => API.post(`/api/admin/users/${id}/unlock`, {}, API.admin.getToken()),
    toggleActive: (id) => API.put(`/api/admin/users/${id}/toggle-active`, {}, API.admin.getToken()),
    changePassword: (cur, nw) =>
      API.post('/api/admin/users/change-password', { current_password: cur, new_password: nw }, API.admin.getToken()),

    // IPs
    ips: () => API.get('/api/admin/ips', API.admin.getToken()),
    addIp: (ip, desc) => API.post('/api/admin/ips', { ip_address: ip, description: desc }, API.admin.getToken()),
    deleteIp: (id) => API.delete(`/api/admin/ips/${id}`, API.admin.getToken()),

    // Programs
    programs: () => API.get('/api/admin/programs', API.admin.getToken()),

    // Education Contents
    educationList: (page = 1, search = '', category = '') => {
      let path = `/api/admin/education?page=${page}&page_size=20`;
      if (search) path += `&search=${encodeURIComponent(search)}`;
      if (category) path += `&category=${encodeURIComponent(category)}`;
      return API.get(path, API.admin.getToken());
    },
    createEducation: (data) => API.post('/api/admin/education', data, API.admin.getToken()),
    updateEducation: (id, data) => API.put(`/api/admin/education/${id}`, data, API.admin.getToken()),
    deleteEducation: (id) => API.delete(`/api/admin/education/${id}`, API.admin.getToken()),

    // Support Programs
    supportPrograms: () => API.get('/api/admin/support-programs', API.admin.getToken()),
    scrapeSupport: (url) => API.post('/api/support/scrape-url', { url }, API.admin.getToken()),
    scrapePage: (url) => API.post('/api/support/scrape-page', { url }, API.admin.getToken()),
    updateSupport: (id, data) => API.put(`/api/support/programs/${id}`, data, API.admin.getToken()),
    deleteSupport: (id) => API.delete(`/api/support/programs/${id}`, API.admin.getToken()),

    // 검색 테스트용 토큰 (search 스코프) — /api/search는 관리자 패널 origin을 신뢰하지 않으므로 별도 발급 필요
    issueSearchToken: (client = '_manager-test', expiresDays = 1) =>
      API.post('/api/admin/search-tokens', { client, expires_days: expiresDays }, API.admin.getToken()),
  },
};

// ── 마크다운 렌더러 (marked.js 필요) ─────────────────────────────────────────
function renderMarkdown(text) {
  if (typeof marked !== 'undefined') {
    marked.setOptions({ breaks: true, gfm: true });
    return marked.parse(text);
  }
  return text
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.*?)\*/g, '<em>$1</em>')
    .replace(/^## (.*)/gm, '<h2>$1</h2>')
    .replace(/^### (.*)/gm, '<h3>$1</h3>')
    .replace(/^- (.*)/gm, '<li>$1</li>')
    .replace(/\n/g, '<br>');
}

// ── 결과 카드 빌더 ────────────────────────────────────────────────────────────
function buildResultCard(answer, convId, usedFaq = false) {
  if (usedFaq) {
    return `
      <div class="ai-result faq-result">
        <div class="ai-result-header">
          <span class="faq-badge-primary">📚 FAQ 등록 답변</span>
          <span class="faq-badge-note">자주 묻는 질문에 등록된 답변입니다</span>
        </div>
        <div class="ai-result-body">${renderMarkdown(answer)}</div>
        <div class="result-actions">
          <span style="font-size:.78rem;color:var(--text-light)">도움이 되셨나요?</span>
          <button class="feedback-btn" onclick="submitFeedback(${convId},'like',this)">👍 도움돼요</button>
          <button class="feedback-btn" onclick="submitFeedback(${convId},'dislike',this)">👎 아쉬워요</button>
          <button class="copy-btn" onclick="copyText(this)" data-text="${escapeAttr(answer)}">📋 복사</button>
        </div>
      </div>`;
  }
  return `
    <div class="ai-result">
      <div class="ai-result-header">
        <span class="ai-badge">✦ AI 답변</span>
      </div>
      <div class="ai-result-body">${renderMarkdown(answer)}</div>
      <div class="result-actions">
        <span style="font-size:.78rem;color:var(--text-light)">도움이 되셨나요?</span>
        <button class="feedback-btn" onclick="submitFeedback(${convId},'like',this)">👍 도움돼요</button>
        <button class="feedback-btn" onclick="submitFeedback(${convId},'dislike',this)">👎 아쉬워요</button>
        <button class="copy-btn" onclick="copyText(this)" data-text="${escapeAttr(answer)}">📋 복사</button>
      </div>
    </div>`;
}

async function submitFeedback(convId, type, btn) {
  try {
    await API.feedback(convId, type);
    const wrap = btn.closest('.result-actions');
    const msg = type === 'like' ? '👍 감사합니다!' : '개선하겠습니다 🙏';
    wrap.innerHTML = `<span style="font-size:.82rem;color:var(--text-mid)">${msg}</span>`;
  } catch (e) { console.error(e); }
}

function copyText(btn) {
  const text = btn.dataset.text;
  navigator.clipboard.writeText(text).then(() => {
    const orig = btn.textContent;
    btn.textContent = '✅ 복사됨';
    setTimeout(() => { btn.textContent = orig; }, 2000);
  });
}

function escapeAttr(str) {
  return String(str).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function showLoading(container) {
  container.innerHTML = `
    <div class="ai-loading">
      <div class="loading-dots"><span></span><span></span><span></span></div>
      <span style="font-size:.88rem;color:var(--text-mid)">AI가 분석 중입니다...</span>
    </div>`;
}

function showError(container, msg) {
  container.innerHTML = `
    <div style="background:rgba(239,68,68,.07);border:1px solid rgba(239,68,68,.2);
    border-radius:12px;padding:1rem 1.25rem;color:#DC2626;font-size:.88rem;">
      <i class="fas fa-exclamation-circle"></i> ${msg}
    </div>`;
}
