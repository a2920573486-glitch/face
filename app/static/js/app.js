async function api(url, options = {}) {
  let response;
  try {
    response = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
  } catch (error) {
    throw new Error('无法连接本地服务：可能服务还没启动完成，或启动图标指向了旧目录');
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "请求失败");
  }
  return response.json().catch(() => ({}));
}

let webcamStream = null;
let webcamTimer = null;
let webcamBusy = false;
let webcamPausedUntil = 0;
let verifySession = null;
let pendingAttendanceImage = null;
let pendingAttendanceName = '--';
let announcementTimer = null;
let lastSpokenMessage = '';
let manualCandidateTimer = null;
let batchReviewDraft = [];
let uploadCameraStream = null;
let uploadCapturedFile = null;
let latestWebcamResult = null;
const announcementCooldownMs = 5000;
const recognitionPauseMs = 1600;
const webcamFrameWidth = 720;
const webcamFrameQuality = 0.76;
const recognitionIntervalMs = 320;
const personAnnouncementCooldown = new Map();
let rosterFilters = { date: '', class_name: '全部班级' };

function setInlineUnknownAction(visible, message = '当前识别为陌生人，可以直接拍当前画面并录入系统。') {
  const box = document.querySelector('#inline-unknown-action');
  if (!box) return;
  box.hidden = !visible;
  const text = box.querySelector('p');
  if (text) text.textContent = message;
}

function setUploadResult(text, tone = 'muted') {
  const node = document.querySelector('#upload-person-result');
  if (!node) return;
  node.textContent = text;
  node.dataset.tone = tone;
}

function dataUrlToFile(dataUrl, filename = 'capture.jpg') {
  const [meta, base64] = dataUrl.split(',');
  if (!meta || !base64) throw new Error('图片数据无效');
  const mime = (meta.match(/data:(.*?);base64/) || [])[1] || 'image/jpeg';
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return new File([bytes], filename, { type: mime });
}

function fillUploadForm(values = {}) {
  const form = document.querySelector('#upload-person-form');
  if (!form) return;
  if (values.student_id != null) form.querySelector('input[name="student_id"]').value = values.student_id;
  if (values.name != null) form.querySelector('input[name="name"]').value = values.name;
  if (values.class_name != null) form.querySelector('input[name="class_name"]').value = values.class_name;
  if (values.unknown_id != null) document.querySelector('#upload-unknown-id').value = values.unknown_id;
}

function resetUploadFileInput() {
  const input = document.querySelector('#upload-person-file');
  if (input) input.value = '';
}

function setUploadPreview({ src = '', note = '', hasImage = false } = {}) {
  const card = document.querySelector('#capture-preview-card');
  const image = document.querySelector('#capture-preview-image');
  const empty = document.querySelector('#capture-preview-empty');
  const noteNode = document.querySelector('#capture-preview-note');
  if (card) card.dataset.hasImage = hasImage ? 'true' : 'false';
  if (image) {
    image.src = src || '';
    image.hidden = !hasImage;
  }
  if (empty) empty.hidden = hasImage;
  if (noteNode) noteNode.textContent = note || '你可以直接拍照，也可以选择陌生人抓拍记录进行转录入。';
}

function setUploadFile(file, previewUrl, note = '') {
  uploadCapturedFile = file;
  const dt = new DataTransfer();
  dt.items.add(file);
  const input = document.querySelector('#upload-person-file');
  if (input) input.files = dt.files;
  setUploadPreview({ src: previewUrl, note, hasImage: true });
}

function clearUploadSelection(message = '已清空当前待上传照片。') {
  uploadCapturedFile = null;
  resetUploadFileInput();
  document.querySelector('#upload-unknown-id').value = '';
  setUploadPreview({ hasImage: false, note: '你可以直接拍照，也可以选择陌生人抓拍记录进行转录入。' });
  setUploadResult(message, 'muted');
}

function captureVideoToDataUrl(videoSelector, canvasSelector) {
  const video = document.querySelector(videoSelector);
  const canvas = document.querySelector(canvasSelector);
  if (!video || !canvas || !video.videoWidth || !video.videoHeight) return null;
  const scale = Math.min(1, webcamFrameWidth / video.videoWidth);
  canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
  canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
  const ctx = canvas.getContext('2d');
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', webcamFrameQuality);
}

async function startUploadCamera() {
  if (uploadCameraStream) return;
  const video = document.querySelector('#upload-camera-video');
  const overlay = document.querySelector('#upload-camera-overlay');
  if (!video) return;
  uploadCameraStream = await navigator.mediaDevices.getUserMedia({
    video: {
      width: { ideal: 1280 },
      height: { ideal: 720 },
      facingMode: 'user',
    },
    audio: false,
  });
  video.srcObject = uploadCameraStream;
  await video.play();
  if (overlay) overlay.style.display = 'none';
  setUploadResult('拍照摄像头已打开，可以点击拍照，或在首页识别到陌生人后按 K 快速抓拍。', 'success');
}

function stopUploadCamera() {
  if (uploadCameraStream) {
    uploadCameraStream.getTracks().forEach((track) => track.stop());
    uploadCameraStream = null;
  }
  const video = document.querySelector('#upload-camera-video');
  const overlay = document.querySelector('#upload-camera-overlay');
  if (video) video.srcObject = null;
  if (overlay) overlay.style.display = 'grid';
}

function captureUploadPhoto() {
  const dataUrl = captureVideoToDataUrl('#upload-camera-video', '#upload-camera-canvas');
  if (!dataUrl) throw new Error('请先打开拍照摄像头');
  const file = dataUrlToFile(dataUrl, `capture_${Date.now()}.jpg`);
  document.querySelector('#upload-unknown-id').value = '';
  setUploadFile(file, dataUrl, '当前照片来自网页拍照，提交后会直接入库并生成特征。');
  setUploadResult('拍照成功，请填写学号、姓名、班级后提交。', 'success');
}

