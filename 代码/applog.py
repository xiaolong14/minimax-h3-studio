#!/usr/bin/env python3
"""Studio 运行日志。

目标：一次生成出问题后，只看 logs/studio.log 就能定位到阶段、任务、对象和原因。
- 控制台与文件同写，文件按大小轮转并保留固定份数。
- 结构化字段以 key=value 追加，方便 grep 单个任务或单个阶段。
- 写日志自身的任何异常都被吞掉，日志不能影响业务。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

LEVEL_ORDER = {"debug": 10, "info": 20, "warn": 30, "error": 40}

_lock = threading.Lock()
_state = {
    "path": None,
    "handle": None,
    "max_bytes": 5 * 1024 * 1024,
    "backups": 3,
    "level": 20,
}
_writing = False


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def configure(path=None, level=None, max_bytes=None, backups=None) -> None:
    """设置日志文件与级别；传入 path 时同时打开文件。"""
    with _lock:
        if level is not None:
            _state["level"] = LEVEL_ORDER.get(str(level).lower(), 20)
        else:
            _state["level"] = LEVEL_ORDER.get(os.environ.get("TELA_LOG_LEVEL", "info").lower(), 20)
        if max_bytes is not None:
            _state["max_bytes"] = max(0, int(max_bytes))
        if backups is not None:
            _state["backups"] = max(0, int(backups))
    if path is not None:
        attach_file(path)


def attach_file(path) -> None:
    """把日志追加到指定文件，失败时保持仅控制台输出。"""
    global _writing
    try:
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        handle = target.open("a", encoding="utf-8", buffering=1)
    except OSError as error:
        with _lock:
            _state["handle"] = None
            _state["path"] = None
        if not _writing:
            _writing = True
            try:
                print(f"[日志] 无法写入日志文件 {path}：{error}", file=sys.stderr, flush=True)
            finally:
                _writing = False
        return
    with _lock:
        previous = _state["handle"]
        _state["path"] = target
        _state["handle"] = handle
    if previous is not None:
        try:
            previous.close()
        except OSError:
            pass


def log_path() -> Path | None:
    return _state["path"]


def _rotate_locked() -> None:
    handle = _state["handle"]
    path = _state["path"]
    limit = _state["max_bytes"]
    if handle is None or path is None or limit <= 0:
        return
    try:
        if handle.tell() < limit:
            return
    except (OSError, ValueError):
        return
    try:
        handle.close()
    except OSError:
        pass
    backups = _state["backups"]
    try:
        for index in range(backups, 0, -1):
            source = path if index == 1 else path.with_name(f"{path.name}.{index - 1}")
            target = path.with_name(f"{path.name}.{index}")
            if source.exists():
                source.replace(target)
    except OSError:
        pass
    try:
        _state["handle"] = path.open("a", encoding="utf-8", buffering=1)
    except OSError:
        _state["handle"] = None


def _write_file(line: str) -> None:
    global _writing
    with _lock:
        if _state["handle"] is None:
            return
        _rotate_locked()
        handle = _state["handle"]
        if handle is None:
            return
        try:
            handle.write(line + "\n")
        except (OSError, ValueError):
            _state["handle"] = None


def emit(level: str, component: str, message: str, fields: dict | None = None, *, console=True) -> None:
    """写一条日志。级别低于当前设置时只写文件。"""
    severity = LEVEL_ORDER.get(level, 20)
    suffix = ""
    for key, value in (fields or {}).items():
        if value is None or value == "":
            continue
        text = str(value).replace("\n", " ")
        suffix += f" {key}={text}"
    line = f"{_now()} {level.upper():<5} [{component}] {message}{suffix}"
    _write_file(line)
    if not console:
        return
    with _lock:
        enabled = severity >= _state["level"]
    if not enabled:
        return
    global _writing
    if _writing:
        return
    _writing = True
    try:
        stream = sys.stderr if severity >= LEVEL_ORDER["error"] else sys.stdout
        print(line, file=stream, flush=True)
    except (OSError, ValueError):
        pass
    finally:
        _writing = False


class Log:
    """按组件名写日志；同一个组件名可重复创建，行为一致。"""

    def __init__(self, component: str) -> None:
        self.component = component

    def debug(self, message: str, **fields) -> None:
        emit("debug", self.component, message, fields)

    def info(self, message: str, **fields) -> None:
        emit("info", self.component, message, fields)

    def warn(self, message: str, **fields) -> None:
        emit("warn", self.component, message, fields)

    def error(self, message: str, **fields) -> None:
        emit("error", self.component, message, fields)

    def exception(self, message: str, error: BaseException, **fields) -> None:
        fields = {**fields, "error": f"{type(error).__name__}: {error}"}
        emit("error", self.component, message, fields)


class _Tee:
    """把旧代码的 print/异常输出同步进日志文件，避免漏记。"""

    def __init__(self, stream, tag: str) -> None:
        self._stream = stream
        self._tag = tag
        self._buffer = ""

    def write(self, text: str) -> int:
        try:
            self._stream.write(text)
        except (OSError, ValueError):
            pass
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line.strip():
                _write_file(f"{_now()} {self._tag:<5} [console] {line}")
        return len(text)

    def flush(self) -> None:
        try:
            self._stream.flush()
        except (OSError, ValueError):
            pass

    def __getattr__(self, name):
        return getattr(self._stream, name)


def attach_console() -> None:
    """接管 stdout/stderr，让遗留 print 也进日志文件。"""
    if isinstance(sys.stdout, _Tee):
        return
    sys.stdout = _Tee(sys.stdout, "OUT")
    sys.stderr = _Tee(sys.stderr, "ERR")
