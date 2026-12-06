namespace HKApi {
  export interface User {
    id: number;
    name: string;
    email: string;
    type: string;
  }

  export interface AuthResult {
    access_token: string;
    token_type: string;
    user: User;
  }

  export interface StrokePoint {
    x: number;
    y: number;
  }

  export interface Stroke {
    tool: "pen" | "eraser";
    color: string;
    size: number;
    points: StrokePoint[];
  }

  export interface Board {
    id: string;
    title: string;
    strokes: Stroke[];
    created_at: string;
    updated_at: string;
  }

  export interface RoomMessage {
    id: number;
    author: string;
    text: string;
    created_at: string;
  }

  export interface Room {
    id: number;
    code: string;
    title: string;
    host_id: number;
    status: string;
    created_at: string;
    members: Array<{ id: number; name: string }>;
    boards: Board[];
    messages: RoomMessage[];
  }

  export interface ApiEvent {
    type: string;
    room?: Room;
    message?: RoomMessage;
    board?: Board;
    online?: number;
    user?: string;
    [key: string]: unknown;
  }

  const API_BASE_KEY = "hk_api_base_v1";
  const TOKEN_KEY = "hk_api_token_v1";
  const USER_KEY = "hk_api_user_v1";

  export function apiBase(): string {
    const saved = localStorage.getItem(API_BASE_KEY) || "";
    const meta = document.querySelector<HTMLMetaElement>('meta[name="api-base"]')?.content || "";
    return (saved || meta).trim().replace(/\/+$/, "");
  }

  export function setApiBase(value: string): void {
    const normalized = value.trim().replace(/\/+$/, "");
    if (normalized && !/^https?:\/\/[^/]+$/i.test(normalized)) {
      throw new Error("آدرس API باید فقط دامنه HTTPS یا HTTP باشد؛ مسیر اضافه وارد نکن.");
    }
    if (normalized) localStorage.setItem(API_BASE_KEY, normalized);
    else localStorage.removeItem(API_BASE_KEY);
  }

  export function token(): string {
    return localStorage.getItem(TOKEN_KEY) || "";
  }

  export function user(): User | null {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) as User : null;
    } catch {
      return null;
    }
  }

  function requireBase(): string {
    const base = apiBase();
    if (!base) throw new Error("ابتدا آدرس سرور Render را وارد و بررسی کن.");
    return base;
  }

  export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers || {});
    const accessToken = token();
    if (accessToken) headers.set("Authorization", "Bearer " + accessToken);
    if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const response = await fetch(requireBase() + path, { ...init, headers });
    const data: unknown = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = typeof data === "object" && data !== null && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : "ارتباط با سرور ناموفق بود.";
      throw new Error(detail);
    }
    return data as T;
  }

  async function authenticate(path: "/api/auth/register" | "/api/auth/login", values: {
    name?: string; email: string; password: string; account_type?: string;
  }): Promise<AuthResult> {
    const body = new FormData();
    if (values.name) body.set("name", values.name);
    body.set("email", values.email);
    body.set("password", values.password);
    if (values.account_type) body.set("account_type", values.account_type);
    const result = await request<AuthResult>(path, { method: "POST", body });
    localStorage.setItem(TOKEN_KEY, result.access_token);
    localStorage.setItem(USER_KEY, JSON.stringify(result.user));
    return result;
  }

  export function register(values: { name: string; email: string; password: string; account_type?: string }): Promise<AuthResult> {
    return authenticate("/api/auth/register", values);
  }

  export function login(values: { email: string; password: string }): Promise<AuthResult> {
    return authenticate("/api/auth/login", values);
  }

  export function logout(): void {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }

  export function health(): Promise<{ ok: boolean; database?: string; realtime?: string; api_version?: string }> {
    return request("/readyz");
  }

  export function createRoom(title: string): Promise<Room> {
    return request("/api/rooms", { method: "POST", body: JSON.stringify({ title }) });
  }

  export function joinRoom(code: string): Promise<Room> {
    return request("/api/rooms/" + encodeURIComponent(code.toUpperCase()) + "/join", { method: "POST" });
  }

  export function getRoom(code: string): Promise<Room> {
    return request("/api/rooms/" + encodeURIComponent(code.toUpperCase()));
  }

  export function createBoard(code: string, title: string): Promise<Board> {
    return request("/api/rooms/" + encodeURIComponent(code) + "/boards", {
      method: "POST", body: JSON.stringify({ title })
    });
  }

  export function updateBoard(code: string, board: Board, changes: { title?: string; strokes?: Stroke[] }): Promise<Board> {
    return request("/api/rooms/" + encodeURIComponent(code) + "/boards/" + encodeURIComponent(board.id), {
      method: "PATCH", body: JSON.stringify(changes)
    });
  }

  export async function connectRoom(code: string, onEvent: (event: ApiEvent) => void, onState?: (state: string) => void): Promise<WebSocket> {
    const ticket = await request<{ ticket: string }>("/api/rooms/" + encodeURIComponent(code) + "/socket-ticket", { method: "POST" });
    const base = requireBase().replace(/^http/i, "ws");
    const socket = new WebSocket(base + "/ws/rooms/" + encodeURIComponent(code) + "?ticket=" + encodeURIComponent(ticket.ticket));
    socket.addEventListener("open", () => onState?.("متصل"));
    socket.addEventListener("close", () => onState?.("قطع اتصال"));
    socket.addEventListener("error", () => onState?.("خطای ارتباط"));
    socket.addEventListener("message", event => {
      try { onEvent(JSON.parse(String(event.data)) as ApiEvent); }
      catch { onState?.("پاسخ نامعتبر سرور"); }
    });
    return socket;
  }
}

(window as Window & { HKApi?: typeof HKApi }).HKApi = HKApi;
