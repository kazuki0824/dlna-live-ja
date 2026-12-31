"""ローカル再生から独立した受信エラー。"""


class PlaybackError(RuntimeError):
    """録画の受信・提供に失敗した。"""


def error_details(exc: BaseException | None) -> str:
    """Exception chain and originating code locations, never exception text or locals."""
    details = []
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        reason = type(exc).__name__
        status = getattr(exc, "http_status", None)
        if type(status) is int and 100 <= status <= 599:
            reason += f"(http_status={status})"
        if isinstance(exc, OSError) and type(exc.errno) is int:
            reason += f"(errno={exc.errno})"
        tb = exc.__traceback__
        if tb is not None:
            while tb.tb_next is not None:
                tb = tb.tb_next
            frame = tb.tb_frame
            reason += f"@{frame.f_globals.get('__name__', '?')}.{frame.f_code.co_name}:{tb.tb_lineno}"
        details.append(reason)
        exc = exc.__cause__ if exc.__cause__ is not None else (
            None if exc.__suppress_context__ else exc.__context__)
    return " <- ".join(details)