function useUnknownForUpload(button) {
  const wrapper = button.closest('.convert-form');
  if (!wrapper) return;
  const unknownId = wrapper.dataset.unknownId || '';
  const snapshotUrl = wrapper.dataset.snapshotUrl || '';
  const studentId = wrapper.querySelector('.convert-student-id')?.value?.trim() || '';
  const name = wrapper.querySelector('.convert-name')?.value?.trim() || '';
  const className = wrapper.querySelector('.convert-class')?.value?.trim() || '默认班级';
  fillUploadForm({ student_id: studentId, name, class_name: className, unknown_id: unknownId });
  uploadCapturedFile = null;
  resetUploadFileInput();
  setUploadPreview({
    src: snapshotUrl,
    hasImage: Boolean(snapshotUrl),
    note: `当前使用的是陌生人抓拍记录 #${unknownId}，提交后会直接转录入人员库。`,
  });
  setUploadResult(`已带入陌生人记录 #${unknownId}，补全信息后可直接提交。`, 'success');
  document.querySelector('#upload-person-form')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function triggerQuickUnknownCapture() {
  if (!latestWebcamResult || latestWebcamResult.matched) {
    throw new Error('当前没有陌生人画面可快捷录入');
  }
  const dataUrl = latestWebcamResult.imageBase64 || captureFrameBase64();
  if (!dataUrl) throw new Error('当前没有可用的摄像头画面');
  const file = dataUrlToFile(dataUrl, `quick_unknown_${Date.now()}.jpg`);
  setUploadFile(file, dataUrl, '当前照片来自首页快捷抓拍，填写资料后提交即可直接入库。');
  fillUploadForm({ student_id: '', name: '', class_name: '默认班级', unknown_id: '' });
  setUploadResult('已从首页抓取当前陌生人画面，请填写学号、姓名、班级后提交。', 'success');
  window.location.href = '/import-center#upload-person-form';
}

function openQuickEnrollModal() {
  const modal = document.querySelector('#quick-enroll-modal');
  if (!modal) return;
  if (!latestWebcamResult || latestWebcamResult.matched) throw new Error('请先让首页摄像头识别到陌生人');
  const dataUrl = latestWebcamResult.imageBase64 || captureFrameBase64();
  if (!dataUrl) throw new Error('当前没有可用的摄像头画面');
  const file = dataUrlToFile(dataUrl, `quick_modal_${Date.now()}.jpg`);
  setUploadFile(file, dataUrl, '当前照片来自首页快捷抓拍，填写完成后可直接入库。');
  const preview = document.querySelector('#quick-enroll-preview');
  if (preview) preview.src = dataUrl;
  fillUploadForm({ student_id: '', name: '', class_name: '默认班级', unknown_id: '' });
  const sid = document.querySelector('#quick-enroll-student-id');
  const name = document.querySelector('#quick-enroll-name');
  const cls = document.querySelector('#quick-enroll-class-name');
  if (sid) sid.value = '';
  if (name) name.value = '';
  if (cls) cls.value = '默认班级';
  modal.hidden = false;
  sid?.focus();
}

function closeQuickEnrollModal() {
  const modal = document.querySelector('#quick-enroll-modal');
  if (modal) modal.hidden = true;
}

async function submitQuickEnroll() {
  const sid = document.querySelector('#quick-enroll-student-id')?.value?.trim() || '';
  const name = document.querySelector('#quick-enroll-name')?.value?.trim() || '';
  const cls = document.querySelector('#quick-enroll-class-name')?.value?.trim() || '默认班级';
  if (!sid || !name) throw new Error('请填写学号和姓名');
  if (!(uploadCapturedFile instanceof File) || !uploadCapturedFile.size) {
    throw new Error('当前没有可提交的抓拍照片');
  }
  const formData = new FormData();
  formData.append('student_id', sid);
  formData.append('name', name);
  formData.append('class_name', cls);
  formData.append('file', uploadCapturedFile, uploadCapturedFile.name || `quick_${Date.now()}.jpg`);
  await handleUploadPerson({ preserveForm: true, formData });
  closeQuickEnrollModal();
  clearUploadSelection('新人已完成快捷入库。');
  showSuccessOverlay(name, '新人已拍照入库，可立即参与识别', 'success');
}

async function refreshPersonsCount() {
  try {
    const persons = await api('/api/persons');
    const t = document.querySelector('#total-people');
    if (t) t.textContent = persons.length;
  } catch (error) { console.error(error); }
}

async function refreshRegistrySummary() {
  try {
    const summary = await api('/api/face-registry/summary');
    const t = document.querySelector('#embedded-people');
    if (t) t.textContent = summary.embedded_persons;
    updateRegistryStatus(summary.total_persons, summary.embedded_persons);
  } catch (error) { console.error(error); }
}

function badgeText(status) {
  if (status === 'signed') return '签到成功';
  if (status === 'already_signed') return '重复签到';
  if (status === 'await_liveness') return '待验证';
  if (status === 'unknown') return '陌生人';
  return status || '--';
}

function statusText(status, reason = '') {
  if (status === 'signed') return '签到成功';
  if (status === 'already_signed') return '今日已签到';
  if (status === 'unknown') return reason || '陌生人';
  if (status === 'await_liveness') return '等待稳定停留';
  return status || '--';
}

function rosterQuery() {
  const p = new URLSearchParams();
  if (rosterFilters.date) p.set('date', rosterFilters.date);
  if (rosterFilters.class_name && rosterFilters.class_name !== '全部班级') p.set('class_name', rosterFilters.class_name);
  const q = p.toString();
  return q ? `?${q}` : '';
}

function renderRosterRows(items, mode) {
  if (!items.length) {
    return mode === 'signed'
      ? '<tr><td colspan="5" class="empty-state">当前筛选下还没有人签到</td></tr>'
      : '<tr><td colspan="3" class="empty-state">当前筛选下所有人都已签到</td></tr>';
  }
  if (mode === 'signed') {
    return items.map((item) => `
      <tr>
        <td>${item.student_id}</td>
        <td>${item.name}</td>
        <td>${item.class_name || '--'}</td>
        <td>${item.signed_at || '--'}</td>
        <td><span class="badge badge-${item.status}">${badgeText(item.status)}</span></td>
      </tr>
    `).join('');
  }
  return items.map((item) => `
    <tr>
      <td>${item.student_id}</td>
      <td>${item.name}</td>
      <td>${item.class_name || '--'}</td>
    </tr>
  `).join('');
}

function syncFilterControls() {
  const d = document.querySelector('#roster-date');
  const c = document.querySelector('#roster-class');
  const l = document.querySelector('#roster-date-label');
  if (d) d.value = rosterFilters.date;
  if (c) c.value = rosterFilters.class_name || '全部班级';
  if (l) l.textContent = rosterFilters.date || '今日';
}

async function refreshAttendanceRoster() {
  try {
    const roster = await api(`/api/attendance/roster${rosterQuery()}`);
    const sb = document.querySelector('#signed-roster-body');
    const ub = document.querySelector('#unsigned-roster-body');
    const sc = document.querySelector('#signed-count-tag');
    const uc = document.querySelector('#unsigned-count-tag');
    const st = document.querySelector('#signed-today');
    const ut = document.querySelector('#unsigned-today');
    if (sb) sb.innerHTML = renderRosterRows(roster.signed, 'signed');
    if (ub) ub.innerHTML = renderRosterRows(roster.unsigned, 'unsigned');
    if (sc) sc.textContent = `${roster.signed_count} 人`;
    if (uc) uc.textContent = `${roster.unsigned_count} 人`;
    if (st) st.textContent = roster.signed_count;
    if (ut) ut.textContent = roster.unsigned_count;
    if (roster.class_name) rosterFilters.class_name = roster.class_name;
    syncFilterControls();
  } catch (error) { console.error(error); }
}

function setCameraStatus(text, mode = 'idle', detail = '') {
  const s = document.querySelector('#camera-status-text');
  const t = document.querySelector('#camera-mode-tag');
  const o = document.querySelector('#camera-overlay');
  const card = document.querySelector('#camera-health-card');
  const detailNode = document.querySelector('#camera-status-detail');
  if (s) s.textContent = text;
  if (t) t.textContent = mode;
  if (o) o.style.display = mode === 'running' ? 'none' : 'grid';
  if (card) card.dataset.state = mode;
  if (detailNode && detail) detailNode.textContent = detail;
}

function setNetworkStatus() {
  const card = document.querySelector('#network-status-card');
  const text = document.querySelector('#network-status-text');
  const detail = document.querySelector('#network-status-detail');
  const online = navigator.onLine;
  if (card) card.dataset.state = online ? 'online' : 'offline';
  if (text) text.textContent = online ? '在线' : '离线';
  if (detail) detail.textContent = online ? '服务连接正常，可实时提交签到' : '网络已断开，暂时无法提交签到';
}

function setRecognitionPauseStatus(text, detail = '', state = 'ready') {
  const status = document.querySelector('#recognition-pause-text');
  const detailNode = document.querySelector('#recognition-pause-detail');
  const card = document.querySelector('#pause-status-card');
  if (status) status.textContent = text;
  if (detailNode && detail) detailNode.textContent = detail;
  if (card) card.dataset.state = state;
}

function renderBatchReviewTable(rows = []) {
  const panel = document.querySelector('#batch-review-panel');
  const body = document.querySelector('#batch-review-body');
  const count = document.querySelector('#batch-review-count');
  if (!panel || !body || !count) return;

  if (!rows.length) {
    batchReviewDraft = [];
    body.innerHTML = '';
    count.textContent = '0 selected';
    panel.hidden = true;
    return;
  }

  batchReviewDraft = rows;
  count.textContent = `${rows.length} selected`;
  body.innerHTML = rows.map((row, index) => `
    <tr>
      <td>${row.id}</td>
      <td class="path-cell">${row.snapshot_path || '--'}</td>
      <td><input type="text" class="batch-review-student-id" data-index="${index}" value="${row.student_id}" /></td>
      <td><input type="text" class="batch-review-name" data-index="${index}" value="${row.name}" /></td>
      <td><input type="text" class="batch-review-class" data-index="${index}" value="${row.class_name}" /></td>
    </tr>
  `).join('');
  panel.hidden = false;
}

function syncBatchDraftFromInputs() {
  const studentInputs = document.querySelectorAll('.batch-review-student-id');
  const nameInputs = document.querySelectorAll('.batch-review-name');
  const classInputs = document.querySelectorAll('.batch-review-class');
  studentInputs.forEach((input) => {
    const idx = Number(input.dataset.index);
    if (batchReviewDraft[idx]) batchReviewDraft[idx].student_id = input.value.trim();
  });
  nameInputs.forEach((input) => {
    const idx = Number(input.dataset.index);
    if (batchReviewDraft[idx]) batchReviewDraft[idx].name = input.value.trim();
  });
  classInputs.forEach((input) => {
    const idx = Number(input.dataset.index);
    if (batchReviewDraft[idx]) batchReviewDraft[idx].class_name = input.value.trim() || '默认班级';
  });
}

function buildBatchReviewDraft() {
  const checked = Array.from(document.querySelectorAll('.unknown-select:checked'));
  const resultNode = document.querySelector('#batch-convert-result');
  const studentPrefix = document.querySelector('#batch-student-id-prefix')?.value?.trim() || 'NEW';
  const namePrefix = document.querySelector('#batch-name-prefix')?.value?.trim() || '新人';
  const className = document.querySelector('#batch-class-name')?.value?.trim() || '默认班级';
  if (!checked.length) throw new Error('请先勾选至少一条陌生人记录');

  const rows = checked.map((input, index) => ({
    id: input.dataset.unknownId,
    snapshot_path: input.dataset.snapshotPath || '',
    student_id: `${studentPrefix}${String(index + 1).padStart(3, '0')}`,
    name: `${namePrefix}${index + 1}`,
    class_name: className,
  }));

  renderBatchReviewTable(rows);
  if (resultNode) resultNode.textContent = `已生成 ${rows.length} 条草稿，请先检查再导入。`;
}

function clearBatchReview() {
  renderBatchReviewTable([]);
  const resultNode = document.querySelector('#batch-convert-result');
  if (resultNode) resultNode.textContent = '批量导入草稿已清空。';
}

function updateRegistryStatus(totalPersons = 0, embeddedPersons = 0, forceMessage = '') {
  const panel = document.querySelector('#registry-panel');
  const tag = document.querySelector('#registry-status-tag');
  const title = document.querySelector('#registry-status-title');
  const detail = document.querySelector('#registry-status-detail');
  if (!panel || !tag || !title || !detail) return;

  if (forceMessage) {
    panel.dataset.state = 'working';
    tag.textContent = '处理中';
    title.textContent = forceMessage;
    detail.textContent = '请稍等，完成后会自动刷新状态。';
    return;
  }

  if (!totalPersons) {
    panel.dataset.state = 'warning';
    tag.textContent = '未导入';
    title.textContent = '当前还没有人员数据';
    detail.textContent = '先把人员照片放入 photos，点击“导入 photos 人员”，再生成人脸特征库。';
    return;
  }

  if (embeddedPersons >= totalPersons) {
    panel.dataset.state = 'ready';
    tag.textContent = '已完成';
    title.textContent = `人脸特征库已完成：${embeddedPersons}/${totalPersons}`;
    detail.textContent = '可以直接开始摄像头签到；新增人员后记得重新生成人脸特征库。';
    return;
  }

  panel.dataset.state = 'warning';
  tag.textContent = '未完成';
  title.textContent = `人脸特征库未完成：${embeddedPersons}/${totalPersons}`;
  detail.textContent = '说明仍有人没有特征，请点击“重新生成人脸特征库”完成后再签到。';
}

function renderManualCandidates(items = []) {
  const list = document.querySelector('#manual-candidate-list');
  if (!list) return;
  if (!items.length) {
    list.innerHTML = '';
    list.dataset.visible = 'false';
    return;
  }
  list.dataset.visible = 'true';
  list.innerHTML = items.map((item) => `
    <button type="button" class="manual-candidate-item" data-action="pick-manual-candidate" data-value="${item.student_id}">
      <strong>${item.name}</strong>
      <span>${item.student_id} · ${item.class_name || '--'}</span>
    </button>
  `).join('');
}

async function fetchManualCandidates(keyword) {
  if (!keyword.trim()) {
    renderManualCandidates([]);
    return;
  }
  try {
    const items = await api(`/api/attendance/manual-candidates?keyword=${encodeURIComponent(keyword)}`);
    renderManualCandidates(items);
  } catch (error) {
    console.error(error);
  }
}

function setVerifyInstruction(text) {
  const t = document.querySelector('#liveness-instruction');
  if (t) t.textContent = text;
}

function setCountdown(text, ready = false, name = '--') {
  const pill = document.querySelector('#countdown-pill');
  const manualBtn = document.querySelector('#manual-confirm-btn');
  if (pill) {
    pill.textContent = text;
    pill.classList.toggle('ready', ready);
  }
  if (manualBtn) {
    manualBtn.disabled = !ready;
    manualBtn.classList.toggle('ready', ready);
    manualBtn.textContent = ready ? `确认签到（${name}）` : '确认签到（--）';
  }
}

function updateVerifySteps(stage = 'idle') {
  const face = document.querySelector('#step-left');
  const hold = document.querySelector('#step-right');
  const pass = document.querySelector('#step-pass');
  [face, hold, pass].forEach((n) => n?.classList.remove('active', 'done'));
  if (stage === 'face') face?.classList.add('active');
  if (stage === 'hold') { face?.classList.add('done'); hold?.classList.add('active'); }
  if (stage === 'pass') { face?.classList.add('done'); hold?.classList.add('done'); pass?.classList.add('done'); }
}

function hideSuccessOverlay() {
  const overlay = document.querySelector('#success-overlay');
  if (announcementTimer) {
    clearTimeout(announcementTimer);
    announcementTimer = null;
  }
  if (overlay) overlay.hidden = true;
}

function speakAnnouncement(text) {
  if (!('speechSynthesis' in window) || !text || text === lastSpokenMessage) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = 'zh-CN';
  utterance.rate = 1;
  utterance.pitch = 1;
  utterance.volume = 1;
  lastSpokenMessage = text;
  window.speechSynthesis.speak(utterance);
  setTimeout(() => {
    if (lastSpokenMessage === text) lastSpokenMessage = '';
  }, 1800);
}

function showSuccessOverlay(name, message, tone = 'success') {
  const overlay = document.querySelector('#success-overlay');
  const kicker = document.querySelector('#success-kicker');
  const nameNode = document.querySelector('#success-name');
  const messageNode = document.querySelector('#success-message');
  if (!overlay || !kicker || !nameNode || !messageNode) return;
  overlay.hidden = false;
  overlay.dataset.tone = tone;
  kicker.textContent = tone === 'repeat' ? '今日状态' : tone === 'unknown' ? '访客提醒' : '签到提醒';
  nameNode.textContent = name || '当前人员';
  messageNode.textContent = message;
  if (announcementTimer) clearTimeout(announcementTimer);
  announcementTimer = setTimeout(() => {
    overlay.hidden = true;
  }, 3200);
}

function announcementKey(result, fallbackMessage = '') {
  return `${result.student_id || result.name || 'unknown'}::${result.status || fallbackMessage}`;
}

function shouldAnnounce(result, fallbackMessage = '') {
  const key = announcementKey(result, fallbackMessage);
  const now = Date.now();
  const lastTime = personAnnouncementCooldown.get(key) || 0;
  if (now - lastTime < announcementCooldownMs) return false;
  personAnnouncementCooldown.set(key, now);
  if (personAnnouncementCooldown.size > 50) {
    for (const [entryKey, entryTime] of personAnnouncementCooldown.entries()) {
      if (now - entryTime > announcementCooldownMs * 3) {
        personAnnouncementCooldown.delete(entryKey);
      }
    }
  }
  return true;
}

function renderRecognitionResult(result) {
  const card = document.querySelector('#recognition-result-card');
  if (!card) return;
  const reasonText = result.reason || '';
  const title = result.matched ? '识别成功' : (reasonText ? '暂未通过识别' : '陌生人');
  card.innerHTML = `
    <p class="identity-label">当前状态</p>
    <h3>${title}</h3>
    <ul>
      <li>姓名：${result.name || '--'}</li>
      <li>学号：${result.student_id || '--'}</li>
      <li>相似度：${result.similarity == null ? '--' : Number(result.similarity).toFixed(4)}</li>
      <li>签到结果：${statusText(result.status, reasonText)}</li>
    </ul>
    <div class="inline-unknown-action" id="inline-unknown-action" ${result.status === 'unknown' && !reasonText ? '' : 'hidden'}>
      <p>当前识别为陌生人，可以直接拍当前画面并录入系统。</p>
      <div class="guidance-actions">
        <button class="primary-btn" type="button" data-action="quick-capture-unknown">立即录入这个陌生人</button>
        <small>也可以按 <kbd>K</kbd> 快捷抓拍</small>
      </div>
    </div>
  `;

  if (result.status !== 'unknown' || reasonText) setInlineUnknownAction(false);

  if (result.status === 'signed' || result.status === 'already_signed') {
    const overlayMessage = result.status === 'already_signed' ? '今日已签到' : '签到成功';
    const tone = result.status === 'already_signed' ? 'repeat' : 'success';
    if (shouldAnnounce(result, overlayMessage)) {
      showSuccessOverlay(result.name || '当前人员', overlayMessage, tone);
    }
  }

  if (result.status === 'unknown') {
    if (!reasonText && shouldAnnounce(result, '陌生人')) {
      showSuccessOverlay('陌生人', '未在签到库中，请到批量导入页处理', 'unknown');
    }
    setVerifyInstruction(reasonText || '当前是陌生人：可去“批量导入”页面转录入，或先导入 photos 后重建特征库');
  }
}

async function handleManualAttendance() {
  const input = document.querySelector('#manual-attendance-keyword');
  const resultNode = document.querySelector('#manual-attendance-result');
  const keyword = input?.value?.trim() || '';
  if (!keyword) throw new Error('请输入学号或姓名');
  if (resultNode) resultNode.textContent = '正在补签到...';
  const result = await api('/api/attendance/manual', {
    method: 'POST',
    body: JSON.stringify({ keyword }),
  });
  renderManualCandidates([]);
  if (resultNode) {
    resultNode.textContent = `${result.name}（${result.student_id}）${result.status === 'already_signed' ? '今日已签到' : `已于 ${result.signed_at} 补签到`}`;
  }
  renderRecognitionResult({
    matched: true,
    name: result.name,
    student_id: result.student_id,
    similarity: null,
    status: result.status,
  });
  const overlayMessage = result.status === 'already_signed' ? '今日已签到' : '补签到成功';
  const overlayTone = result.status === 'already_signed' ? 'repeat' : 'success';
  showSuccessOverlay(result.name, overlayMessage, overlayTone);
  speakAnnouncement(`${result.name}${overlayMessage}`);
  if (input) input.value = '';
  await refreshAttendanceRoster();
}

async function handleImportPhotos() {
  const r = await api('/api/import/photos', { method: 'POST' });
  await refreshPersonsCount();
  await refreshRegistrySummary();
  alert(`导入完成：新增 ${r.created} 人，重复 ${r.duplicates} 人。新增人员后请记得点击“生成人脸特征库”`);
}

async function buildRegistry() {
  updateRegistryStatus(0, 0, '正在生成人脸特征库...');
  const r = await api('/api/face-registry/rebuild', { method: 'POST' });
  await refreshPersonsCount();
  await refreshRegistrySummary();

  const lines = [
    `特征库完成：本次新生成 ${r.processed} 人，跳过 ${r.skipped || 0} 人，总人数 ${r.total}。`,
  ];

  if (r.failed.length) {
    lines.push('', '以下人员仍未成功生成人脸特征：');
    r.failed.forEach((item, index) => {
      lines.push(`${index + 1}. ${item.name}（${item.student_id}）：${item.reason}`);
    });
  }

  alert(lines.join('\n'));
}

async function exportAttendance() {
  window.open(`/api/attendance/export${rosterQuery()}`, '_blank');
}

async function recognizeImage() {
  const input = document.querySelector('#recognition-file');
  const file = input?.files?.[0];
  if (!file) throw new Error('请先选择一张图片');
  const formData = new FormData();
  formData.append('file', file);
  const response = await fetch('/api/recognize/image', { method: 'POST', body: formData });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || '识别失败');
  renderRecognitionResult(data);
  refreshAttendanceRoster();
}

