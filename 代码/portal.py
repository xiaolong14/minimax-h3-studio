# -*- coding: utf-8 -*-
"""对外端口反向代理。

用于把监听在 127.0.0.1 的应用端口包装成 0.0.0.0 可访问，并把 Host、Origin、Referer
改写成本机地址、丢弃网关注入的 X-Forwarded-* 与 Forwarded 头，避免应用因来源校验返回
403（AutoDL 等平台的反向代理会加这类头）。同时兼容 SSE 长连接和 WebSocket 升级。

用法：
    python3 portal.py --listen-port 6006 --upstream-port 6016
"""
import argparse
import socket
import sys
import threading

DROP_HEADER_PREFIXES = (b"x-forwarded-", b"forwarded:", b"x-real-ip:")


def pipe(source: socket.socket, target: socket.socket) -> None:
    """单向搬运数据，任一方向断开即结束并半关闭对端。"""
    try:
        while True:
            chunk = source.recv(65536)
            if not chunk:
                break
            target.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def rewrite_headers(header_lines: list[bytes], upstream_port: int) -> tuple[list[bytes], bool]:
    """改写请求头：Host/Origin/Referer 指向本机，丢弃转发类头，返回改写结果与是否 WebSocket。"""
    local_origin = b"http://localhost:%d" % upstream_port
    upgraded = False
    rewritten = []
    for line in header_lines:
        lowered = line.lower()
        if lowered.startswith(b"host:"):
            rewritten.append(b"Host: localhost:%d" % upstream_port)
            continue
        if lowered.startswith(b"origin:"):
            rewritten.append(b"Origin: " + local_origin)
            continue
        if lowered.startswith(b"referer:"):
            rewritten.append(b"Referer: " + local_origin + b"/")
            continue
        if lowered.startswith(DROP_HEADER_PREFIXES):
            continue
        if lowered.startswith(b"upgrade:") and b"websocket" in lowered:
            upgraded = True
        rewritten.append(line)
    return rewritten, upgraded


def handle(
    connection: socket.socket,
    upstream_host: str,
    upstream_port: int,
    verbose: bool,
) -> None:
    """读取完整请求头，改写后转发到上游；WebSocket 建立双向隧道。"""
    try:
        connection.settimeout(30)
        buffer = b""
        while b"\r\n\r\n" not in buffer:
            chunk = connection.recv(65536)
            if not chunk:
                connection.close()
                return
            buffer += chunk

        head, _, rest = buffer.partition(b"\r\n\r\n")
        header_lines = head.split(b"\r\n")
        rewritten, upgraded = rewrite_headers(header_lines[1:], upstream_port)
        if not upgraded:
            rewritten.append(b"Connection: close")

        if verbose:
            print(
                "REQ " + header_lines[0].decode("latin-1", "replace"),
                flush=True,
            )

        upstream = socket.create_connection((upstream_host, upstream_port), timeout=15)
        upstream.settimeout(None)
        connection.settimeout(None)
        upstream.sendall(header_lines[0] + b"\r\n" + b"\r\n".join(rewritten) + b"\r\n\r\n" + rest)
        threading.Thread(target=pipe, args=(connection, upstream), daemon=True).start()
        pipe(upstream, connection)
    except OSError:
        pass
    finally:
        try:
            connection.close()
        except OSError:
            pass


def main() -> int:
    """解析参数并监听对外端口，逐连接分发到上游。"""
    parser = argparse.ArgumentParser(description="对外端口反向代理（改写来源头，兼容 SSE 与 WebSocket）")
    parser.add_argument("--listen-host", default="0.0.0.0", help="对外监听地址，默认 0.0.0.0")
    parser.add_argument("--listen-port", type=int, default=6006, help="对外监听端口，默认 6006")
    parser.add_argument("--upstream-host", default="127.0.0.1", help="上游地址，默认 127.0.0.1")
    parser.add_argument("--upstream-port", type=int, default=6016, help="上游端口，默认 6016")
    parser.add_argument("--quiet", action="store_true", help="不打印每个请求")
    args = parser.parse_args()

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((args.listen_host, args.listen_port))
    server.listen(128)
    print(
        f"代理已启动：{args.listen_host}:{args.listen_port} -> {args.upstream_host}:{args.upstream_port}",
        flush=True,
    )
    while True:
        connection, _ = server.accept()
        threading.Thread(
            target=handle,
            args=(connection, args.upstream_host, args.upstream_port, not args.quiet),
            daemon=True,
        ).start()


if __name__ == "__main__":
    sys.exit(main())
