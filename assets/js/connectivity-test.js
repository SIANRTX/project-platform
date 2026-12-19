(function () {
  "use strict";
  var api = window.HKApi;
  var $ = function (id) { return document.getElementById(id); };
  var socket = null, room = null, activeBoard = null, tool = "pen", drawing = false, stroke = null;
  var reconnectTimer = null, reconnectAttempts = 0, intentionalSocketClose = false, reconnecting = false;
  var canvas = $("board"), ctx = canvas.getContext("2d");
  var status = $("connectionStatus");

  function setStatus(node, message, kind) {
    node.textContent = message;
    node.className = "status" + (kind ? " " + kind : "");
  }
  function showError(error) {
    setStatus(status, error && error.message ? error.message : String(error), "bad");
  }
  function requireLogin() {
    if (!api.token()) throw new Error("ابتدا در حساب آزمایشی وارد شو.");
  }
  function selectedBoard() {
    return room && room.boards.find(function (item) { return item.id === $("boardSelect").value; }) || activeBoard;
  }
  function drawBoard() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!activeBoard) return;
    var sx = canvas.width, sy = canvas.height;
    (activeBoard.strokes || []).forEach(function (item) {
      if (!item.points || !item.points.length) return;
      ctx.save();
      ctx.globalCompositeOperation = item.tool === "eraser" ? "destination-out" : "source-over";
      ctx.strokeStyle = item.color || "#202124";
      ctx.lineWidth = Math.max(1, Number(item.size) || 3) * (canvas.width / Math.max(1, canvas.getBoundingClientRect().width));
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      ctx.moveTo(item.points[0].x * sx, item.points[0].y * sy);
      item.points.slice(1).forEach(function (point) { ctx.lineTo(point.x * sx, point.y * sy); });
      if (item.points.length === 1) ctx.lineTo(item.points[0].x * sx + 0.1, item.points[0].y * sy + 0.1);
      ctx.stroke();
      ctx.restore();
    });
  }
  function renderBoards() {
    var picker = $("boardSelect");
    picker.innerHTML = "";
    (room.boards || []).forEach(function (item, index) {
      var option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.title || ("تخته " + (index + 1));
      picker.appendChild(option);
    });
    if (activeBoard && room.boards.some(function (item) { return item.id === activeBoard.id; })) picker.value = activeBoard.id;
    else activeBoard = room.boards[0] || null;
    if (activeBoard) picker.value = activeBoard.id;
    drawBoard();
  }
  function appendMessage(message) {
    var row = document.createElement("div");
    row.className = "msg";
    var author = document.createElement("b");
    author.textContent = message.author + ": ";
    var body = document.createElement("span");
    body.textContent = message.text;
    var time = document.createElement("small");
    time.textContent = new Date(message.created_at).toLocaleTimeString("fa-IR");
    row.appendChild(author); row.appendChild(body); row.appendChild(time);
    $("chatLog").appendChild(row);
    $("chatLog").scrollTop = $("chatLog").scrollHeight;
  }
  function renderMessages(messages) {
    $("chatLog").innerHTML = "";
    (messages || []).forEach(appendMessage);
  }
  function refreshRoom() {
    return api.getRoom(room.code).then(function (fresh) {
      room = fresh;
      activeBoard = room.boards.find(function (item) { return activeBoard && item.id === activeBoard.id; }) || room.boards[0] || null;
      renderBoards();
      renderMessages(room.messages || []);
    });
  }
  function handleEvent(event) {
    if (event.type === "ready") {
      room = event.room;
      activeBoard = room.boards[0] || null;
      $("roomPanel").classList.remove("hidden");
      $("chatPanel").classList.remove("hidden");
      $("emptyPanel").classList.add("hidden");
      $("roomTitleText").textContent = room.title;
      $("roomCodeText").textContent = room.code;
      $("roomCode").value = room.code;
      $("onlineCount").textContent = Number(event.online || 1).toLocaleString("fa-IR") + " اتصال زنده";
      renderBoards();
      renderMessages(room.messages || []);
      setStatus(status, "اتصال زنده برقرار شد؛ داده‌ها از سرور دریافت شدند.", "ok");
    } else if (event.type === "presence") {
      $("onlineCount").textContent = Number(event.online || 0).toLocaleString("fa-IR") + " اتصال زنده";
    } else if (event.type === "chat" && event.message) {
      appendMessage(event.message);
    } else if (event.type === "board_update" && event.board) {
      var index = room.boards.findIndex(function (item) { return item.id === event.board.id; });
      if (index >= 0) room.boards[index] = event.board;
      else room.boards.push(event.board);
      if (activeBoard && activeBoard.id === event.board.id) {
        activeBoard = event.board;
        drawBoard();
      }
    } else if (event.type === "refresh") {
      refreshRoom().catch(showError);
    } else if (event.type === "error") {
      setStatus(status, event.message || "خطای سرور", "bad");
    }
  }
  function enterRoom(nextRoom) {
    intentionalSocketClose = true;
    if (reconnectTimer) clearTimeout(reconnectTimer);
    reconnectTimer = null;
    if (socket) socket.close();
    socket = null;
    intentionalSocketClose = false;
    reconnectAttempts = 0;
    room = nextRoom;
    activeBoard = room.boards[0] || null;
    $("roomTitleText").textContent = room.title;
    $("roomCodeText").textContent = room.code;
    $("roomCode").value = room.code;
    $("roomPanel").classList.remove("hidden");
    $("chatPanel").classList.remove("hidden");
    $("emptyPanel").classList.add("hidden");
    renderBoards();
    renderMessages(room.messages || []);
    setStatus(status, "در حال ایجاد ارتباط زنده…");
    return openRoomSocket(false).catch(function (error) {
      setStatus(status, "اتصال اولیه برقرار نشد؛ تلاش مجدد خودکار انجام می‌شود. " + (error.message || ""), "bad");
      scheduleReconnect();
    });
  }
  function scheduleReconnect() {
    if (!room || intentionalSocketClose || reconnectTimer || !navigator.onLine) return;
    reconnectAttempts += 1;
    var delay = Math.min(30000, 1000 * Math.pow(2, Math.min(reconnectAttempts - 1, 5)));
    setStatus(status, "اتصال قطع شده؛ تلاش مجدد در " + Math.ceil(delay / 1000) + " ثانیه…", "bad");
    reconnectTimer = setTimeout(function () {
      reconnectTimer = null;
      openRoomSocket(true).catch(function () { scheduleReconnect(); });
    }, delay);
  }
  function openRoomSocket(isReconnect) {
    if (!room) return Promise.reject(new Error("کلاس فعالی وجود ندارد."));
    reconnecting = true;
    return api.connectRoom(room.code, handleEvent, function (message) {
      if (message === "متصل") {
        reconnectAttempts = 0;
        reconnecting = false;
        setStatus(status, "اتصال زنده برقرار شد.", "ok");
      } else {
        setStatus(status, "وضعیت اتصال: " + message, "bad");
        if (message === "قطع اتصال" || message === "خطای ارتباط") scheduleReconnect();
      }
    }).then(function (connection) {
      socket = connection;
      connection.addEventListener("close", function () {
        reconnecting = false;
        if (!intentionalSocketClose) scheduleReconnect();
      });
    }).catch(function (error) {
      reconnecting = false;
      throw error;
    });
  }
  window.addEventListener("online", function () {
    if (room && !reconnecting && (!socket || socket.readyState !== WebSocket.OPEN)) {
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = null;
      openRoomSocket(true).catch(scheduleReconnect);
    }
  });
  window.addEventListener("offline", function () {
    setStatus(status, "این دستگاه آفلاین است؛ با برگشت اینترنت اتصال خودکار برقرار می‌شود.", "bad");
  });
  function broadcastBoard() {
    if (!room || !activeBoard) return;
    var payload = { type: "board_update", board_id: activeBoard.id, strokes: activeBoard.strokes };
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload));
    else api.updateBoard(room.code, activeBoard, { strokes: activeBoard.strokes }).catch(showError);
  }
  function point(event) {
    var rect = canvas.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
    };
  }
  canvas.addEventListener("pointerdown", function (event) {
    if (!activeBoard) return;
    event.preventDefault();
    canvas.setPointerCapture(event.pointerId);
    drawing = true;
    var p = point(event);
    stroke = { tool: tool, color: $("color").value, size: 3, points: [p] };
    activeBoard.strokes.push(stroke);
    drawBoard();
  });
  canvas.addEventListener("pointermove", function (event) {
    if (!drawing || !stroke) return;
    event.preventDefault();
    stroke.points.push(point(event));
    drawBoard();
  });
  function stopDrawing() {
    if (!drawing) return;
    drawing = false;
    stroke = null;
    broadcastBoard();
  }
  canvas.addEventListener("pointerup", stopDrawing);
  canvas.addEventListener("pointercancel", stopDrawing);
  canvas.addEventListener("lostpointercapture", stopDrawing);

  $("apiBase").value = api.apiBase();
  $("checkServer").addEventListener("click", async function () {
    try {
      api.setApiBase($("apiBase").value);
      setStatus($("serverStatus"), "در حال بررسی سرور و پایگاه داده…");
      var result = await api.health();
      setStatus($("serverStatus"), "سرور فعال است · دیتابیس: " + result.database + " · نسخه API: " + result.api_version, "ok");
    } catch (error) { setStatus($("serverStatus"), error.message, "bad"); }
  });
  $("runNetworkTest").addEventListener("click", async function () {
    var button = $("runNetworkTest");
    button.disabled = true;
    setStatus($("networkStatus"), "در حال اندازه‌گیری تأخیر ارتباط با سرور…");
    try {
      if (!api.apiBase()) throw new Error("ابتدا آدرس API را وارد و بررسی کن.");
      var samples = [];
      for (var i = 0; i < 5; i++) {
        var started = performance.now();
        var response = await fetch(api.apiBase() + "/healthz?probe=" + Date.now() + "-" + i, { cache: "no-store" });
        if (!response.ok) throw new Error("سرور در آزمایش پاسخ سالم نداد.");
        await response.json();
        samples.push(Math.round(performance.now() - started));
      }
      samples.sort(function (a, b) { return a - b; });
      var median = samples[2];
      var connection = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
      var hint = connection && connection.effectiveType ? " · نوع شبکه مرورگر: " + connection.effectiveType : "";
      var grade = median < 180 ? "پاسخ سرور سریع" : median < 400 ? "پاسخ متوسط" : "تأخیر زیاد";
      var extra = connection && connection.downlink ? " · سرعت تخمینی مرورگر: " + connection.downlink + " Mbps" : "";
      setStatus($("networkStatus"), grade + " · میانه تأخیر: " + median + " ms" + hint + extra + " · این آزمایش کیفیت کامل صدا/تصویر را تضمین نمی‌کند.", median < 400 ? "ok" : "bad");
    } catch (error) {
      setStatus($("networkStatus"), error.message || String(error), "bad");
    } finally { button.disabled = false; }
  });
  function updateAuthStatus(message) {
    var current = api.user();
    setStatus($("authStatus"), current ? message + " · واردشده: " + current.name : message, current ? "ok" : "");
    $("logout").classList.toggle("hidden", !current);
  }
  if (api.user()) updateAuthStatus("حساب روی این دستگاه ذخیره شده است.");
  $("register").addEventListener("click", async function () {
    try {
      var name = $("displayName").value.trim(), email = $("email").value.trim(), password = $("password").value;
      if (!name || !email || password.length < 8) throw new Error("نام، ایمیل و رمز حداقل ۸ نویسه‌ای را کامل کن.");
      var result = await api.register({ name: name, email: email, password: password, account_type: "student" });
      updateAuthStatus("ثبت‌نام و ورود موفق بود: " + result.user.name);
    } catch (error) { setStatus($("authStatus"), error.message, "bad"); }
  });
  $("login").addEventListener("click", async function () {
    try {
      var result = await api.login({ email: $("email").value.trim(), password: $("password").value });
      updateAuthStatus("ورود موفق بود: " + result.user.name);
    } catch (error) { setStatus($("authStatus"), error.message, "bad"); }
  });
  $("logout").addEventListener("click", function () {
    intentionalSocketClose = true;
    if (reconnectTimer) clearTimeout(reconnectTimer);
    reconnectTimer = null;
    if (socket) socket.close();
    socket = null; room = null; reconnecting = false;
    api.logout(); updateAuthStatus("از حساب خارج شدی.");
  });
  $("createRoom").addEventListener("click", async function () {
    try { requireLogin(); var created = await api.createRoom($("roomTitle").value.trim() || "کلاس آزمایشی"); await enterRoom(created); }
    catch (error) { showError(error); }
  });
  $("joinRoom").addEventListener("click", async function () {
    try { requireLogin(); var joined = await api.joinRoom($("roomCode").value.trim()); await enterRoom(joined); }
    catch (error) { showError(error); }
  });
  $("boardSelect").addEventListener("change", function () {
    activeBoard = selectedBoard(); drawBoard();
  });
  $("newBoard").addEventListener("click", async function () {
    if (!room) return;
    try {
      var created = await api.createBoard(room.code, "تخته " + (room.boards.length + 1));
      room.boards.push(created); activeBoard = created; renderBoards();
      if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "refresh" }));
    } catch (error) { showError(error); }
  });
  $("renameBoard").addEventListener("click", async function () {
    if (!room || !activeBoard) return;
    var title = prompt("نام جدید تخته:", activeBoard.title);
    if (title === null || !title.trim()) return;
    try {
      activeBoard = await api.updateBoard(room.code, activeBoard, { title: title.trim().slice(0, 60) });
      room.boards = room.boards.map(function (item) { return item.id === activeBoard.id ? activeBoard : item; });
      renderBoards();
      if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "refresh" }));
    } catch (error) { showError(error); }
  });
  $("pen").addEventListener("click", function () { tool = "pen"; $("pen").classList.add("primary"); $("eraser").classList.remove("primary"); });
  $("eraser").addEventListener("click", function () { tool = "eraser"; $("eraser").classList.add("primary"); $("pen").classList.remove("primary"); });
  $("clearBoard").addEventListener("click", function () {
    if (!activeBoard || !confirm("محتوای همین تخته پاک شود؟")) return;
    activeBoard.strokes = []; drawBoard(); broadcastBoard();
  });
  $("chatForm").addEventListener("submit", function (event) {
    event.preventDefault();
    var text = $("chatInput").value.trim();
    if (!text || !socket || socket.readyState !== WebSocket.OPEN) { showError(new Error("اتصال زنده برقرار نیست.")); return; }
    socket.send(JSON.stringify({ type: "chat", text: text }));
    $("chatInput").value = "";
  });
  window.addEventListener("pagehide", function () { intentionalSocketClose = true; if (reconnectTimer) clearTimeout(reconnectTimer); if (socket) socket.close(); });
})();