async function convertUnknown(button) {
  const w = button.closest('.convert-form');
  const id = w?.dataset?.unknownId;
  const sid = w?.querySelector('.convert-student-id')?.value?.trim();
  const name = w?.querySelector('.convert-name')?.value?.trim();
  const cls = w?.querySelector('.convert-class')?.value?.trim() || '默认班级';
  if (!id || !sid || !name) throw new Error('请填写学号和姓名');
  const r = await api(`/api/unknown/${id}/convert`, { method: 'POST', body: JSON.stringify({ student_id: sid, name, class_name: cls }) });
  alert(`转录入成功：${r.name}（${r.student_id}）`);
  window.location.reload();
}

async function savePersonClass(button) {
  const id = button.dataset.personId;
  const row = button.closest('tr');
  const input = row?.querySelector('.person-class-input');
  const cls = input?.value?.trim() || '默认班级';
  if (!id) throw new Error('缺少人员 ID');
  const r = await api(`/api/persons/${id}/class`, { method: 'PATCH', body: JSON.stringify({ class_name: cls }) });
  if (input) input.value = r.class_name || '默认班级';
  alert(`已保存 ${r.name} 的班级：${r.class_name || '默认班级'}`);
}

async function handleUploadPerson(options = {}) {
  const { preserveForm = false, formData: providedFormData = null } = options;
  const form = document.querySelector('#upload-person-form');
  const formData = providedFormData || (form ? new FormData(form) : new FormData());
  const hasUnknownId = String(formData.get('unknown_id') || '').trim();
  const file = formData.get('file');
  if (!hasUnknownId && (!(file instanceof File) || !file.size)) {
    throw new Error('请先拍照、选择本地图片，或带入一条陌生人抓拍记录');
  }
  setUploadResult('正在上传并生成人脸特征...', 'muted');
  const response = await fetch('/api/persons/upload', { method: 'POST', body: formData });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    setUploadResult(data.detail || '上传失败', 'error');
    throw new Error(data.detail || '上传失败');
  }
  setUploadResult(`${data.name}（${data.student_id}）已入库，可立即参与签到`, 'success');
  if (form && !preserveForm) {
    form.reset();
    clearUploadSelection('已完成入库，当前照片已清空。');
  }
  if (!preserveForm && !form) {
    uploadCapturedFile = null;
  }
  await refreshPersonsCount();
  await refreshRegistrySummary();
  return data;
}

