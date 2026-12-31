"""ローカル再生から独立した受信エラー。"""


class PlaybackError(RuntimeError):
    """録画の受信・提供に失敗した。"""
