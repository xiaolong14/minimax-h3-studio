import { ModelTasks } from "../models/tasks.js";
import type { PluginManager } from "../plugins/manager.js";
import { mountPlugins } from "./plugins.js";
import express, { type NextFunction, type Request, type RequestHandler, type Response } from "express";
import type { IncomingHttpHeaders, Server } from "node:http";
import { WebSocketServer } from "ws";
import { StorageError } from "@infinite-canvas/shared/storage-data";
import type { FsStorage } from "../storage/fs-storage.js";
import { mountStorage, watchStorage } from "./storage.js";
import { mountModels } from "./models.js";
import { requestSignal } from "./request-signal.js";
import { mountNetwork } from "./network.js";
import { mountWorkspaceConfig } from "./workspace-config.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";

import { AGENT_PROTOCOL_VERSION, CanvasSession } from "../canvas/session.js";
import { type ServerConfig } from "../config.js";
import { logger } from "../utils/logger.js";
import { createCanvasMcpServer } from "./mcp.js";
import { canvasToolError } from "@infinite-canvas/shared/canvas/tools/errors";

const DEFAULT_ALLOWED_HOSTS = ["127.0.0.1", "localhost", "::1"];

/** 取代理链或直连请求里的第一个 Host 值。 */
function firstHeaderValue(value: string | string[] | undefined): string | undefined {
    const raw = Array.isArray(value) ? value[0] : value;
    return raw?.split(",")[0]?.trim() || undefined;
}

/** 去掉 IPv6 方括号、端口和末尾点，得到可比较的主机名。 */
function normalizeHostname(value: string): string {
    let host = value.trim().toLowerCase();
    if (!host) return "";
    if (host.startsWith("[")) {
        const end = host.indexOf("]");
        host = end >= 0 ? host.slice(1, end) : host.slice(1);
    } else {
        host = host.split(":")[0];
    }
    return host.replace(/\.$/, "");
}

/** 保留端口用于同源判定，只去掉 http/https 默认端口。 */
function normalizeAuthority(value: string): string {
    const authority = value.trim().toLowerCase();
    if (!authority) return "";
    const host = authority.startsWith("[") ? authority.slice(0, authority.indexOf("]") + 1) : authority.split(":")[0];
    const port = authority.slice(host.length);
    return `${host.replace(/\.$/, "")}${port === ":80" || port === ":443" ? "" : port}`;
}