async function handleBatchConvertUnknown() {
  const resultNode = document.querySelector('#batch-convert-result');
  syncBatchDraftFromInputs();
  if (!batchReviewDraft.length) throw new Error('请先生成批量导入草稿');

  const invalid = batchReviewDraft.find((row) => !row.id || !row.student_id || !row.name);
  if (invalid) throw new Error('草稿中存在未填写完整的学号或姓名');

  if (resultNode) resultNode.textContent = `正在批量导入 ${batchReviewDraft.length} 条陌生人记录...`;

  let success = 0;
  const failed = [];
  for (const row of batchReviewDraft) {
    try {
      await api(`/api/unknown/${row.id}/convert`, {
        method: 'POST',
        body: JSON.stringify({
          student_id: row.student_id,
          name: row.name,
          class_name: row.class_name,
        }),
      });
      success += 1;
    } catch (error) {
      failed.push(`ID ${row.id}: ${error.message}`);
    }
  }

  if (resultNode) {
    resultNode.textContent = failed.length
      ? `批量导入完成：成功 ${success} 条，失败 ${failed.length} 条。${failed.join('；')}`
      : `批量导入完成：成功 ${success} 条。`;
  }
  window.location.reload();
}

function captureFrameBase64() {
  return captureVideoToDataUrl('#webcam-video', '#webcam-canvas');
}

