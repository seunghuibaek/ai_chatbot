/* ============================================================
   관리자 패널 공통 스크립트
   ============================================================ */

// ── 인증 체크 ──────────────────────────────────────────────────────────────
function requireAuth() {
  const token = localStorage.getItem('admin_token');
  if (!token) {
    window.location.href = 'login.html';
    return null;
  }
  return token;
}

// ── 사이드바 HTML ─────────────────────────────────────────────────────────
function buildSidebar(activePage) {
  const name = localStorage.getItem('admin_name') || '관리자';
  const username = localStorage.getItem('admin_username') || '';
  const initials = name.charAt(0);

  const links = [
    { page: 'dashboard',      icon: 'fas fa-chart-line',      label: '대시보드',      href: 'dashboard.html' },
    { page: 'conversations',  icon: 'fas fa-comments',        label: '문의 내역',     href: 'conversations.html' },
    { page: 'faq',            icon: 'fas fa-question-circle', label: 'FAQ 관리',     href: 'faq.html' },
    // { page: 'education',      icon: 'fas fa-graduation-cap',  label: '교육 콘텐츠',   href: 'education.html' },
    { page: 'support',        icon: 'fas fa-hand-holding-usd', label: '지원사업 관리', href: 'support.html' },
    // { page: 'store-analysis', icon: 'fas fa-store',            label: '점포 분석',     href: 'store-analysis.html' },
    { page: 'statistics',     icon: 'fas fa-chart-bar',       label: '통계',          href: 'statistics.html' },
    { page: 'search-test',    icon: 'fas fa-flask',           label: '검색 테스트',   href: 'search-test.html' },
    { page: 'settings',       icon: 'fas fa-cog',             label: '설정',          href: 'settings.html' },
  ];

  return `
    <div class="sidebar-brand">
      <div class="sidebar-logo"><i class="fas fa-city"></i></div>
      <div>
        <div class="sidebar-title">소상공인 AI 허브</div>
        <div class="sidebar-subtitle">관리자 패널</div>
      </div>
    </div>
    <nav class="sidebar-nav">
      <div class="nav-section-label">메인</div>
      ${links.map(l => `
        <a href="${l.href}" class="sidebar-link${activePage === l.page ? ' active' : ''}">
          <i class="${l.icon}"></i>
          <span>${l.label}</span>
        </a>`).join('')}
<!--      <div class="nav-section-label mt-3">바로가기</div>-->
<!--      <a href="../index.html" class="sidebar-link" target="_blank">-->
<!--        <i class="fas fa-external-link-alt"></i>-->
<!--        <span>서비스 사이트</span>-->
<!--      </a>-->
    </nav>
    <div class="sidebar-footer">
      <div class="sidebar-user">
        <div class="user-avatar">${initials}</div>
        <div>
          <div class="user-name">${name}</div>
          <div class="user-role">${username}</div>
        </div>
      </div>
      <button class="btn-logout" onclick="doLogout()">
        <i class="fas fa-sign-out-alt"></i> 로그아웃
      </button>
    </div>`;
}

// ── 레이아웃 초기화 ────────────────────────────────────────────────────────
function initAdminLayout(activePage, title, subtitle = '') {
  if (!requireAuth()) return false;

  // Sidebar
  const sidebar = document.querySelector('.sidebar');
  if (sidebar) sidebar.innerHTML = buildSidebar(activePage);

  // Topbar title
  const tTitle = document.querySelector('.topbar-title');
  if (tTitle) {
    tTitle.innerHTML = `<h1>${title}</h1>${subtitle ? `<p>${subtitle}</p>` : ''}`;
  }

  // Clock
  updateClock();
  setInterval(updateClock, 1000);

  return true;
}

function updateClock() {
  const el = document.querySelector('.topbar-time');
  if (el) {
    const now = new Date();
    el.textContent = now.toLocaleDateString('ko-KR') + ' ' + now.toLocaleTimeString('ko-KR');
  }
}

// ── 로그아웃 ──────────────────────────────────────────────────────────────
async function doLogout() {
  try { await API.admin.logout(); } catch (e) {}
  localStorage.removeItem('admin_token');
  localStorage.removeItem('admin_username');
  localStorage.removeItem('admin_name');
  window.location.href = 'login.html';
}

// ── 토스트 알림 ───────────────────────────────────────────────────────────
let toastContainer;
function showToast(message, type = 'success') {
  if (!toastContainer) {
    toastContainer = document.createElement('div');
    toastContainer.className = 'toast-container';
    document.body.appendChild(toastContainer);
  }

  const icons = { success: '✅', error: '❌', warning: '⚠️', info: 'ℹ️' };
  const toast = document.createElement('div');
  toast.className = `toast ${type !== 'success' ? type : ''}`;
  toast.innerHTML = `<span>${icons[type] || '✅'}</span><span>${message}</span>`;
  toastContainer.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(20px)';
    toast.style.transition = 'all .3s';
    setTimeout(() => toast.remove(), 300);
  }, 3200);
}

// ── 서비스 유형 배지 ──────────────────────────────────────────────────────
const SERVICE_LABELS = {
  chat: '채팅', search: '검색', support: '지원사업',
  store_analysis: '점포분석', marketing: '홍보', business_plan: '사업계획서', general: '일반'
};

function serviceTypeBadge(type) {
  const label = SERVICE_LABELS[type] || type;
  return `<span class="badge-service badge-${type}">${label}</span>`;
}

// ── 페이지네이션 빌더 ─────────────────────────────────────────────────────
function buildPagination(total, page, pageSize, onPageChange) {
  const totalPages = Math.ceil(total / pageSize);
  if (totalPages <= 1) return '';

  let html = `<div class="pagination-wrap">
    <span>총 ${total.toLocaleString()}건 (${page}/${totalPages} 페이지)</span>
    <div class="pagination-btns">
      <button class="page-btn" onclick="${onPageChange}(1)" ${page===1?'disabled':''}>«</button>
      <button class="page-btn" onclick="${onPageChange}(${page-1})" ${page===1?'disabled':''}>‹</button>`;

  const start = Math.max(1, page - 2);
  const end = Math.min(totalPages, start + 4);
  for (let i = start; i <= end; i++) {
    html += `<button class="page-btn ${i===page?'active':''}" onclick="${onPageChange}(${i})">${i}</button>`;
  }

  html += `<button class="page-btn" onclick="${onPageChange}(${page+1})" ${page===totalPages?'disabled':''}>›</button>
      <button class="page-btn" onclick="${onPageChange}(${totalPages})" ${page===totalPages?'disabled':''}>»</button>
    </div>
  </div>`;
  return html;
}

// ── 날짜 포맷 ─────────────────────────────────────────────────────────────
function fmtDate(isoStr) {
  if (!isoStr) return '-';
  const s = /Z|[+-]\d{2}:?\d{2}$/.test(isoStr) ? isoStr : isoStr + 'Z';
  return new Date(s).toLocaleString('ko-KR', {
    timeZone: 'Asia/Seoul',
    year: '2-digit', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit'
  });
}

function escHtml(s) {
  const d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}
