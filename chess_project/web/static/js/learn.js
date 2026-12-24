// Learn page: rules, glossary, courses, endgame drills, study plan and
// personalized progress wired to the learning service.

import { api, post } from './api.js';
import {
  esc,
  openModal,
  closeModal,
  qs,
  qsa,
  setPageMeta,
  showError,
  toast,
} from './core.js';
import { BoardView } from './board.js';
import { setCleanup, store } from './state.js';

const CATEGORY_LABELS = {
  rules: 'Luật cơ bản',
  tactics: 'Chiến thuật',
  openings: 'Khai cuộc',
  endgames: 'Tàn cuộc',
  strategy: 'Chiến lược',
};

export async function renderLearn(view) {
  setPageMeta('Học cờ', 'Luật cơ bản, thuật ngữ, khóa học và kế hoạch học cá nhân');
  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Học &amp; luyện tập</h2>
        <p>Bài học gốc về luật, chiến thuật, khai cuộc và tàn cuộc; tiến độ được lưu theo tài khoản.</p>
      </div>
      <div class="pill-tabs" id="learn-tabs">
        <button type="button" class="active" data-tab="lessons">Bài học</button>
        <button type="button" data-tab="endgames">Tàn cuộc</button>
        <button type="button" data-tab="glossary">Thuật ngữ</button>
        <button type="button" data-tab="plan">Kế hoạch học</button>
      </div>
    </div>
    <div id="learn-content"></div>
  `;

  const state = {
    tab: 'lessons',
    lessons: [],
    category: '',
    progress: null,
    drills: [],
    glossary: [],
    plan: null,
    board: null,
  };

  const content = qs('#learn-content', view);

  async function loadLessons() {
    try {
      const data = await api(`/api/learn/lessons${state.category ? `?category=${encodeURIComponent(state.category)}` : ''}`);
      state.lessons = data.lessons || [];
      if (store.user) {
        try { state.progress = await api('/api/learn/progress'); } catch { state.progress = null; }
      }
      renderLessons();
    } catch (error) {
      showError(error);
    }
  }

  function renderLessons() {
    const progressMap = new Map((state.progress?.lessons || []).map((item) => [item.lesson_id, item]));
    const categories = ['', 'rules', 'tactics', 'openings', 'endgames', 'strategy'];
    content.innerHTML = `
      <div class="row wrap between" style="margin-bottom:14px">
        <div class="pill-tabs" id="lesson-categories">
          ${categories.map((cat) => `<button type="button" class="${state.category === cat ? 'active' : ''}" data-category="${cat}">${cat ? CATEGORY_LABELS[cat] : 'Tất cả'}</button>`).join('')}
        </div>
        ${state.progress ? `<span class="badge accent">Tiến độ: ${state.progress.completed}/${state.progress.total} bài (${state.progress.percent}%)</span>` : '<span class="badge">Đăng nhập để lưu tiến độ</span>'}
      </div>
      <div class="lesson-grid" id="lesson-grid">
        ${state.lessons.map((lesson) => {
          const done = progressMap.get(lesson.id)?.completed;
          return `
            <button class="lesson-card" type="button" data-lesson="${esc(lesson.id)}">
              <div class="row between">
                <span class="badge blue">${esc(CATEGORY_LABELS[lesson.category] || lesson.category)}</span>
                ${done ? '<span class="badge accent">✓ Đã xong</span>' : `<span class="badge">${lesson.minutes} phút</span>`}
              </div>
              <h3>${esc(lesson.title)}</h3>
              <p>${esc(lesson.summary)}</p>
              <div class="lesson-meta"><span class="badge">Cấp ${lesson.level}</span></div>
            </button>
          `;
        }).join('')}
      </div>
    `;
    qsa('[data-category]', content).forEach((button) => {
      button.addEventListener('click', () => {
        state.category = button.dataset.category;
        loadLessons();
      });
    });
    qsa('[data-lesson]', content).forEach((button) => {
      button.addEventListener('click', () => openLesson(button.dataset.lesson));
    });
  }

  async function openLesson(lessonId) {
    try {
      const lesson = await api(`/api/learn/lessons/${encodeURIComponent(lessonId)}`);
      const sections = (lesson.sections || []).map((section) => `
        <div class="lesson-section">
          <h4>${esc(section.title)}</h4>
          <p>${esc(section.body)}</p>
        </div>
      `).join('');
      const examples = (lesson.examples || []).map((item) => `<li>${esc(item)}</li>`).join('');
      const quiz = lesson.quiz ? `
        <div class="lesson-section" id="lesson-quiz">
          <h4>Kiểm tra nhanh</h4>
          <p>${esc(lesson.quiz.question)}</p>
          ${(lesson.quiz.options || []).map((option, index) => `<button class="quiz-option" type="button" data-quiz-index="${index}">${esc(option)}</button>`).join('')}
          <div class="coach-box" id="quiz-feedback" hidden style="margin-top:8px"></div>
        </div>
      ` : '';
      openModal({
        title: lesson.title,
        width: 720,
        body: `
          <div class="row wrap">
            <span class="badge blue">${esc(CATEGORY_LABELS[lesson.category] || lesson.category)}</span>
            <span class="badge">Cấp ${lesson.level}</span>
            <span class="badge">${lesson.minutes} phút</span>
          </div>
          <div class="lesson-content">
            ${sections}
            ${examples ? `<div class="lesson-section"><h4>Ví dụ &amp; mẹo</h4><ul>${examples}</ul></div>` : ''}
            ${quiz}
          </div>
        `,
        footer: `
          <button class="btn" type="button" data-modal-close>Đóng</button>
          <button class="btn btn-primary" type="button" id="btn-complete-lesson">Đánh dấu hoàn thành</button>
        `,
      });
      const root = document.getElementById('modal-root');
      let quizScore = 100;
      let quizAnswered = false;
      root.querySelectorAll('[data-quiz-index]').forEach((button) => {
        button.addEventListener('click', () => {
          if (quizAnswered) return;
          const index = Number(button.dataset.quizIndex);
          const correctIndex = lesson.quiz.answer_index;
          quizAnswered = true;
          quizScore = index === correctIndex ? 100 : 60;
          root.querySelectorAll('[data-quiz-index]').forEach((item, itemIndex) => {
            if (itemIndex === correctIndex) item.classList.add('correct');
            else if (itemIndex === index) item.classList.add('wrong');
          });
          const feedback = root.querySelector('#quiz-feedback');
          if (feedback) {
            feedback.hidden = false;
            feedback.innerHTML = `<strong>${index === correctIndex ? 'Chính xác!' : 'Chưa đúng'}</strong><div>${esc(lesson.quiz.explanation || '')}</div>`;
          }
        });
      });
      root.querySelector('#btn-complete-lesson')?.addEventListener('click', async () => {
        if (!store.user) {
          toast('Hãy đăng nhập để lưu tiến độ bài học.', 'info');
          return;
        }
        try {
          await post(`/api/learn/lessons/${encodeURIComponent(lessonId)}/complete`, { score: quizScore });
          toast('Đã lưu tiến độ bài học.', 'success');
          closeModal();
          await loadLessons();
        } catch (error) {
          showError(error);
        }
      });
    } catch (error) {
      showError(error);
    }
  }

  async function loadEndgames() {
    try {
      const data = await api('/api/learn/endgames');
      state.drills = data.drills || [];
      content.innerHTML = `
        <div class="grid two">
          ${state.drills.map((drill) => `
            <div class="card">
              <div class="row between">
                <h3>${esc(drill.title)}</h3>
                <span class="badge accent">Bot cấp ${drill.bot_level}</span>
              </div>
              <p class="muted" style="margin:8px 0">${esc(drill.goal)}</p>
              <div class="coach-box" style="margin-bottom:10px">${esc(drill.tip)}</div>
              <button class="btn btn-primary btn-sm" type="button" data-drill="${esc(drill.id)}">Luyện tàn cuộc</button>
            </div>
          `).join('')}
        </div>
      `;
      qsa('[data-drill]', content).forEach((button) => {
        button.addEventListener('click', () => openEndgameDrill(button.dataset.drill));
      });
    } catch (error) {
      showError(error);
    }
  }

  function openEndgameDrill(drillId) {
    const drill = state.drills.find((item) => item.id === drillId);
    if (!drill) return;
    openModal({
      title: drill.title,
      width: 640,
      body: `
        <p class="muted">${esc(drill.goal)}</p>
        <div id="drill-board"></div>
        <div class="coach-box" style="margin-top:10px"><strong>Mẹo</strong>${esc(drill.tip)}</div>
      `,
      footer: `
        <button class="btn" type="button" data-modal-close>Đóng</button>
        <button class="btn btn-primary" type="button" id="btn-play-drill">Luyện với máy</button>
      `,
    });
    const boardHost = document.getElementById('drill-board');
    state.board?.destroy();
    const board = new BoardView(boardHost, {
      orientation: 'white',
      pieceSet: store.settings.pieceSet,
      coords: store.settings.showCoordinates,
      interactive: false,
    });
    api(`/api/board/moves?fen=${encodeURIComponent(drill.fen)}`).then((data) => {
      board.setPosition(drill.fen, { legalMoves: [], animate: false });
      board.setInteractive(false);
    }).catch(() => board.setPosition(drill.fen, { legalMoves: [], animate: false }));
    document.getElementById('btn-play-drill')?.addEventListener('click', async () => {
      try {
        const created = await post('/api/games', {
          mode: 'practice',
          fen: drill.fen,
          bot_level: drill.bot_level,
          color: 'white',
          engine: store.settings.analysisEngine || 'original',
          time_control: 'rapid',
        });
        closeModal();
        window.localStorage.setItem('neon_chess:lastGame', created.public_id);
        window.location.hash = '#/play';
      } catch (error) {
        showError(error);
      }
    });
    state.board = board;
  }

  async function loadGlossary() {
    try {
      const data = await api('/api/learn/glossary');
      state.glossary = data.terms || [];
      content.innerHTML = `
        <div class="search-row" style="margin-bottom:14px">
          <input class="input" id="glossary-search" placeholder="Tìm thuật ngữ…">
          <span class="badge">${state.glossary.length} thuật ngữ</span>
        </div>
        <div class="grid two" id="glossary-grid"></div>
      `;
      const renderTerms = (terms) => {
        qs('#glossary-grid', content).innerHTML = terms.map((item) => `
          <div class="card-flat">
            <strong style="display:block;margin-bottom:4px">${esc(item.term)}</strong>
            <span class="muted small">${esc(item.definition)}</span>
          </div>
        `).join('') || '<div class="empty-state">Không tìm thấy thuật ngữ phù hợp.</div>';
      };
      renderTerms(state.glossary);
      qs('#glossary-search', content).addEventListener('input', (event) => {
        const query = event.target.value.trim().toLowerCase();
        renderTerms(state.glossary.filter((item) => item.term.toLowerCase().includes(query) || item.definition.toLowerCase().includes(query)));
      });
    } catch (error) {
      showError(error);
    }
  }

  async function loadPlan() {
    if (!store.user) {
      content.innerHTML = '<div class="empty-state">Đăng nhập để xem kế hoạch học cá nhân dựa trên điểm yếu của bạn.</div>';
      return;
    }
    try {
      const plan = await api('/api/learn/study-plan');
      state.plan = plan;
      content.innerHTML = `
        <div class="grid two">
          <div class="card">
            <div class="card-head"><span class="card-title">Nhiệm vụ đề xuất</span></div>
            <div class="stack">
              ${(plan.tasks || []).map((task) => `
                <div class="list-card">
                  <div class="grow">
                    <strong>${esc(task.title)}</strong>
                    <small>${esc(task.detail)}</small>
                  </div>
                </div>
              `).join('')}
            </div>
          </div>
          <div class="stack">
            <div class="card">
              <div class="card-head"><span class="card-title">Điểm yếu theo chủ đề</span></div>
              ${(plan.weak_themes || []).length ? (plan.weak_themes || []).map((item) => `
                <div class="list-card">
                  <div class="grow"><strong>${esc(item.theme)}</strong><small>${item.total} lần thử</small></div>
                  <span class="badge ${item.rate < 60 ? 'danger' : 'accent'}">${item.rate}%</span>
                </div>
              `).join('') : '<p class="muted small">Chưa có dữ liệu câu đố. Hãy làm vài câu để hệ thống phân tích điểm yếu.</p>'}
            </div>
            <div class="card">
              <div class="card-head"><span class="card-title">Tiến độ bài học</span></div>
              <div class="row between"><span class="muted">Hoàn thành</span><strong>${plan.lesson_progress.completed}/${plan.lesson_progress.total} (${plan.lesson_progress.percent}%)</strong></div>
              <div class="row between" style="margin-top:8px"><span class="muted">10 ván gần nhất</span><strong>${plan.recent_record.wins} thắng · ${plan.recent_record.losses} thua</strong></div>
            </div>
          </div>
        </div>
      `;
    } catch (error) {
      showError(error);
    }
  }

  async function switchTab(tab) {
    state.tab = tab;
    qsa('[data-tab]', view).forEach((button) => button.classList.toggle('active', button.dataset.tab === tab));
    if (tab === 'lessons') await loadLessons();
    else if (tab === 'endgames') await loadEndgames();
    else if (tab === 'glossary') await loadGlossary();
    else if (tab === 'plan') await loadPlan();
  }

  qsa('[data-tab]', view).forEach((button) => {
    button.addEventListener('click', () => switchTab(button.dataset.tab));
  });

  await loadLessons();
  setCleanup(() => {
    state.board?.destroy();
    state.board = null;
  });
}