function centerX(bbox) {
  return (bbox[0] + bbox[2]) / 2;
}

function shouldCompleteVerification(result) {
  if (!verifySession || !result.matched || !result.bbox) return false;
  const center = centerX(result.bbox);
  const drift = Math.abs(center - verifySession.baseline);
  const withinRange = drift <= verifySession.maxDrift;

  if (!withinRange) {
    verifySession.holdStartedAt = null;
    pendingAttendanceImage = null;
    pendingAttendanceName = '--';
    setVerifyInstruction('请尽量正对镜头，轻微侧脸和戴眼镜也可以尝试靠近一些');
    setCountdown('请回到取景框中央');
    updateVerifySteps('face');
    return false;
  }

  if (!verifySession.holdStartedAt) {
    verifySession.holdStartedAt = Date.now();
    pendingAttendanceImage = result.imageBase64;
    pendingAttendanceName = result.name || '--';
    setVerifyInstruction('识别成功，准备签到');
    setCountdown('倒计时 1 秒', true, pendingAttendanceName);
    updateVerifySteps('hold');
    return false;
  }

  const remainingMs = Math.max(0, 900 - (Date.now() - verifySession.holdStartedAt));
  const seconds = Math.max(1, Math.ceil(remainingMs / 1000));
  pendingAttendanceImage = result.imageBase64;
  pendingAttendanceName = result.name || '--';
  setVerifyInstruction('识别成功，准备签到');
  setCountdown(`倒计时 ${seconds} 秒`, true, pendingAttendanceName);

  if (remainingMs <= 0) {
    setVerifyInstruction('倒计时结束，正在自动签到');
    setCountdown('自动签到中...', false);
    updateVerifySteps('pass');
    return true;
  }

  return false;
}