/** 解析 INFINITE_CANVAS_ALLOWED_HOSTS；* 表示不限制，默认只允许本机。 */
function parseAllowedHosts(raw: string | undefined): "*" | Set<string> {
    const entries = raw?.split(",").map((entry) => entry.trim().replace(/^['"]|['"]$/g, "")).filter(Boolean) ?? [];
    if (entries.includes("*")) return "*";
    const hosts = new Set(DEFAULT_ALLOWED_HOSTS);
    for (const entry of entries) {
        const host = normalizeHostname(entry);
        if (host) hosts.add(host);
    }
    return hosts;
}

const ALLOWED_HOSTS = parseAllowedHosts(process.env.INFINITE_CANVAS_ALLOWED_HOSTS);

/** 判断主机名是否为本机回环地址。 */
function isLoopbackHost(host: string): boolean {
    const hostname = normalizeHostname(host);
    return hostname === "127.0.0.1" || hostname === "localhost" || hostname === "::1";
}

/** 读取请求的实际 Host；仅当直连 Host 是回环地址时才采用反代的 X-Forwarded-Host。 */
function requestHost(headers: IncomingHttpHeaders): string {
    const direct = firstHeaderValue(headers.host);
    if (direct && !isLoopbackHost(direct)) return direct;
    return firstHeaderValue(headers["x-forwarded-host"]) ?? direct ?? "";
}

/** 判断 Host 是否在允许名单内。 */
function hostAllowed(headers: IncomingHttpHeaders): boolean {
    if (ALLOWED_HOSTS === "*") return true;
    const hostname = normalizeHostname(requestHost(headers));
    return Boolean(hostname) && ALLOWED_HOSTS.has(hostname);
}

/** 判断请求是否同源：Host 匹配，或 Origin 的主机在允许名单内。 */
function isSameOrigin(headers: IncomingHttpHeaders, origin: string | undefined): boolean {
    if (!origin) return true;
    if (ALLOWED_HOSTS === "*") return true;
    let url: URL;
    try {
        url = new URL(origin);
    } catch {
        return false;
    }
    if (url.protocol !== "http:" && url.protocol !== "https:") return false;
    if (normalizeAuthority(url.host) === normalizeAuthority(requestHost(headers))) return true;
    // 反代可能把 Host 改写成内网地址；Origin 的主机在允许名单内时也放行。
    return ALLOWED_HOSTS.has(normalizeHostname(url.host));
}

export function createCanvasHttpApp(config: ServerConfig, session: CanvasSession, options?: { storage: FsStorage; tasks?: ModelTasks; web?: RequestHandler; plugins?: PluginManager }) {
    const app = express();
    app.disable("x-powered-by");
    app.use((req, res, next) => {
        if (!hostAllowed(req.headers)) return void res.sendStatus(403);
        res.setHeader("Cache-Control", "no-store");
        res.setHeader("X-Content-Type-Options", "nosniff");
        const origin = req.headers.origin;
        const sameOriginRequest = isSameOrigin(req.headers, origin);
        const storageRequest = /^\/api\/(?:archive|storage|storage-inspection|assets|models|channels|network|workspace-config|plugins)(?:\/|$)/i.test(req.path);
        if (storageRequest && !sameOriginRequest) return void res.sendStatus(403);
        res.setHeader("Vary", "Origin");
        res.setHeader("Access-Control-Allow-Headers", "content-type,x-canvas-client-id,x-canvas-project-id,mcp-protocol-version,mcp-session-id");
        res.setHeader("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS");
        res.setHeader("Access-Control-Allow-Private-Network", "true");
        if (origin && !storageRequest) res.setHeader("Access-Control-Allow-Origin", origin);
        if (req.method === "OPTIONS" && (req.headers["access-control-request-method"] || !/^\/api\/network\/sync\/?$/i.test(req.path))) return void res.sendStatus(204);
        const protectedRoute = storageRequest || /^\/(?:mcp|api\/tools(?:\/list)?)\/?$/i.test(req.path) || ["/canvas/state", "/canvas/activate", "/canvas/result"].includes(req.path) && req.method === "POST";
        if (protectedRoute && !sameOriginRequest) return void res.sendStatus(403);
        next();
    });
    if (options) mountStorage(app, options.storage);
    if (options) mountNetwork(app);
    app.use(["/api/models", "/api/channels", "/api/workspace-config"], express.json({ limit: Infinity }));
    app.use(express.json({ limit: "30mb" }));
    if (options?.plugins) mountPlugins(app, options.plugins);
    if (options) mountModels(app, options.storage, options.tasks ?? new ModelTasks(options.storage));
    if (options) mountWorkspaceConfig(app, options.storage);
    app.get("/health", (_req, res) => res.json(session.health()));
    app.get("/config", (_req, res) => res.json({ ok: true, protocolVersion: AGENT_PROTOCOL_VERSION, url: config.url, mcp: config.mcp }));
    app.post("/canvas/state", (req, res) => {
        session.updateState(req.query.clientId as string, req.body.snapshot, req.body.pluginTools === true);
        res.json({ ok: true });
    });
    app.post("/canvas/activate", (req, res) => {
        session.activateClient(req.query.clientId as string);
        res.json({ ok: true });
    });
    app.post("/canvas/result", (req, res) => {
        const ok = session.resolveResult(req.query.clientId as string, req.body);
        res.status(ok ? 200 : 409).json({ ok });
    });
    app.post("/api/tools/list", async (req, res) => {
        res.json({ ok: true, result: await session.listPluginTools(req.body.clientId, req.body.projectId, requestSignal(res)) });
    });
    app.post("/api/tools", async (req, res) => {
        res.json({ ok: true, result: await session.callTool(req.body.name, req.body.input, req.body.clientId, req.body.projectId, requestSignal(res)) });
    });
    app.post("/mcp", async (req, res) => {
        const targetClientId = req.headers["x-canvas-client-id"] as string | undefined;
        const projectId = req.headers["x-canvas-project-id"] as string | undefined;
        const connection = requestSignal(res);
        const server = createCanvasMcpServer(
            (name, input, clientId, requestedProjectId, signal) => session.callTool(name, input, targetClientId ?? clientId, projectId ?? requestedProjectId, signal ? AbortSignal.any([connection, signal]) : connection),
            signal => session.listPluginTools(targetClientId, projectId, AbortSignal.any([connection, signal])),
        );
        const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
        res.on("close", () => { void transport.close(); void server.close(); });
        await server.connect(transport);
        await transport.handleRequest(req, res, req.body);
    });
    app.get("/mcp", (_req, res) => res.sendStatus(405));
    app.delete("/mcp", (_req, res) => res.sendStatus(405));
    if (options?.web) {
        const web = options.web;
        app.use((req, res, next) => req.path === "/api" || req.path.startsWith("/api/") ? next() : web(req, res, next));
    }
    app.use((_req, res) => res.status(404).json({ ok: false, error: "该操作不存在。" }));
    app.use((error: Error, req: Request, res: Response, _next: NextFunction) => {
        logger.error("Canvas MCP request failed", { path: req.path, name: req.body?.name, clientId: req.body?.clientId, error });
        if (error instanceof StorageError) return void res.status(400).json({ ok: false, error: { code: error.code, message: error.message } });
        res.status(500).json({ ok: false, error: /^\/api\/(?:archive|storage|storage-inspection|assets)(?:\/|$)/i.test(req.path) ? { code: "STORAGE_UNAVAILABLE", message: new StorageError("STORAGE_UNAVAILABLE").message } : canvasToolError(error) });
    });
    return app;
}

// 推送改用 WebSocket：浏览器对同一地址最多 6 个普通连接，长连接会让多开的页面卡住，WebSocket 不占这部分名额。
export function mountEventSockets(http: Server, session: CanvasSession, storage: FsStorage) {
    const sockets = new WebSocketServer({ noServer: true });
    http.on("upgrade", (req, socket, head) => {
        const url = new URL(req.url!, "http://127.0.0.1");
        if (url.pathname !== "/events" && url.pathname !== "/api/storage/events") return;
        // WebSocket 不受浏览器跨域限制，必须只接受允许的 Host 和同源页面。
        if (!hostAllowed(req.headers) || !isSameOrigin(req.headers, req.headers.origin)) return void socket.destroy();
        sockets.handleUpgrade(req, socket, head, (client) => {
            if (url.pathname === "/api/storage/events") return watchStorage(client, storage);
            const clientId = url.searchParams.get("clientId");
            if (!clientId) return void client.close(1008);
            session.openEvents(clientId, client);
        });
    });
}
