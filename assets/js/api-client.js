var HKApi = (function () {
  "use strict";
  var API_BASE_KEY = "hk_api_base_v1";
  var TOKEN_KEY = "hk_api_token_v1";
  var USER_KEY = "hk_api_user_v1";
  function apiBase() {
    var saved = localStorage.getItem(API_BASE_KEY) || "";
    var meta = document.querySelector('meta[name="api-base"]');
    return (saved || (meta && meta.content) || "").trim().replace(/\/+$/, "");
  }
  function setApiBase(value) {
    var normalized = value.trim().replace(/\/+$/, "");
    if (normalized && !/^https?:\/\/[^/]+$/i.test(normalized)) throw new Error("آدرس API باید فقط دامنه HTTPS یا HTTP باشد؛ مسیر اضافه وارد نکن.");
    if (normalized) localStorage.setItem(API_BASE_KEY, normalized);
    else localStorage.removeItem(API_BASE_KEY);
  }
  function token() { return localStorage.getItem(TOKEN_KEY) || ""; }
  function user() {
    try { return JSON.parse(localStorage.getItem(USER_KEY) || "null"); } catch (_) { return null; }
  }
  function requireBase() {
    var base = apiBase();
    if (!base) throw new Error("ابتدا آدرس سرور Render را وارد و بررسی کن.");
    return base;
  }
  async function request(path, init) {
    init = init || {};
    var headers = new Headers(init.headers || {});
    var accessToken = token();
    if (accessToken) headers.set("Authorization", "Bearer " + accessToken);
    if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    var response = await fetch(requireBase() + path, Object.assign({}, init, { headers: headers }));
    var data = await response.json().catch(function () { return {}; });
    if (!response.ok) throw new Error(data && data.detail ? String(data.detail) : "ارتباط با سرور ناموفق بود.");
    return data;
  }
  async function authenticate(path, values) {
    var body = new FormData();
    if (values.name) body.set("name", values.name);
    body.set("email", values.email);
    body.set("password", values.password);
    if (values.account_type) body.set("account_type", values.account_type);
    var result = await request(path, { method: "POST", body: body });
    localStorage.setItem(TOKEN_KEY, result.access_token);
    localStorage.setItem(USER_KEY, JSON.stringify(result.user));
    return result;
  }
  function register(values) { return authenticate("/api/auth/register", values); }
  function login(values) { return authenticate("/api/auth/login", values); }
  function logout() { localStorage.removeItem(TOKEN_KEY); localStorage.removeItem(USER_KEY); }
  function health() { return request("/readyz"); }
  function createRoom(title) { return request("/api/rooms", { method: "POST", body: JSON.stringify({ title: title }) }); }
  function joinRoom(code) { return request("/api/rooms/" + encodeURIComponent(code.toUpperCase()) + "/join", { method: "POST" }); }
  function getRoom(code) { return request("/api/rooms/" + encodeURIComponent(code.toUpperCase())); }
  function createBoard(code, title) { return request("/api/rooms/" + encodeURIComponent(code) + "/boards", { method: "POST", body: JSON.stringify({ title: title }) }); }
  function updateBoard(code, board, changes) { return request("/api/rooms/" + encodeURIComponent(code) + "/boards/" + encodeURIComponent(board.id), { method: "PATCH", body: JSON.stringify(changes) }); }
  async function connectRoom(code, onEvent, onState) {
    var ticket = await request("/api/rooms/" + encodeURIComponent(code) + "/socket-ticket", { method: "POST" });
    var base = requireBase().replace(/^http/i, "ws");
    var socket = new WebSocket(base + "/ws/rooms/" + encodeURIComponent(code) + "?ticket=" + encodeURIComponent(ticket.ticket));
    socket.addEventListener("open", function () { if (onState) onState("متصل"); });
    socket.addEventListener("close", function () { if (onState) onState("قطع اتصال"); });
    socket.addEventListener("error", function () { if (onState) onState("خطای ارتباط"); });
    socket.addEventListener("message", function (event) {
      try { onEvent(JSON.parse(String(event.data))); }
      catch (_) { if (onState) onState("پاسخ نامعتبر سرور"); }
    });
    return socket;
  }
  return { apiBase: apiBase, setApiBase: setApiBase, token: token, user: user, request: request, register: register, login: login, logout: logout, health: health, createRoom: createRoom, joinRoom: joinRoom, getRoom: getRoom, createBoard: createBoard, updateBoard: updateBoard, connectRoom: connectRoom };
}());