async function submitAttendance(imageBase64) {
  const r = await api('/api/recognize/webcam', {
    method: 'POST',
    body: JSON.stringify({ image_base64: imageBase64, mode: 'attendance', liveness_passed: true }),
  });
  renderRecognitionResult(r);
  refreshAttendanceRoster();
  verifySession = null;
  pendingAttendanceImage = null;
  pendingAttendanceName = '--';
  webcamPausedUntil = Date.now() + recognitionPauseMs;
  setCountdown('签到完成', false);
  setRecognitionPauseStatus('暂停识别 2 秒', '签到成功后自动缓冲，避免连续触发', 'paused');
  const overlayMessage = r.status === 'already_signed' ? '今日已签到' : '签到成功';
  const tone = r.status === 'already_signed' ? 'repeat' : 'success';
  if (shouldAnnounce(r, overlayMessage)) {
    showSuccessOverlay(r.name || '当前人员', overlayMessage, tone);
    speakAnnouncement(`${r.name || '这位同学'}${overlayMessage}`);
  }
}

async function manualConfirmAttendance() {
  if (!pendingAttendanceImage) throw new Error('当前还没有可确认的签到');
  setVerifyInstruction(`正在手动确认 ${pendingAttendanceName} 的签到`);
  setCountdown('手动签到中...', false);
  updateVerifySteps('pass');
  await submitAttendance(pendingAttendanceImage);
}

