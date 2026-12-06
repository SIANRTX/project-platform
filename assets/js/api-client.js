"use strict";
var HKApi;
(function (HKApi) {
    const API_BASE_KEY = "hk_api_base_v1";
    const TOKEN_KEY = "hk_api_token_v1";
    const USER_KEY = "hk_api_user_v1";
    function apiBase() { const saved = localStorage.getItem(API_BASE_KEY) || ""; const meta = document.querySelector('meta[name="api-base"]')?.content || ""; return (saved || meta).trim().replace(/\/+$/, ""); }
    HKApi.apiBase = apiBase;
    function setApiBase(value) { const normalized = value.trim().replace(/\/+$/, ""); if (normalized && !/^https?:\/\/[^/]+$/i.test(normalized))
        throw new Error("آدرس API باید فقط دامنه HTTPS یا HTTP باشد؛ مسیر اضافه وارد نکن."); if (normalized)
        localStorage.setItem(API_BASE_KEY, normalized);
    else
        localStorage.removeItem(API_BASE_KEY); }
    HKApi.setApiBase = setApiBase;
    function token() { return localStorage.getItem(TOKEN_KEY) || ""; }
    HKApi.token = token;
    function user() { try {
        const raw = localStorage.getItem(USER_KEY);
        return raw ? JSON.parse(raw) : null;
    }
    catch {
        return null;
    } }
    HKApi.user = user;
    function requireBase() { const base = apiBase(); if (!base)
        throw new Error("ابتدا آدرس سرور Render را وارد و بررسی کن."); return base; }
    async function request(path, init = {}) { const headers = new Headers(init.headers || {}); const accessToken = token(); if (accessToken)
        headers.set("Authorization", "Bearer " + accessToken); if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type"))
        headers.set("Content-Type", "application/json"); const response = await fetch(requireBase() + path, { ...init, headers }); const data = await response.json().catch(() => ({})); if (!response.ok) {
        const detail = typeof data === "object" && data !== null && "detail" in data ? String(data.detail) : "ارتباط با سرور ناموفق بود.";
        throw new Error(detail);
    } return data; }
    HKApi.request = request;
    async function authenticate(path, values) { const body = new FormData(); if (values.name)
        body.set("name", values.name); body.set("email", values.email); body.set("password", values.password); if (values.account_type)
        body.set("account_type", values.account_type); const result = await request(path, { method: "POST", body }); localStorage.setItem(TOKEN_KEY, result.access_token); localStorage.setItem(USER_KEY, JSON.stringify(result.user)); return result; }
    function register(values) { return authenticate("/api/auth/register", values); }
    HKApi.register = register;
    function login(values) { return authenticate("/api/auth/login", values); }
    HKApi.login = login;
    function logout() { localStorage.removeItem(TOKEN_KEY); localStorage.removeItem(USER_KEY); }
    HKApi.logout = logout;
    function health() { return request("/readyz"); }
    HKApi.health = health;
    function createRoom(title) { return request("/api/rooms", { method: "POST", body: JSON.stringify({ title }) }); }
    HKApi.createRoom = createRoom;
    function joinRoom(code) { return request("/api/rooms/" + encodeURIComponent(code.toUpperCase()) + "/join", { method: "POST" }); }
    HKApi.joinRoom = joinRoom;
    function getRoom(code) { return request("/api/rooms/" + encodeURIComponent(code.toUpperCase())); }
    HKApi.getRoom = getRoom;
    function createBoard(code, title) { return request("/api/rooms/" + encodeURIComponent(code) + "/boards", { method: "POST", body: JSON.stringify({ title }) }); }
    HKApi.createBoard = createBoard;
    function updateBoard(code, board, changes) { return request("/api/rooms/" + encodeURIComponent(code) + "/boards/" + encodeURIComponent(board.id), { method: "PATCH", body: JSON.stringify(changes) }); }
    HKApi.updateBoard = updateBoard;
    async function connectRoom(code, onEvent, onState) { const ticket = await request("/api/rooms/" + encodeURIComponent(code) + "/socket-ticket", { method: "POST" }); const base = requireBase().replace(/^http/i, "ws"); const socket = new WebSocket(base + "/ws/rooms/" + encodeURIComponent(code) + "?ticket=" + encodeURIComponent(ticket.ticket)); socket.addEventListener("open", () => onState?.("متصل")); socket.addEventListener("close", () => onState?.("قطع اتصال")); socket.addEventListener("error", () => onState?.("خطای ارتباط")); socket.addEventListener("message", event => { try {
        onEvent(JSON.parse(String(event.data)));
    }
    catch {
        onState?.("پاسخ نامعتبر سرور");
    } }); return socket; }
    HKApi.connectRoom = connectRoom;
})(HKApi || (HKApi = {}));
window.HKApi = HKApi;