async function recognizeWebcamFrame() {
  if (webcamBusy) return;
  if (Date.now() < webcamPausedUntil) {
    const left = Math.max(1, Math.ceil((webcamPausedUntil - Date.now()) / 1000));
    setRecognitionPauseStatus(`暂停识别 ${left} 秒`, '签到成功后自动缓冲，避免连续触发', 'paused');
    return;
  }
  setRecognitionPauseStatus('实时识别中', '当前每 0.32 秒采样一次，兼顾速度和稳定性', 'ready');
  const imageBase64 = captureFrameBase64();
  if (!imageBase64) return;
  webcamBusy = true;
  try {
    const r = await api('/api/recognize/webcam', {
      method: 'POST',
      body: JSON.stringify({ image_base64: imageBase64, mode: 'preview', liveness_passed: false }),
    });
    r.imageBase64 = imageBase64;
    latestWebcamResult = r;
    renderRecognitionResult(r);

    if (!r.matched) {
      verifySession = null;
      pendingAttendanceImage = null;
      pendingAttendanceName = '--';
      setVerifyInstruction(r.reason || '未识别到库内人员，请尽量靠近镜头、补光并保持脸部在框内');
      setCountdown('等待识别');
      updateVerifySteps('idle');
      return;
    }

    if (!verifySession || verifySession.studentId !== r.student_id) {
      verifySession = {
        studentId: r.student_id,
        baseline: centerX(r.bbox),
        maxDrift: Math.max((r.bbox[2] - r.bbox[0]) * 0.2, 24),
        holdStartedAt: Date.now() - 250,
      };
      pendingAttendanceImage = imageBase64;
      pendingAttendanceName = r.name || '--';
      setVerifyInstruction(`已识别到 ${r.name}，请保持脸部在框内，系统将快速完成签到`);
      setCountdown('准备快速签到', true, pendingAttendanceName);
      updateVerifySteps('face');
      return;
    }

    if (shouldCompleteVerification(r)) {
      await submitAttendance(imageBase64);
    }
  } catch (error) { console.error(error); } finally { webcamBusy = false; }
}

async function startCamera() {
  hideSuccessOverlay();
  webcamPausedUntil = 0;
  latestWebcamResult = null;
  if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel();
    const warmup = new SpeechSynthesisUtterance('摄像头已启动');
    warmup.lang = 'zh-CN';
    warmup.volume = 0;
    window.speechSynthesis.speak(warmup);
  }
  if (webcamStream) return;
  const v = document.querySelector('#webcam-video');
  if (!v) return;
  webcamStream = await navigator.mediaDevices.getUserMedia({
    video: {
      width: { ideal: 1280 },
      height: { ideal: 720 },
      facingMode: 'user',
      frameRate: { ideal: 24, max: 30 },
    },
    audio: false,
  });
  v.srcObject = webcamStream;
  await v.play();
  verifySession = null;
  pendingAttendanceImage = null;
  pendingAttendanceName = '--';
  setVerifyInstruction('等待识别到人脸后开始轻量验证');
  setCountdown('等待识别');
  updateVerifySteps('idle');
  setCameraStatus('摄像头运行中', 'running', '摄像头已授权，正在实时分析画面；室外、侧脸、眼镜场景已增强');
  setRecognitionPauseStatus('实时识别中', '当前每 0.32 秒采样一次，兼顾速度和稳定性', 'ready');
  if (webcamTimer) clearInterval(webcamTimer);
  webcamTimer = setInterval(recognizeWebcamFrame, recognitionIntervalMs);
}

function stopCamera() {
  if (webcamTimer) { clearInterval(webcamTimer); webcamTimer = null; }
  if (webcamStream) { webcamStream.getTracks().forEach((track) => track.stop()); webcamStream = null; }
  verifySession = null;
  latestWebcamResult = null;
  setInlineUnknownAction(false);
  pendingAttendanceImage = null;
  pendingAttendanceName = '--';
  webcamPausedUntil = 0;
  personAnnouncementCooldown.clear();
  hideSuccessOverlay();
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  const v = document.querySelector('#webcam-video');
  if (v) v.srcObject = null;
  setVerifyInstruction('等待识别到人脸后开始轻量验证');
  setCountdown('已停止');
  updateVerifySteps('idle');
  setCameraStatus('摄像头已停止', 'stopped', '已停止采集画面，可重新启动摄像头');
  setRecognitionPauseStatus('识别未启动', '启动摄像头后进入实时识别', 'idle');
}

function applyRosterFilter() {
  rosterFilters.date = document.querySelector('#roster-date')?.value || '';
  rosterFilters.class_name = document.querySelector('#roster-class')?.value || '全部班级';
  refreshAttendanceRoster();
}

function resetRosterFilter() {
  rosterFilters = { date: '', class_name: '全部班级' };
  syncFilterControls();
  refreshAttendanceRoster();
}

document.addEventListener('click', async (event) => {
  const candidate = event.target.closest('[data-action="pick-manual-candidate"]');
  if (candidate) {
    const input = document.querySelector('#manual-attendance-keyword');
    if (input) input.value = candidate.dataset.value || '';
    renderManualCandidates([]);
    return;
  }
  const target = event.target.closest('[data-action]');
  if (!target) return;
  const action = target.getAttribute('data-action');
  try {
    if (action === 'import-photos') await handleImportPhotos();
    if (action === 'build-registry') await buildRegistry();
    if (action === 'recognize-image') await recognizeImage();
    if (action === 'start-camera') await startCamera();
    if (action === 'stop-camera') stopCamera();
    if (action === 'export-attendance') await exportAttendance();
    if (action === 'apply-roster-filter') applyRosterFilter();
    if (action === 'reset-roster-filter') resetRosterFilter();
    if (action === 'convert-unknown') await convertUnknown(target);
    if (action === 'save-person-class') await savePersonClass(target);
    if (action === 'upload-person') await handleUploadPerson();
    if (action === 'start-upload-camera') await startUploadCamera();
    if (action === 'stop-upload-camera') stopUploadCamera();
    if (action === 'capture-upload-photo') captureUploadPhoto();
    if (action === 'clear-upload-photo') clearUploadSelection();
    if (action === 'use-unknown-for-upload') useUnknownForUpload(target);
    if (action === 'quick-capture-unknown') openQuickEnrollModal();
    if (action === 'close-quick-enroll') closeQuickEnrollModal();
    if (action === 'submit-quick-enroll') await submitQuickEnroll();
    if (action === 'build-batch-review') buildBatchReviewDraft();
    if (action === 'batch-convert-unknown') await handleBatchConvertUnknown();
    if (action === 'clear-batch-review') clearBatchReview();
    if (action === 'manual-confirm-attendance') await manualConfirmAttendance();
    if (action === 'manual-attendance') await handleManualAttendance();
  } catch (error) { alert(error.message); }
});

window.addEventListener('online', setNetworkStatus);
window.addEventListener('offline', setNetworkStatus);

document.querySelector('#manual-attendance-keyword')?.addEventListener('input', (event) => {
  const value = event.target.value || '';
  if (manualCandidateTimer) clearTimeout(manualCandidateTimer);
  manualCandidateTimer = setTimeout(() => {
    fetchManualCandidates(value);
  }, 180);
});

document.querySelector('#upload-person-form')?.addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    await handleUploadPerson();
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector('#unknown-select-all')?.addEventListener('change', (event) => {
  const checked = event.target.checked;
  document.querySelectorAll('.unknown-select').forEach((item) => {
    item.checked = checked;
  });
});

document.querySelector('#manual-attendance-keyword')?.addEventListener('keydown', async (event) => {
  if (event.key === 'Enter') {
    event.preventDefault();
    try {
      await handleManualAttendance();
    } catch (error) {
      alert(error.message);
    }
  }
});

document.querySelector('#upload-person-file')?.addEventListener('change', (event) => {
  const file = event.target.files?.[0];
  if (!file) {
    uploadCapturedFile = null;
    setUploadPreview({ hasImage: false, note: '你可以直接拍照，也可以选择陌生人抓拍记录进行转录入。' });
    return;
  }
  document.querySelector('#upload-unknown-id').value = '';
  const previewUrl = URL.createObjectURL(file);
  uploadCapturedFile = file;
  setUploadPreview({ src: previewUrl, note: '当前照片来自本地文件选择，提交后会直接入库并生成特征。', hasImage: true });
  setUploadResult('已选择本地图片，请填写资料后提交。', 'success');
});

document.addEventListener('keydown', async (event) => {
  const activeTag = document.activeElement?.tagName;
  const typing = activeTag === 'INPUT' || activeTag === 'TEXTAREA' || document.activeElement?.isContentEditable;
  if (typing) return;

  if (event.key === 'k' || event.key === 'K') {
    event.preventDefault();
    try {
      await openQuickEnrollModal();
    } catch (error) {
      alert(error.message);
    }
  }

  if (event.key === 'Escape') {
    closeQuickEnrollModal();
  }
});

window.addEventListener('beforeunload', () => {
  hideSuccessOverlay();
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  stopCamera();
  stopUploadCamera();
});

syncFilterControls();
setNetworkStatus();
setCountdown('等待识别', false, '--');
setRecognitionPauseStatus('识别未启动', '启动摄像头后进入实时识别', 'idle');
refreshPersonsCount();
refreshRegistrySummary();
refreshAttendanceRoster();
setUploadPreview({ hasImage: false, note: '你可以直接拍照，也可以选择陌生人抓拍记录进行转录入。' });
